"""The software that runs each game (#13): runners, translation layers, prefixes, Direct3D.

Read-only and pure stdlib, no Qt. Nothing here executes anything: versions come from the files
the runners ship (``version`` files, the Wine version string inside ``ntdll.so``), prefix contents
from ``config_info``, ``version`` and the registry text Wine writes (``system.reg``), and the
Direct3D a game uses from the import tables of its PE files. Every read is bounded.

Runner ids match :func:`gamedock.runtimes.discover` (``<backend>:<folder name>``), which is what
game records store in ``runtime_id``; this module adds versions and the folders Steam left behind.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import struct
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from . import catalog_http, runtimes
from .errors import GameDockError

VERSION_MAX_BYTES = 4096
NTDLL_MAX_BYTES = 32 * 1024 * 1024
REGISTRY_MAX_BYTES = 64 * 1024 * 1024
PE_HEADER_BYTES = 4096
PE_MAX_DESCRIPTORS = 512
PE_NAME_BYTES = 256
DLL_HEAD_BYTES = 256

# Steam tool folders that are not runners even when they sit beside them
_NOT_RUNNERS = re.compile(r"^(SteamLinuxRuntime.*|Steamworks Shared|Steam\.dll)$", re.IGNORECASE)
_WINE_RE = re.compile(rb"wine-(\d+\.\d+(?:[.\-][0-9A-Za-z]+)*)")
_PAREN_RE = re.compile(r"\(([^)]+)\)")
_ARCH_SUFFIX = re.compile(r"-(x86_64|amd64|i386)$")

# Direct3D and friends by imported DLL name
_API_OF_DLL = {
    "ddraw.dll": "ddraw", "d3d8.dll": "dx8", "d3d9.dll": "dx9", "d3d10.dll": "dx10",
    "d3d10_1.dll": "dx10", "d3d10core.dll": "dx10", "d3d11.dll": "dx11", "d3d12.dll": "dx12",
    "vulkan-1.dll": "vulkan", "opengl32.dll": "opengl",
}
_API_ORDER = ("ddraw", "dx8", "dx9", "dx10", "dx11", "dx12", "vulkan", "opengl")
_GRAPHICS_DLLS = (*_API_OF_DLL, "dxgi.dll")
# Unreal RHI modules (``<Project>-D3D12RHI-Win64-Shipping.dll``) and the renderer flag each enables
_RHI_RE = re.compile(r"-(D3D11RHI|D3D12RHI|VulkanRHI|OpenGLDrv)(?:-Win64-[A-Za-z]+)?\.dll$", re.IGNORECASE)
_RHI_RENDERER = {"d3d11rhi": "dx11", "d3d12rhi": "dx12", "vulkanrhi": "vulkan"}
RENDERER_ORDER = ("dx11", "dx12", "vulkan")

# Notable DLL families looked for in a prefix's system32/syswow64 (prefix match on the file name)
DLL_FAMILIES: dict[str, tuple[str, ...]] = {
    "d3dx9": ("d3dx9_",),
    "d3dx10": ("d3dx10",),
    "d3dx11": ("d3dx11_",),
    "d3dcompiler": ("d3dcompiler_",),
    "xinput": ("xinput1_", "xinput9_"),
    "xaudio": ("xaudio2_", "x3daudio1_"),
    "xact": ("xactengine",),
    "vcruntime": ("msvcp140", "vcruntime140", "msvcr120", "msvcp120", "msvcr110", "msvcr100"),
    "physx": ("physxloader", "physxcore", "physx3_"),
}
_WINE_BUILTIN = b"Wine builtin DLL"
_UNINSTALL_RE = re.compile(
    r"^\[Software\\\\(Wow6432Node\\\\)?Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\([^\]]+)\]")
_REG_VALUE_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"=(.*)$')


# ---- small readers -----------------------------------------------------------------------------


def _read_text(path: Path, limit: int = VERSION_MAX_BYTES) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _read_vdf(path: Path) -> dict[str, Any]:
    text = _read_text(path, 256 * 1024)
    return runtimes.parse_vdf(text) if text else {}


def _scan_for(path: Path, pattern: re.Pattern[bytes], limit: int) -> bytes | None:
    """First match of ``pattern`` in the first ``limit`` bytes of ``path``, read in chunks."""
    chunk, overlap, read = 1024 * 1024, 128, 0
    tail = b""
    try:
        with open(path, "rb") as fh:
            while read < limit:
                data = fh.read(min(chunk, limit - read))
                if not data:
                    return None
                read += len(data)
                window = tail + data
                found = pattern.search(window)
                if found:
                    return found.group(1)
                tail = window[-overlap:]
    except OSError:
        return None
    return None


def _version_file(tool: Path) -> str:
    """``1791989105 experimental-11.0-20261014-x86_64`` -> ``experimental-11.0-20261014``."""
    parts = _read_text(tool / "version").split()
    if not parts:
        return ""
    label = parts[1] if len(parts) > 1 and parts[0].isdigit() else parts[0]
    return _ARCH_SUFFIX.sub("", label)


def _layer_version(path: Path) -> str:
    """`` <sha> dxvk (v3.1.1-97-ga78a467ca)`` -> ``v3.1.1-97-ga78a467ca``."""
    text = _read_text(path).strip()
    if not text:
        return ""
    found = _PAREN_RE.search(text)
    return found.group(1).strip() if found else text.split()[-1]


def _wine_dir(tool: Path) -> Path | None:
    for lib in ("lib", "lib64"):
        candidate = tool / "files" / lib / "wine"
        if candidate.is_dir():
            return candidate
    dist = tool / "dist" / "lib" / "wine"  # very old Proton layout
    return dist if dist.is_dir() else None


# ---- runners ------------------------------------------------------------------------------------


def steam_roots(home: Path, flatpak_available: bool) -> list[tuple[str, Path]]:
    candidates = [
        ("flatpak", home / ".var" / "app" / runtimes.FLATPAK_APP / ".local/share/Steam"),
        ("native", home / ".local/share/Steam"),
        ("native", home / ".steam/steam"),
    ]
    seen: set[Path] = set()
    roots = []
    for backend, root in candidates:
        if backend == "flatpak" and not flatpak_available:
            continue
        if not (root / "steamapps").is_dir():
            continue
        real = root.resolve()
        if real in seen:
            continue
        seen.add(real)
        roots.append((backend, root))
    return roots


def _libraries(root: Path, backend: str) -> list[Path]:
    """The same library list :mod:`gamedock.runtimes` uses (Flatpak sees only its own tree)."""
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
            continue
        libs.append(lib)
    return libs


def _looks_like_runner(folder: Path) -> bool:
    if _NOT_RUNNERS.match(folder.name):
        return False
    if (folder / "proton").is_file() or (folder / "toolmanifest.vdf").is_file():
        return True
    # what Steam leaves when it removes a Proton build: its name, dist.lock and files/
    return folder.name.lower().startswith("proton") and (
        (folder / "dist.lock").exists() or (folder / "files").is_dir())


def _display_name(tool: Path) -> str:
    data = _read_vdf(tool / "compatibilitytool.vdf").get("compatibilitytools", {})
    tools = data.get("compat_tools", {}) if isinstance(data, dict) else {}
    for entry in tools.values() if isinstance(tools, dict) else []:
        if isinstance(entry, dict) and entry.get("display_name"):
            return str(entry["display_name"])
    return tool.name


def _kind(name: str, source: str) -> str:
    if name.lower().startswith("ge-proton") or "proton-ge" in name.lower():
        return "ge-proton"
    if source == "steam" and name.lower().startswith("proton"):
        return "proton"
    return "custom" if source == "compatibilitytools.d" else "proton"


def _runtime_entry(libs: list[Path], appid: str) -> tuple[str, Path | None]:
    """(folder name of the Steam Linux Runtime ``appid``, its entry point when installed)."""
    for lib in libs:
        manifest = lib / "steamapps" / f"appmanifest_{appid}.acf"
        if not manifest.is_file():
            continue
        install = _read_vdf(manifest).get("AppState", {}).get("installdir", "")
        entry = lib / "steamapps" / "common" / install / "_v2-entry-point"
        if install and entry.is_file():
            return install, entry
        return install, None
    return "", None


def _describe(tool: Path, backend: str, source: str, libs: list[Path], root: Path,
              versions: bool = True) -> dict[str, Any]:
    script = tool / "proton"
    detected: dict[str, str] = {}
    runner: dict[str, Any] = {
        "id": f"{backend}:{tool.name}", "name": _display_name(tool), "folder": tool.name,
        "kind": "", "backend": backend, "source": source, "path": str(tool),
        "proton_path": str(script) if script.is_file() else "", "steam_root": str(root),
        "version": "", "wine": "", "dxvk": "", "vkd3d": "", "nvapi": "",
        "runtime": "", "runtime_path": "", "available": False, "reason": "", "detected": detected,
    }
    runner["kind"] = _kind(runner["name"], source)
    if not script.is_file():
        runner["reason"] = "incomplete"
        detected["state"] = "no proton script in the folder (Steam removed the tool or never finished it)"
        return runner
    if version := _version_file(tool):
        runner["version"] = version
        detected["version"] = "version file"
    wine_dir = _wine_dir(tool) if versions else None
    if wine_dir is not None:
        for arch in ("x86_64-unix", "i386-unix"):
            found = _scan_for(wine_dir / arch / "ntdll.so", _WINE_RE, NTDLL_MAX_BYTES)
            if found:
                runner["wine"] = found.decode("ascii", errors="replace")
                detected["wine"] = f"version string in {arch}/ntdll.so"
                break
        for key, folder in (("dxvk", "dxvk"), ("vkd3d", "vkd3d-proton"), ("nvapi", "nvapi")):
            if value := _layer_version(wine_dir / folder / "version"):
                runner[key] = value
                detected[key] = f"{folder}/version"
    required = _read_vdf(tool / "toolmanifest.vdf").get("manifest", {}).get("require_tool_appid", "")
    if required:
        name, entry = _runtime_entry(libs, str(required))
        runner["runtime"] = name or f"app {required}"
        runner["runtime_path"] = str(entry) if entry else ""
        detected["runtime"] = f"toolmanifest.vdf require_tool_appid {required}"
        if entry is None:
            runner["reason"] = "runtime_missing"
            return runner
    runner["available"] = True
    return runner


def _compat_dirs(home: Path, backend: str, root: Path) -> list[Path]:
    dirs = [root / "compatibilitytools.d"]
    if backend == "flatpak":
        dirs.append(home / ".var" / "app" / runtimes.FLATPAK_APP / "data" / "Steam" / "compatibilitytools.d")
    return dirs


def runners(home: Path | None = None, *, flatpak_available: bool = True,
            versions: bool = True) -> list[dict[str, Any]]:
    """Every runner found: Steam's own Proton builds in each library, then compatibilitytools.d.

    Unusable folders are listed too (``available`` false, ``reason`` ``incomplete`` or
    ``runtime_missing``) so the user sees why a build is not offered. ``versions=False`` skips the
    Wine and translation layer reads (launch paths only need what can run).
    """
    home = Path(home) if home else Path.home()
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for backend, root in steam_roots(home, flatpak_available):
        libs = _libraries(root, backend)
        places = [(lib / "steamapps" / "common", "steam") for lib in libs]
        places += [(d, "compatibilitytools.d") for d in _compat_dirs(home, backend, root)]
        for folder, source in places:
            try:
                entries = sorted(p for p in folder.iterdir() if p.is_dir())
            except OSError:
                continue
            for tool in entries:
                if not _looks_like_runner(tool):
                    continue
                key = f"{backend}:{tool.resolve()}"
                if key in seen:
                    continue
                seen.add(key)
                found.append(_describe(tool, backend, source, libs, root, versions))
    return found


def runnable(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in found if r.get("available")]


def layers(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The two translation layers and the version each available runner brings."""
    out = []
    for layer_id, name, apis in (("dxvk", "DXVK", ["dx9", "dx10", "dx11"]),
                                 ("vkd3d", "VKD3D-Proton", ["dx12"])):
        versions = {r["id"]: r[layer_id] for r in found if r.get("available") and r.get(layer_id)}
        out.append({"id": layer_id, "name": name, "apis": apis, "target": "vulkan", "versions": versions})
    return out


