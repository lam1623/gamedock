"""Rank the executables of an extracted or installed game tree. Stdlib only, no Qt.

``rank_executables`` walks a tree (bounded, never following symlinks) and scores every real
program: Windows ``.exe`` files with an ``MZ`` header and native ELF binaries with the execute bit.
Engine layouts win (the Unreal root bootstrap, a Unity player beside its ``_Data`` folder), plain
executables score by depth, a title match breaks ties, and helpers (launchers, configuration tools,
installers, redistributables, anti-cheat setups, crash reporters) sink. ``pick`` only answers when
one candidate is clearly ahead; otherwise the caller must ask the user.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .archives import is_installer

THRESHOLD = 0.5  # the best candidate must reach this score to be picked automatically
MARGIN = 0.15  # ... and lead the second one by at least this much
MAX_ENTRIES = 50_000  # files and folders visited per tree
MAX_DEPTH = 12
MAX_CANDIDATES = 400

_UNINSTALLER = re.compile(r"^(unins\d*|uninst.*|uninstall.*)$")
_REDIST_NAME = re.compile(
    r"^(vc_?redist|vcredist|msvcr|dxsetup|dxwebsetup|directx|dotnet|ndp\d|netfx|oalinst|openal"
    r"|physx|ue[345]?prereq|ueprereq|xnafx|xna|windowsdesktop-runtime|vc\d{4})"
)
_REDIST_DIR = re.compile(
    r"^(_?commonredist|_?redist(ributables?)?|directx|dotnet(fx)?|vcredist|prereq(uisite)?s?"
    r"|__installer|_installer|physx|openal|support)$"
)
_ANTICHEAT = re.compile(r"easyanticheat|battleye|beservice|^be_?setup|^eac_?setup|eos_?setup|anticheat")
_ANTICHEAT_DIR = re.compile(r"^(easyanticheat|battleye|eac|anticheat)$")
_CRASH = re.compile(r"crash|bugsplat|errorreport|bugreport|bugtrap")
_HELPER = re.compile(
    r"^(notification_helper|qtwebengineprocess|cefsharp\.browsersubprocess|cef_?subprocess|7za?"
    r"|pythonw?\d*|ffmpeg|dxdiag|java|javaw|uploader|updater|update|patcher|quicksfv|md5check"
    r"|unrar|unzip|vcruntime\w*|dosbox_?debug)$"
)
_TOOL = re.compile(r"(editor|server|benchmark|modkit|sdk|dedicated)")
_LAUNCHER = re.compile(
    r"(launcher|launch_|start_protected_game|config|configur|settings|options|graphics|language"
    r"|selector|regedit|registry|setup_?tool)"
)
_SHIPPING_SUFFIX = re.compile(r"-(win64|win32|wingdk|linux)-shipping$")
_TITLE_CUT = re.compile(
    r"\s(?:v?\d+(?:[._]\d+)+\w*|build\b|update\b|repack\b|\(|\[|-\s|–|edition\b)", re.IGNORECASE
)


def _norm(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _title_key(title: str) -> str:
    return _norm(_TITLE_CUT.split(title or "", maxsplit=1)[0])


def _magic(path: Path, size: int) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(size)


def _program(path: Path) -> bool:
    """A real Windows executable (MZ) or a native ELF binary with the execute bit."""
    try:
        if path.is_symlink() or not path.is_file():
            return False
        name = path.name.casefold()
        if name.endswith(".exe"):
            return _magic(path, 2) == b"MZ"
        if re.search(r"\.so(\.\d+)*$", name) or not path.stat().st_mode & 0o111:
            return False
        return _magic(path, 4) == b"\x7fELF"
    except OSError:
        return False


def effective_root(root: Path) -> Path:
    """Descend through folders that are the only entry of their parent (an archive's wrapper)."""
    current = Path(root)
    for _ in range(MAX_DEPTH):
        try:
            entries = [e for e in os.scandir(current) if not e.name.startswith(".")]
        except OSError:
            return current
        if len(entries) != 1 or not entries[0].is_dir(follow_symlinks=False):
            return current
        current = Path(entries[0].path)
    return current


def _walk(root: Path) -> list[Path]:
    """Real programs under root: bounded entries and depth, symlinks neither listed nor followed."""
    found: list[Path] = []
    visited = 0
    stack = [(root, 0)]
    while stack and visited < MAX_ENTRIES and len(found) < MAX_CANDIDATES:
        folder, depth = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.casefold())
        except OSError:
            continue
        subdirs = []
        for entry in entries:
            visited += 1
            if visited > MAX_ENTRIES or len(found) >= MAX_CANDIDATES:
                break
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                if depth + 1 <= MAX_DEPTH:
                    subdirs.append((Path(entry.path), depth + 1))
            elif _program(Path(entry.path)):
                found.append(Path(entry.path))
        stack.extend(reversed(subdirs))
    return found


