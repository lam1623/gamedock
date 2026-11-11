"""The software that runs each game (#13): runners, translation layers, prefixes, Direct3D.

Read-only and pure stdlib, no Qt. Nothing here executes anything: versions come from the files
the runners ship (``version`` files, the Wine version string inside ``ntdll.so``), prefix contents
from ``config_info``, ``version`` and the registry text Wine writes (``system.reg``), and the
Direct3D a game uses from the import tables of its PE files. Every read is bounded.

Runner ids match :func:`gamedock.runtimes.discover` (``<backend>:<folder name>``), which is what
game records store in ``runtime_id``; this module adds versions and the folders Steam left behind.
"""

from __future__ import annotations

import os
import re
import struct
from pathlib import Path
from typing import Any

from . import runtimes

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


def _steam_roots(home: Path, flatpak_available: bool) -> list[tuple[str, Path]]:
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


def _describe(tool: Path, backend: str, source: str, libs: list[Path], root: Path) -> dict[str, Any]:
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
    wine_dir = _wine_dir(tool)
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


def runners(home: Path | None = None, *, flatpak_available: bool = True) -> list[dict[str, Any]]:
    """Every runner found: Steam's own Proton builds in each library, then compatibilitytools.d.

    Unusable folders are listed too (``available`` false, ``reason`` ``incomplete`` or
    ``runtime_missing``) so the user sees why a build is not offered.
    """
    home = Path(home) if home else Path.home()
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for backend, root in _steam_roots(home, flatpak_available):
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
                found.append(_describe(tool, backend, source, libs, root))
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