# ---- prefix -------------------------------------------------------------------------------------


def _decode_reg_string(raw: str) -> str:
    """Decode a Wine registry string body (``\\\\``, ``\\"``, ``\\xNNNN``, ``\\n``...)."""
    out = []
    i = 0
    while i < len(raw):
        char = raw[i]
        if char != "\\" or i + 1 >= len(raw):
            out.append(char)
            i += 1
            continue
        nxt = raw[i + 1]
        if nxt == "x":
            digits = re.match(r"[0-9a-fA-F]{1,4}", raw[i + 2:i + 6])
            if digits:
                out.append(chr(int(digits.group(0), 16)))
                i += 2 + len(digits.group(0))
                continue
        out.append({"n": "\n", "r": "\r", "t": "\t", "0": "\0"}.get(nxt, nxt))
        i += 2
    return "".join(out)


def _reg_value(raw: str) -> str | int | None:
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        return _decode_reg_string(raw[1:-1])
    if raw.startswith("dword:"):
        try:
            return int(raw[6:], 16)
        except ValueError:
            return None
    return None


def _uninstall_entries(system_reg: Path) -> tuple[list[dict[str, Any]], bool]:
    """Uninstall keys of ``system.reg`` (both views), streamed line by line within the bound."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    read = 0
    truncated = False
    try:
        with open(system_reg, "rb") as fh:
            for raw_line in fh:
                read += len(raw_line)
                if read > REGISTRY_MAX_BYTES:
                    truncated = True
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("["):
                    if current is not None:
                        entries.append(current)
                    match = _UNINSTALL_RE.match(line)
                    current = ({"key": match.group(2), "view": "32" if match.group(1) else "64",
                                "values": {}} if match else None)
                    continue
                if current is None:
                    continue
                value = _REG_VALUE_RE.match(line)
                if value:
                    current["values"][_decode_reg_string(value.group(1))] = _reg_value(value.group(2))
    except OSError:
        return [], False
    if current is not None:
        entries.append(current)
    return entries, truncated


def _dependencies(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deps = []
    for entry in entries:
        values = entry["values"]
        name = values.get("DisplayName")
        if not isinstance(name, str) or not name.strip():
            continue
        publisher = values.get("Publisher") if isinstance(values.get("Publisher"), str) else ""
        version = values.get("DisplayVersion") if isinstance(values.get("DisplayVersion"), str) else ""
        deps.append({
            "name": name.strip(), "version": version, "publisher": publisher, "view": entry["view"],
            "component": values.get("SystemComponent") == 1,
            "from_wine": publisher == "The Wine Project",
            "how": "registry",
        })
    # what the user or a game installed first, then their hidden components, then Wine's own
    deps.sort(key=lambda d: (d["from_wine"], d["component"], d["name"].casefold()))
    return deps


def _dll_families(pfx: Path) -> list[dict[str, Any]]:
    families: dict[str, dict[str, Any]] = {}
    for sub in ("system32", "syswow64"):
        folder = pfx / "drive_c" / "windows" / sub
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            lower = name.lower()
            if not lower.endswith(".dll"):
                continue
            family = next((f for f, prefixes in DLL_FAMILIES.items()
                           if any(lower.startswith(p) for p in prefixes)), None)
            if family is None:
                continue
            item = families.setdefault(family, {
                "family": family, "files": 0, "native": [], "origin": "",
                "how": "PE header: Wine builtins carry the 'Wine builtin DLL' marker",
            })
            item["files"] += 1
            try:
                with open(folder / name, "rb") as fh:
                    head = fh.read(DLL_HEAD_BYTES)
            except OSError:
                continue
            if _WINE_BUILTIN not in head and name not in item["native"]:
                item["native"].append(name)
    for item in families.values():
        native = len(item["native"])
        item["origin"] = "wine" if not native else "native" if native >= item["files"] else "mixed"
    return [families[f] for f in DLL_FAMILIES if f in families]


def prefix_info(prefix: Path | str) -> dict[str, Any]:
    """What a game's prefix holds: the Proton that built it, its installed dependencies, notable DLLs."""
    root = Path(prefix)
    info: dict[str, Any] = {
        "path": str(root), "exists": root.is_dir(), "kind": "missing", "proton_version": "",
        "built_by": "", "dependencies": [], "dlls": [], "truncated": False, "detected": {},
    }
    if not info["exists"]:
        return info
    pfx = root / "pfx" if (root / "pfx").is_dir() else root
    if (root / "config_info").is_file() or (root / "version").is_file():
        info["kind"] = "proton"
        lines = _read_text(root / "config_info").splitlines()
        version = _read_text(root / "version").strip() or (lines[0].strip() if lines else "")
        info["proton_version"] = version
        info["detected"]["proton_version"] = "version file of the prefix"
        for line in lines[1:]:
            found = re.search(r"/common/([^/]+)/files/", line) or re.search(
                r"/compatibilitytools\.d/([^/]+)/files/", line)
            if found:
                info["built_by"] = found.group(1)
                info["detected"]["built_by"] = "config_info paths"
                break
    elif (pfx / "system.reg").is_file():
        info["kind"] = "wine"
    entries, truncated = _uninstall_entries(pfx / "system.reg")
    info["dependencies"] = _dependencies(entries)
    info["truncated"] = truncated
    info["dlls"] = _dll_families(pfx)
    return info


