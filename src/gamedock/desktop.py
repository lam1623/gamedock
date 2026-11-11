"""Freedesktop launcher generation. Pure stdlib, no Qt."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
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


def _read_owned(path: Path, game_id: str) -> None:
    """Allow replacing ``path`` only if it is a regular file carrying this game's marker."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise GameDockError(f"No se puede leer {path}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise GameDockError(f"{path} es un enlace simbólico; no se sobrescribe")
    if not stat.S_ISREG(st.st_mode):
        raise GameDockError(f"{path} no es un archivo normal; no se sobrescribe")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, encoding="utf-8") as fh:
            current = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise GameDockError(f"No se puede leer {path}") from exc
    if f"{_MARKER}={game_id}" not in current.splitlines():
        raise GameDockError(f"{path} pertenece a otra aplicación; no se sobrescribe")


def _write(path: Path, content: str, game_id: str) -> None:
    """Publish ``content`` atomically through a unique, exclusively created temporary file.

    The temporary name is unpredictable and created with O_EXCL|O_NOFOLLOW (mkstemp), and
    content/mode are written through its descriptor, so no pre-existing symlink is followed.
    """
    _read_owned(path, game_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except OSError as exc:
        raise GameDockError(f"No se pudo escribir {path}: {exc}") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fchmod(fh.fileno(), 0o755)
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException as exc:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        if isinstance(exc, OSError):
            raise GameDockError(f"No se pudo escribir {path}: {exc}") from exc
        raise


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


# --- The app icon (#10) ---------------------------------------------------------------------------
# GNOME Shell matches a window to its desktop entry by app id ("gamedock", set by setDesktopFileName)
# and draws the entry's Icon=. A theme name (Icon=gamedock) lets it pick the tuned 16-32 px marks from
# the hicolor sizes and the scalable SVG everywhere else; an absolute SVG path is always the full mark
# scaled down.

APP_ICON_NAME = "gamedock"
APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
_ASSETS = Path(__file__).resolve().parent / "assets"
_CACHE = "icon-theme.cache"


def app_icon_source(size: int) -> Path:
    """The bundled SVG drawn for ``size`` px: the 16 px mark, the small mark up to 32, else the full mark."""
    if size <= 16:
        return _ASSETS / "app-icon" / "gamedock-16.svg"
    if size <= 32:
        return _ASSETS / "app-icon" / "gamedock-small.svg"
    return _ASSETS / "gamedock.svg"


def app_icon_png(size: int) -> Path:
    return _ASSETS / "app-icon" / f"gamedock-{size}.png"


def app_icon_theme_files() -> dict[str, Path]:
    """hicolor-relative path -> bundled file: one PNG per size plus the scalable full mark."""
    files = {f"{s}x{s}/apps/{APP_ICON_NAME}.png": app_icon_png(s) for s in APP_ICON_SIZES}
    files[f"scalable/apps/{APP_ICON_NAME}.svg"] = _ASSETS / "gamedock.svg"
    return files


def _publish_bytes(path: Path, payload: bytes, mode: int) -> None:
    """Write ``payload`` atomically through an exclusively created temporary file (no symlink follow)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    except OSError as exc:
        raise GameDockError(f"No se puede leer {path}") from exc
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise GameDockError(f"{path} no es un archivo normal; no se sobrescribe")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except OSError as exc:
        raise GameDockError(f"No se pudo escribir {path}: {exc}") from exc
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fchmod(fh.fileno(), mode)
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException as exc:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        if isinstance(exc, OSError):
            raise GameDockError(f"No se pudo escribir {path}: {exc}") from exc
        raise


def _same_file_bytes(path: Path, payload: bytes) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise GameDockError(f"No se puede leer {path}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise GameDockError(f"{path} es un enlace simbólico; no se sobrescribe")
    if not stat.S_ISREG(st.st_mode) or st.st_size != len(payload):
        return False
    try:
        return path.read_bytes() == payload
    except OSError as exc:
        raise GameDockError(f"No se puede leer {path}") from exc


def install_app_icon(data_home: Path | None = None) -> dict:
    """Install the app icon as the hicolor theme icon ``gamedock`` under the user's data dir.

    Writes only files whose bytes differ. GTK and GNOME Shell trust an ``icon-theme.cache`` that is not
    older than the theme folder, and new files in ``48x48/apps`` do not change that folder's mtime, so a
    stale cache would hide the icon: after a write the folder's mtime is bumped (an older cache is then
    ignored) and an existing cache is rebuilt. No cache is created where there was none.
    """
    data = Path(data_home) if data_home else Path(
        os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    )
    theme = data / "icons" / "hicolor"
    written: list[str] = []
    for rel, source in app_icon_theme_files().items():
        payload = source.read_bytes()
        target = theme / rel
        if _same_file_bytes(target, payload):
            continue
        _publish_bytes(target, payload, 0o644)
        written.append(str(target))
    if not written:
        return {"theme": str(theme), "written": [], "cache": "unchanged"}
    os.utime(theme)
    if not (theme / _CACHE).is_file():
        return {"theme": str(theme), "written": written, "cache": "absent"}
    tool = shutil.which("gtk-update-icon-cache")
    cache = "outdated"
    if tool:
        try:
            subprocess.run([tool, "-q", "-t", "-f", str(theme)],
                           capture_output=True, text=True, timeout=30, check=True)
            cache = "refreshed"
        except (OSError, subprocess.SubprocessError):
            cache = "outdated"
    return {"theme": str(theme), "written": written, "cache": cache}
