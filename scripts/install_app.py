#!/usr/bin/env python3
"""Install the local app and its trusted desktop entries without overwriting others."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def exec_argument(value: str) -> str:
    """Quote one Desktop Entry Exec argument, including both escaping layers."""
    if any(ord(character) < 32 for character in value):
        raise ValueError("El argumento contiene caracteres de control")
    escaped = value.replace("%", "%%").replace("\\", "\\\\")
    for character in ('"', "$", "`"):
        escaped = escaped.replace(character, "\\" + character)
    return '"' + escaped.replace("\\", "\\\\") + '"'


ICON_NAME = "gamedock"  # the hicolor theme icon that gamedock.desktop.install_app_icon() installs


def desktop_content(interpreter: Path, icon: str | Path) -> str:
    command = " ".join(exec_argument(value) for value in (str(interpreter), "-m", "gamedock", "gui"))
    return (
        "[Desktop Entry]\nType=Application\nName=GameDock\n"
        "Comment=Local games and Proton setup\n"
        "Comment[es]=Biblioteca de juegos y preparación con Proton\n"
        f"Exec={command}\nIcon={icon}\n"
        "Terminal=false\nCategories=Game;\nStartupNotify=false\nStartupWMClass=GameDock\n"
    )


def desktop_directory(home: Path, config: Path) -> Path:
    try:
        text = (config / "user-dirs.dirs").read_text()
    except FileNotFoundError:
        return home / "Desktop"
    match = re.search(r'^XDG_DESKTOP_DIR="([^"]+)"\s*$', text, re.MULTILINE)
    if not match:
        return home / "Desktop"
    directory = Path(match[1].replace("$HOME", str(home)))
    if not directory.is_absolute():
        raise ValueError("El directorio de escritorio debe ser absoluto")
    return directory


def _without_icon(text: str) -> str:
    return re.sub(r"(?m)^Icon=.*$", "Icon=", text)


def write_entry(path: Path, content: str) -> None:
    if path.is_symlink():
        raise FileExistsError(f"No se reemplaza un acceso enlazado: {path}")
    if path.exists():
        current = path.read_text()
        if current != content:
            if _without_icon(current) != _without_icon(content):
                raise FileExistsError(f"Ya existe otro acceso en {path}")
            # GameDock's own entry from an earlier install that differs only in its icon: replace it.
            fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(content)
                os.replace(temporary, path)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(content)
    path.chmod(0o755)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Instalar GameDock y sus accesos locales")
    parser.add_argument("--python", type=Path, default=Path.home() / ".venv/bin/python")
    parser.add_argument("--skip-deps", action="store_true")
    parser.add_argument("--no-desktop", action="store_true")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    interpreter = args.python.absolute()
    if not interpreter.is_file():
        parser.error(f"No existe el intérprete compartido: {interpreter}")
    if not args.skip_deps:
        uv = shutil.which("uv")
        if not uv:
            parser.error("No se encontró uv para instalar en el entorno compartido")
        subprocess.run([uv, "pip", "install", "--python", str(interpreter), "-e", str(root)], check=True)
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    warnings = []
    source = str(root / "src")
    if source not in sys.path:
        sys.path.insert(0, source)
    from gamedock.desktop import install_app_icon  # standard library only: any Python 3 runs it
    from gamedock.errors import GameDockError

    try:
        theme = install_app_icon(data)
        icon: str | Path = ICON_NAME
    except (OSError, GameDockError) as exc:  # keep the absolute path, which the dock can always draw
        theme = {"error": str(exc)}
        icon = root / "src/gamedock/assets/gamedock.svg"
        warnings.append(f"No se instaló el icono del tema: {exc}")
    content = desktop_content(interpreter, icon)
    paths = [data / "applications/gamedock.desktop"]
    if not args.no_desktop:
        desktop = desktop_directory(home, config)
        if desktop != home:
            paths.append(desktop / "GameDock.desktop")
    for path in paths:
        write_entry(path, content)
        validator = shutil.which("desktop-file-validate")
        if validator:
            subprocess.run([validator, str(path)], check=True)
        else:
            warnings.append("desktop-file-validate no está disponible")
        if path.parent != data / "applications":
            gio = shutil.which("gio")
            if gio:
                trusted = subprocess.run(
                    [gio, "set", "-t", "string", str(path), "metadata::trusted", "true"],
                    capture_output=True, text=True, check=False,
                )
                if trusted.returncode:
                    warnings.append(trusted.stderr.strip() or "No se pudo marcar el acceso como confiable")
            else:
                warnings.append("GIO no está disponible para confiar en el acceso")
    report = {"paths": [str(path) for path in paths], "icon": str(icon), "theme": theme, "warnings": warnings}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