# ---- PE imports and Direct3D --------------------------------------------------------------------


class _PEError(ValueError):
    pass


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int:
    for va, vsize, raw_size, raw_ptr in sections:
        if va <= rva < va + max(vsize, raw_size):
            if rva - va >= raw_size:
                raise _PEError("RVA outside the section's file data")
            return raw_ptr + (rva - va)
    raise _PEError("RVA outside every section")


def _read_at(fh, offset: int, size: int) -> bytes:
    fh.seek(offset)
    data = fh.read(size)
    if len(data) < size:
        raise _PEError("truncated file")
    return data


def _c_string(fh, offset: int) -> str:
    fh.seek(offset)
    raw = fh.read(PE_NAME_BYTES)
    end = raw.find(b"\x00")
    if end <= 0:
        raise _PEError("bad DLL name")
    return raw[:end].decode("ascii", errors="replace").lower()


def pe_imports(path: Path | str) -> dict[str, Any]:
    """DLL names in a PE file's import and delay-import tables, read with bounded seeks."""
    result: dict[str, Any] = {"imports": [], "delay": [], "error": ""}
    try:
        with open(path, "rb") as fh:
            head = fh.read(PE_HEADER_BYTES)
            if len(head) < 64 or head[:2] != b"MZ":
                raise _PEError("not a PE file")
            pe_at = struct.unpack_from("<I", head, 0x3C)[0]
            if pe_at + 24 > len(head) or head[pe_at:pe_at + 4] != b"PE\x00\x00":
                raise _PEError("no PE signature")
            sections_count, opt_size = struct.unpack_from("<H", head, pe_at + 6)[0], struct.unpack_from(
                "<H", head, pe_at + 20)[0]
            opt_at = pe_at + 24
            if opt_at + opt_size > len(head) or opt_size < 2:
                raise _PEError("truncated optional header")
            magic = struct.unpack_from("<H", head, opt_at)[0]
            if magic == 0x10B:
                dd_at, image_base = opt_at + 96, struct.unpack_from("<I", head, opt_at + 28)[0]
            elif magic == 0x20B:
                dd_at, image_base = opt_at + 112, struct.unpack_from("<Q", head, opt_at + 24)[0]
            else:
                raise _PEError("unknown optional header")
            dirs = struct.unpack_from("<I", head, dd_at - 4)[0]
            sec_at = opt_at + opt_size
            if sections_count > 96 or sec_at + 40 * sections_count > len(head):
                raise _PEError("bad section table")
            sections = []
            for i in range(sections_count):
                vsize, va, raw_size, raw_ptr = struct.unpack_from("<IIII", head, sec_at + 40 * i + 8)
                sections.append((va, vsize, raw_size, raw_ptr))

            def directory(index: int) -> tuple[int, int]:
                if index >= dirs or dd_at + 8 * index + 8 > opt_at + opt_size:
                    return 0, 0
                return struct.unpack_from("<II", head, dd_at + 8 * index)

            rva, _size = directory(1)
            if rva:
                offset = _rva_to_offset(rva, sections)
                for i in range(PE_MAX_DESCRIPTORS):
                    desc = _read_at(fh, offset + 20 * i, 20)
                    if desc == b"\x00" * 20:
                        break
                    name_rva = struct.unpack_from("<I", desc, 12)[0]
                    result["imports"].append(_c_string(fh, _rva_to_offset(name_rva, sections)))
            rva, _size = directory(13)
            if rva:
                offset = _rva_to_offset(rva, sections)
                for i in range(PE_MAX_DESCRIPTORS):
                    desc = _read_at(fh, offset + 32 * i, 32)
                    if desc == b"\x00" * 32:
                        break
                    attrs, name = struct.unpack_from("<II", desc, 0)
                    name_rva = name if attrs & 1 else name - image_base  # old style stores a VA
                    result["delay"].append(_c_string(fh, _rva_to_offset(name_rva, sections)))
    except (OSError, _PEError, struct.error) as exc:
        return {"imports": [], "delay": [], "error": str(exc) or type(exc).__name__}
    return result


