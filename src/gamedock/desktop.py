"""Freedesktop launcher generation. Pure stdlib, no Qt."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from .errors import GameDockError

_RESERVED = set(' \t\n"\'\\><~|&;$*?#()`')
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MARKER = "X-GameDock-Id"


def _check_text(value: str) -> str:
    if any(c in value for c in ("\n", "\r", "\x00")):
        raise GameDockError("El valor contiene saltos de línea o caracteres nulos")
    return value


def quote_exec_arg(arg: str) -> str:
    """Quote one Exec argument: Exec quoting first, then Desktop Entry string escaping."""
    _check_text(arg)
    arg = arg.replace("%", "%%")
    if not any(c in _RESERVED for c in arg):
        return arg.replace("\\", "\\\\")
    escaped = []
    for c in arg:
        if c in '"`$\\':
            escaped.append("\\" + c)
        else:
            escaped.append(c)
    # The quoting backslashes are themselves backslash-escaped by the key string syntax.
    return '"' + "".join(escaped).replace("\\", "\\\\") + '"'


def _value(text: str) -> str:
    return _check_text(text).replace("\\", "\\\\")


def desktop_dir(home: Path | None = None, config_home: Path | None = None) -> Path | None:
    """Resolve XDG_DESKTOP_DIR from user-dirs.dirs; never assume ~/Desktop."""
    home = Path(home) if home else Path.home()
    cfg = Path(config_home) if config_home else Path(
        os.environ.get("XDG_CONFIG_HOME") or home / ".config"
    )
    try:
        text = (cfg / "user-dirs.dirs").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'^XDG_DESKTOP_DIR="([^"\n]+)"', text, re.MULTILINE)
    if not match:
        return None
    raw = match.group(1).replace("$HOME", str(home))
    path = Path(raw)
    if not path.is_absolute() or path == home:
        return None
    return path


def build_entry(
    name: str, game_id: str, data_dir: Path, python: str, icon: str | None
) -> str:
    _check_ids(game_id)
    exec_line = " ".join(
        quote_exec_arg(a)
        for a in (python, "-m", "gamedock", "--data-dir", str(data_dir), "launch", game_id)
    )
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={_value(name)}",
        f"Exec={exec_line}",
        "Terminal=false",
        "Categories=Game;",
        f"{_MARKER}={game_id}",
    ]
    if icon:
        lines.insert(4, f"Icon={_value(icon)}")
    return "\n".join(lines) + "\n"


def _check_ids(game_id: str) -> None:
    if not _ID_RE.match(game_id):
        raise GameDockError("Identificador de juego no válido")


def _write(path: Path, content: str, game_id: str) -> None:
    if path.exists():
        try:
            current = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise GameDockError(f"No se puede leer {path}") from exc
        if f"{_MARKER}={game_id}" not in current.splitlines():
            raise GameDockError(f"{path} pertenece a otra aplicación; no se sobrescribe")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.chmod(0o755)
    os.replace(tmp, path)
    path.chmod(0o755)


def _trust(path: Path, gio: str) -> bool:
    try:
        subprocess.run(
            [gio, "set", str(path), "metadata::trusted", "true"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        info = subprocess.run(
            [gio, "info", "-a", "metadata::trusted", str(path)],
            capture_output=True, text=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "metadata::trusted: true" in info.stdout


def write_entries(
    game_id: str,
    content: str,
    applications_dir: Path,
    desktop_dir: Path | None,
    trust: bool,
    desktop_requested: bool = True,
) -> dict:
    _check_ids(game_id)
    filename = f"gamedock-{game_id}.desktop"
    marker_ok = f"{_MARKER}={game_id}" in content.splitlines()
    if not marker_ok:
        raise GameDockError("El lanzador no contiene el identificador de GameDock")
    warnings: list[str] = []
    paths: list[Path] = []
    menu = Path(applications_dir) / filename
    _write(menu, content, game_id)
    paths.append(menu)
    trusted = False
    if desktop_dir is None:
        if desktop_requested:
            warnings.append("No se encontró la carpeta Escritorio; solo se creó la entrada del menú.")
    else:
        copy = Path(desktop_dir) / filename
        _write(copy, content, game_id)
        paths.append(copy)
        if not trust:
            warnings.append("El lanzador del Escritorio no se marcó de confianza (no solicitado).")
        else:
            gio = shutil.which("gio")
            if gio is None:
                warnings.append(
                    "gio no está disponible: el lanzador del Escritorio puede pedir confianza manualmente."
                )
            elif _trust(copy, gio):
                trusted = True
            else:
                warnings.append(
                    "gio no pudo marcar el lanzador como de confianza; hágalo desde el menú contextual."
                )
    return {"paths": [str(p) for p in paths], "trusted": trusted, "warnings": warnings}


def remove_entries(game_id: str, applications_dir: Path, desktop_dir: Path | None) -> list[str]:
    """Delete only the launchers carrying this game's GameDock marker."""
    _check_ids(game_id)
    removed = []
    for base in (applications_dir, desktop_dir):
        if base is None:
            continue
        path = Path(base) / f"gamedock-{game_id}.desktop"
        try:
            owned = f"{_MARKER}={game_id}" in path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        if owned:
            path.unlink()
            removed.append(str(path))
    return removed