def _unreal_bootstrap(path: Path) -> bool:
    """``Game.exe`` beside ``Engine/`` and a project folder holding ``Binaries/``."""
    parent = path.parent
    if not (parent / "Engine").is_dir():
        return False
    try:
        siblings = [d for d in os.scandir(parent) if d.is_dir(follow_symlinks=False)]
    except OSError:
        return False
    return any(d.name != "Engine" and (Path(d.path) / "Binaries").is_dir() for d in siblings)


def _score(path: Path, depth: int, title_key: str) -> tuple[float, str]:
    stem = path.stem.casefold() if path.suffix.casefold() == ".exe" else path.name.split(".")[0].casefold()
    dirs = [p.casefold() for p in path.parent.parts[-depth:]] if depth else []
    if _ANTICHEAT.search(stem) or any(_ANTICHEAT_DIR.match(d) for d in dirs):
        return 0.02, "Instalador de antitrampas"
    if _REDIST_NAME.match(stem) or any(_REDIST_DIR.match(d) for d in dirs):
        return 0.01, "Componente redistribuible"
    if _UNINSTALLER.match(stem):
        return 0.02, "Desinstalador o instalador"
    if is_installer(path.name):
        return 0.03, "Instalador, no el juego"
    if _CRASH.search(stem):
        return 0.03, "Informe de errores"
    if _HELPER.match(stem):
        return 0.05, "Programa auxiliar"
    if _TOOL.search(stem):
        score, reason = 0.2, "Herramienta o servidor"
    elif _LAUNCHER.search(stem):
        score, reason = 0.25, "Lanzador o herramienta de configuración"
    elif _unreal_bootstrap(path):
        score, reason = 0.95, "Arranque del juego (Unreal)"
    elif (path.parent / f"{path.name.split('.')[0]}_Data").is_dir():
        score, reason = 0.9, "Juego Unity"
    elif "binaries" in dirs and _SHIPPING_SUFFIX.search(stem):
        score, reason = 0.75, "Binario del juego (Unreal)"
    elif "binaries" in dirs:
        score, reason = 0.6, "Binario en la carpeta Binaries"
    else:
        score = max(0.4, 0.6 - 0.05 * depth)
        reason = "Ejecutable en la raíz" if depth == 0 else "Ejecutable en una subcarpeta"
    if title_key:
        key = _norm(_SHIPPING_SUFFIX.sub("", stem))
        if key == title_key:
            score, reason = score + 0.2, f"{reason}; coincide con el título"
        elif len(key) >= 4 and (key in title_key or title_key in key):
            score, reason = score + 0.1, f"{reason}; parecido al título"
    return min(1.0, score), reason


def rank_executables(root: Path | str, title: str = "") -> list[dict]:
    """Every program under ``root`` as ``{"path", "score", "reason"}``, best first."""
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        return []
    base = effective_root(root)
    title_key = _title_key(title)
    out = []
    for path in _walk(base):
        depth = len(path.relative_to(base).parts) - 1
        score, reason = _score(path, depth, title_key)
        out.append({"path": str(path), "score": round(score, 3), "reason": reason, "_depth": depth})
    out.sort(key=lambda c: (-c["score"], c["_depth"], c["path"].casefold()))
    for candidate in out:
        del candidate["_depth"]
    return out


def pick(candidates: list[dict]) -> str | None:
    """The clear winner's path, or None when nothing reaches THRESHOLD or the lead is under MARGIN."""
    ordered = sorted(candidates, key=lambda c: -float(c["score"]))
    if not ordered or ordered[0]["score"] < THRESHOLD:
        return None
    if len(ordered) > 1 and ordered[0]["score"] - ordered[1]["score"] < MARGIN:
        return None
    return ordered[0]["path"]