def _apis(dlls: list[str]) -> list[str]:
    found = {_API_OF_DLL[d] for d in dlls if d in _API_OF_DLL}
    return [api for api in _API_ORDER if api in found]


def _install_root(exe: Path) -> Path:
    for parent in exe.parents:
        if (parent / "Engine").is_dir():
            return parent
    return exe.parent


def _rhi_renderers(exe: Path) -> list[str]:
    root = _install_root(exe)
    folders = [root / "Engine" / "Binaries" / "Win64", exe.parent]
    try:
        folders += [p / "Binaries" / "Win64" for p in root.iterdir() if p.is_dir() and p.name != "Engine"]
    except OSError:
        pass
    found: set[str] = set()
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            match = _RHI_RE.search(name)
            if match and (renderer := _RHI_RENDERER.get(match.group(1).lower())):
                found.add(renderer)
    return [r for r in RENDERER_ORDER if r in found]


def exe_direct3d(exe: Path | str, *, engine: str = "generic") -> dict[str, Any]:
    """The graphics APIs a game uses: from its imports, or from Unreal's RHI modules.

    Unreal loads Direct3D at run time (its RHIs are modules), so the import table of its exe says
    nothing; the RHI modules shipped beside it are the evidence, and they are also the renderers
    the game can be switched to (``-dx11``, ``-dx12``, ``-vulkan``).
    """
    exe = Path(exe)
    result: dict[str, Any] = {"exe": str(exe), "imports": [], "apis": [], "renderers": [],
                              "runtime_loaded": False, "how": "", "error": ""}
    if not exe.is_file():
        result["error"] = "missing executable"
        return result
    table = pe_imports(exe)
    result["error"] = table["error"]
    graphics = [d for d in [*table["imports"], *table["delay"]] if d in _GRAPHICS_DLLS]
    result["imports"] = graphics
    if engine == "unreal":
        renderers = _rhi_renderers(exe)
        if renderers:
            result.update(renderers=renderers, apis=list(renderers), runtime_loaded=True,
                          how="unreal-rhi", error="")
            return result
    result["apis"] = _apis(graphics)
    if result["apis"]:
        result["how"] = "imports"
    elif not table["error"]:
        result["how"] = "runtime" if engine == "unreal" else "none"
        result["runtime_loaded"] = engine == "unreal"
    return result


