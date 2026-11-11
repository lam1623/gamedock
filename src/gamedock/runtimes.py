"""Proton runner discovery from real Steam manifests. Pure stdlib, no Qt."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

FLATPAK_APP = "com.valvesoftware.Steam"
_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def parse_vdf(text: str) -> dict[str, Any]:
    """Parse Valve KeyValues text into nested dicts."""
    tokens = [m.group(1) if m.group(1) is not None else m.group(2) for m in _TOKEN.finditer(text)]
    pos = 0

    def block() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < len(tokens):
            key = tokens[pos]
            pos += 1
            if key == "}":
                return out
            if pos >= len(tokens):
                break
            if tokens[pos] == "{":
                pos += 1
                out[key] = block()
            else:
                out[key] = tokens[pos].replace("\\\\", "\\")
                pos += 1
        return out

    return block()


def _read_vdf(path: Path) -> dict[str, Any]:
    try:
        return parse_vdf(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def _flatpak_data(home: Path) -> Path:
    return home / ".var" / "app" / FLATPAK_APP


def to_sandbox_path(path: Path | str, home: Path | None = None) -> str:
    """Translate a host path to what the Steam Flatpak sees (its HOME is the real HOME)."""
    home = Path(home) if home else Path.home()
    path = Path(path)
    try:
        return str(home / path.relative_to(_flatpak_data(home)))
    except ValueError:
        return str(path)


def _libraries(root: Path, backend: str) -> list[Path]:
    libs = [root]
    data = _read_vdf(root / "steamapps" / "libraryfolders.vdf").get("libraryfolders", {})
    for entry in data.values() if isinstance(data, dict) else []:
        raw = entry.get("path") if isinstance(entry, dict) else None
        if not raw:
            continue
        lib = Path(raw)
        if not lib.is_dir() or lib in libs:
            continue
        if backend == "flatpak" and root not in lib.parents:
            continue  # not visible inside the Flatpak namespace
        libs.append(lib)
    return libs


def _find_runtime(libs: list[Path], app_id: str) -> Path | None:
    for lib in libs:
        manifest = lib / "steamapps" / f"appmanifest_{app_id}.acf"
        if not manifest.is_file():
            continue
        install = _read_vdf(manifest).get("AppState", {}).get("installdir", "")
        entry = lib / "steamapps" / "common" / install / "_v2-entry-point"
        if install and entry.is_file():
            return entry
    return None


def _tools(root: Path, libs: list[Path]) -> list[Path]:
    dirs = [d for lib in libs for d in sorted((lib / "steamapps" / "common").glob("*"))]
    dirs += sorted((root / "compatibilitytools.d").glob("*"))
    return [d for d in dirs if (d / "proton").is_file()]


def discover(home: Path | None = None, flatpak_available: bool = True) -> list[dict[str, Any]]:
    home = Path(home) if home else Path.home()
    candidates = [
        ("flatpak", _flatpak_data(home) / ".local/share/Steam"),
        ("native", home / ".local/share/Steam"),
        ("native", home / ".steam/steam"),
    ]
    seen: set[Path] = set()
    found: list[dict[str, Any]] = []
    for backend, root in candidates:
        if backend == "flatpak" and not flatpak_available:
            continue
        if not (root / "steamapps").is_dir():
            continue
        real = root.resolve()
        if real in seen:
            continue
        seen.add(real)
        libs = _libraries(root, backend)
        for tool in _tools(root, libs):
            required = _read_vdf(tool / "toolmanifest.vdf").get("manifest", {}).get(
                "require_tool_appid", ""
            )
            runtime = _find_runtime(libs, required) if required else None
            available = (tool / "proton").is_file() and (not required or runtime is not None)
            found.append({
                "id": f"{backend}:{tool.name}",
                "name": tool.name,
                "backend": backend,
                "proton_path": str(tool / "proton"),
                "runtime_path": str(runtime) if runtime else "",
                "steam_root": str(root),
                "available": available,
            })
    return found


def pick(found: list[dict[str, Any]], runtime_id: str, default: str = "") -> dict[str, Any] | None:
    """The runner a game runs with: its own, else (``auto``) the Settings default when it is
    usable, else the first usable runner discovery found (#13)."""
    if runtime_id in ("", "auto"):
        usable = [r for r in found if r["available"]]
        chosen = next((r for r in usable if default and r["id"] == default), None)
        return chosen or (usable[0] if usable else None)
    return next((r for r in found if r["id"] == runtime_id), None)


def resolve_default(found: list[dict[str, Any]], default: str) -> dict[str, Any]:
    """What "auto" resolves to under the Settings default, and whether a saved default is missing."""
    chosen = pick(found, "auto", default)
    return {"setting": default, "id": chosen["id"] if chosen else "",
            "name": (chosen.get("name") or chosen["id"]) if chosen else "",
            "missing": bool(default) and (chosen is None or chosen["id"] != default)}