# ---- more runner versions: GE-Proton releases (milestone 4) -------------------------------------
# Public GitHub API and release assets only, through the reviewed catalog transport (public
# addresses, one budget per request) plus a host allowlist checked on every redirect hop. The
# download is verified against the release's own .sha512sum file (and GitHub's sha256 digest when
# the API gives one) before anything is extracted; extraction is validated member by member into a
# staging folder and only then moved into place. Nothing downloaded is ever executed here.

GE_RELEASES_URL = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases?per_page=10"
GE_HOSTS = frozenset({"api.github.com", "github.com", "objects.githubusercontent.com",
                      "release-assets.githubusercontent.com"})
GE_RELEASES_SHOWN = 5
API_MAX_BYTES = 2 * 1024 * 1024
CHECKSUM_MAX_BYTES = 4096
DOWNLOAD_BUDGET = 4 * 3600.0  # wall clock for one tarball; the idle limit catches a stalled host
DOWNLOAD_IDLE = 60.0
EXTRACT_MAX_BYTES = 12 * 1024 ** 3
EXTRACT_MAX_MEMBERS = 300_000
SPACE_FACTOR = 4  # tarball + its extracted tree (about 2.7x) + margin
PROGRESS_EVERY = 0.25
_TAG_RE = re.compile(r"^GE-Proton[0-9A-Za-z.\-]{1,40}$")
_SHA512_RE = re.compile(r"^([0-9a-fA-F]{128})\s+\*?(\S+)\s*$")


class _AllowlistRedirect(catalog_http._Redirect):
    """The catalog's redirect checks (public, budgeted) plus the GE host allowlist on every hop."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if catalog_http.host_of(target) not in GE_HOSTS:
            fp.close()
            raise GameDockError(f"Redirección a un servidor no permitido: {catalog_http.host_of(target)}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_GE_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), catalog_http._HTTPHandler,
                                         catalog_http._HTTPSHandler, _AllowlistRedirect)


def _ge_error(message: str) -> GameDockError:
    return GameDockError(message)


def _ge_open(url: str, budget, *, accept: str = ""):
    """Open an allow-listed public URL under ``budget``; the caller closes the response."""
    host = catalog_http.host_of(url)
    if host not in GE_HOSTS:
        raise _ge_error(f"Servidor no permitido: {host}")
    budget.host = budget.host or host
    catalog_http.check_url(url, budget)
    headers = {"User-Agent": catalog_http.USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    request.budget = budget
    try:
        response = _GE_OPENER.open(request, timeout=catalog_http.SLICE)
    except (GameDockError, catalog_http.Cancelled):
        raise
    except urllib.error.HTTPError as exc:
        exc.close()
        raise catalog_http.HTTPStatusError(f"{host} respondió HTTP {exc.code}", exc.code) from exc
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise _ge_error(f"No se pudo leer {host}: {getattr(exc, 'reason', exc)}") from exc
    if catalog_http.host_of(response.geturl()) not in GE_HOSTS:
        response.close()
        raise _ge_error("La descarga terminó en un servidor no permitido")
    return response


def _ge_fetch(url: str, limit: int, cancel=None, *, accept: str = "") -> bytes:


    budget = catalog_http.Budget(catalog_http.METADATA_BUDGET, cancel)
    response = _ge_open(url, budget, accept=accept)
    try:
        return catalog_http.read_limited(response, limit)
    except (OSError, http.client.HTTPException) as exc:
        raise _ge_error(f"No se pudo leer {catalog_http.host_of(url)}: {exc}") from exc
    finally:
        response.close()


def _cancelled():
    return GameDockError("Cancelado")


def ge_releases(*, cancel=None) -> list[dict[str, Any]]:
    """The newest GE-Proton releases with an x86_64 tarball and its .sha512sum file."""


    try:
        data = json.loads(_ge_fetch(GE_RELEASES_URL, API_MAX_BYTES, cancel,
                                    accept="application/vnd.github+json"))
    except catalog_http.Cancelled:
        raise _cancelled() from None
    except ValueError as exc:
        raise _ge_error("GitHub devolvió una lista de versiones no válida") from exc
    releases = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = str(item.get("tag_name") or "")
        if not _TAG_RE.match(tag):
            continue
        assets = {str(a.get("name")): a for a in item.get("assets") or [] if isinstance(a, dict)}
        tarball = next((assets[n] for n in (f"{tag}-x86_64.tar.gz", f"{tag}.tar.gz") if n in assets), None)
        if tarball is None:
            continue
        name = str(tarball["name"])
        base = name[: -len(".tar.gz")]
        checksum = assets.get(f"{base}.sha512sum")
        if checksum is None:
            continue  # never offer what cannot be verified
        digest = str(tarball.get("digest") or "")
        releases.append({
            "tag": tag, "name": str(item.get("name") or tag), "date": str(item.get("published_at") or "")[:10],
            "prerelease": bool(item.get("prerelease")), "tarball_name": name,
            "tarball_url": str(tarball.get("browser_download_url") or ""),
            "size": int(tarball.get("size") or 0), "checksum_url": str(checksum.get("browser_download_url") or ""),
            "sha256": digest[7:].lower() if digest.startswith("sha256:") else "", "folder": base,
        })
        if len(releases) >= GE_RELEASES_SHOWN:
            break
    return releases


def _expected_sha512(release: dict[str, Any], cancel) -> str:

    try:
        text = _ge_fetch(release["checksum_url"], CHECKSUM_MAX_BYTES, cancel).decode("ascii", errors="replace")
    except catalog_http.Cancelled:
        raise _cancelled() from None
    for line in text.splitlines():
        match = _SHA512_RE.match(line.strip())
        if match and match.group(2).lstrip("*") == release["tarball_name"]:
            return match.group(1).lower()
    raise _ge_error("El archivo de comprobación de la versión no es válido")


def _free_space(folder: Path) -> int:

    probe = folder
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def _download(release: dict[str, Any], part: Path, progress, cancel) -> tuple[str, str]:
    """Stream the tarball to ``part``; returns its (sha512, sha256)."""


    budget = catalog_http.Budget(catalog_http.METADATA_BUDGET, cancel)
    sha512, sha256 = hashlib.sha512(), hashlib.sha256()
    total = int(release.get("size") or 0)
    done = 0
    last = 0.0
    try:
        response = _ge_open(release["tarball_url"], budget)
        try:
            budget.extend(DOWNLOAD_BUDGET, idle=DOWNLOAD_IDLE)
            declared = response.headers.get("Content-Length")
            if declared and declared.isdigit():
                total = int(declared)
            limit = (total or int(release.get("size") or 0)) + 1024 * 1024
            with open(part, "wb") as out:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    done += len(chunk)
                    if done > limit:
                        raise _ge_error("La descarga es más grande de lo anunciado")
                    out.write(chunk)
                    sha512.update(chunk)
                    sha256.update(chunk)
                    now = time.monotonic()
                    if progress and now - last >= PROGRESS_EVERY:
                        last = now
                        progress({"phase": "download", "done": done, "total": total})
        finally:
            response.close()
    except catalog_http.Cancelled:
        raise _cancelled() from None
    except (OSError, http.client.HTTPException) as exc:
        raise _ge_error(f"La descarga falló: {exc}") from exc
    if total and done != total:
        raise _ge_error("La descarga quedó incompleta")
    if progress:
        progress({"phase": "download", "done": done, "total": total or done})
    return sha512.hexdigest(), sha256.hexdigest()


def _extract(part: Path, staging: Path, folder: str, progress, cancel) -> None:

    staging.mkdir(parents=True)
    total = part.stat().st_size
    last = 0.0
    written = 0
    count = 0
    with open(part, "rb") as raw, tarfile.open(fileobj=raw, mode="r:gz") as tar:
        for member in tar:
            if cancel is not None and cancel.is_set():
                raise _cancelled()
            count += 1
            written += max(0, member.size)
            if count > EXTRACT_MAX_MEMBERS or written > EXTRACT_MAX_BYTES:
                raise _ge_error("El archivo de la versión es demasiado grande")
            name = member.name.rstrip("/")
            parts = name.split("/")
            if member.name.startswith("/") or any(p in ("", ".", "..") for p in parts) or parts[0] != folder:
                raise _ge_error(f"El archivo contiene una ruta inesperada: {member.name}")
            if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
                raise _ge_error(f"El archivo contiene un tipo no permitido: {member.name}")
            try:
                tar.extract(member, staging, filter="data")  # no absolute, .., outside links, devices
            except tarfile.FilterError as exc:
                raise _ge_error(f"El archivo contiene una ruta no segura: {exc}") from exc
            now = time.monotonic()
            if progress and now - last >= PROGRESS_EVERY:
                last = now
                progress({"phase": "extract", "done": min(raw.tell(), total), "total": total})
    if progress:
        progress({"phase": "extract", "done": total, "total": total})


def install_ge(release: dict[str, Any], target: Path | str, *, progress=None, cancel=None) -> Path:
    """Download, verify and extract one GE-Proton release into ``target`` (a compatibilitytools.d).

    Returns the installed folder. On any failure or cancel nothing is left behind but the folder as
    it was: the partial download and the staging tree are removed.
    """

    target = Path(target)
    folder = str(release.get("folder") or "")
    if not _TAG_RE.match(str(release.get("tag") or "")) or not folder or "/" in folder or folder.startswith("."):
        raise _ge_error("Versión no válida")
    final = target / folder
    if final.exists():
        raise _ge_error(f"{folder} ya está instalado")
    need = int(release.get("size") or 0) * SPACE_FACTOR
    if need and _free_space(target) < need:
        raise _ge_error(f"No hay espacio suficiente: hacen falta unos {need // 1024 ** 2} MB libres")
    if cancel is not None and cancel.is_set():
        raise _cancelled()
    target.mkdir(parents=True, exist_ok=True)
    part = target / f".gamedock-{folder}.tar.gz.part"
    staging = target / f".gamedock-{folder}.extract"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        if progress:
            progress({"phase": "verify", "done": 0, "total": 0})
        expected = _expected_sha512(release, cancel)
        got512, got256 = _download(release, part, progress, cancel)
        if progress:
            progress({"phase": "verify", "done": 0, "total": 0})
        if got512 != expected or (release.get("sha256") and got256 != release["sha256"]):
            raise _ge_error("La descarga no coincide con la suma de comprobación de la versión; no se instaló")
        _extract(part, staging, folder, progress, cancel)
        if not (staging / folder / "proton").is_file():
            raise _ge_error("La versión descargada no trae el script proton; no se instaló")
        if cancel is not None and cancel.is_set():
            raise _cancelled()
        (staging / folder).rename(final)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
    if progress:
        progress({"phase": "done", "done": 1, "total": 1})
    return final
