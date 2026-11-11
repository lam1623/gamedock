"""Software inventory (#13): runners, translation layers, prefixes and Direct3D imports.

Everything runs on fixture trees under tmp: Steam Flatpak and native roots, a second native library
from libraryfolders.vdf, compatibilitytools.d, a leftover "Proton Hotfix" folder like the one on the
owner's machine (Steam removed the tool and left 40 KB behind), a Proton prefix with a real-shaped
system.reg, and PE files built byte by byte. Nothing is executed and nothing in the trees changes.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from gamedock import components

FLATPAK = ".var/app/com.valvesoftware.Steam/.local/share/Steam"
VDF_LIBS = '"libraryfolders"\n{\n%s}\n'
VDF_LIB = '\t"%d"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n'


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data)
    return path


def _runtime(steamapps: Path, appid: str, installdir: str) -> None:
    _write(steamapps / "common" / installdir / "_v2-entry-point", "#!/bin/sh\n").chmod(0o755)
    _write(steamapps / f"appmanifest_{appid}.acf",
           f'"AppState"\n{{\n\t"appid"\t"{appid}"\n\t"installdir"\t"{installdir}"\n}}\n')


def _proton(tool: Path, *, version: str, wine: str, dxvk: str, vkd3d: str, nvapi: str = "",
            require: str = "4183110", lib: str = "lib") -> Path:
    _write(tool / "proton", "#!/usr/bin/env python3\n").chmod(0o755)
    _write(tool / "toolmanifest.vdf",
           f'"manifest"\n{{\n  "version" "2"\n  "commandline" "/proton %verb%"\n'
           f'  "require_tool_appid" "{require}"\n}}\n')
    _write(tool / "version", f"1791989105 {version}\n")
    wine_dir = tool / "files" / lib / "wine"
    # ntdll.so carries the Wine version as a plain string among binary noise
    _write(wine_dir / "x86_64-unix" / "ntdll.so",
           b"\x7fELF" + b"\x00" * 5000 + f"{wine}\x00".encode() + b"\x01" * 300)
    _write(wine_dir / "dxvk" / "version", f" a78a467cadb22bee dxvk ({dxvk})\n")
    _write(wine_dir / "vkd3d-proton" / "version", f" 0bb64c56c8f0dcc1 vkd3d-proton ({vkd3d})\n")
    if nvapi:
        _write(wine_dir / "nvapi" / "version", f" 0f26995d8126 dxvk-nvapi ({nvapi})\n")
    return tool


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    # Steam Flatpak: Proton Experimental + its runtime, the Hotfix leftover, a GE-Proton build
    flat = home / FLATPAK
    apps = flat / "steamapps"
    _write(apps / "libraryfolders.vdf", VDF_LIBS % (VDF_LIB % (0, flat)))
    _runtime(apps, "4183110", "SteamLinuxRuntime_4")
    _runtime(apps, "1628350", "SteamLinuxRuntime_sniper")
    _proton(apps / "common" / "Proton - Experimental", version="experimental-11.0-20261014-x86_64",
            wine="wine-11.0", dxvk="v3.1.1-97-ga78a467ca", vkd3d="vkd3d-1.1-5656-g0bb64c56c",
            nvapi="v0.9.2-94-g0f26995")
    hotfix = apps / "common" / "Proton Hotfix"
    _write(hotfix / "dist.lock", "")
    _write(hotfix / "files" / "steampipe_fixups_mtime", "1757431920.0\n")
    _write(hotfix / "__pycache__" / "filelock.cpython-313.pyc", b"\x00" * 64)
    ge = _proton(flat / "compatibilitytools.d" / "GE-Proton10-25", version="GE-Proton10-25",
                 wine="wine-10.0-GE", dxvk="v2.7-12-gabc", vkd3d="v2.14.1", require="1628350")
    _write(ge / "compatibilitytool.vdf",
           '"compatibilitytools"\n{\n  "compat_tools"\n  {\n    "GE-Proton10-25"\n    {\n'
           '      "install_path" "."\n      "display_name" "GE-Proton10-25"\n'
           '      "from_oslist" "windows"\n      "to_oslist" "linux"\n    }\n  }\n}\n')
    # native Steam with a second library listed in libraryfolders.vdf; older lib64 layout
    native = home / ".local/share/Steam"
    second = home / "Games" / "SteamLibrary"
    _write(native / "steamapps" / "libraryfolders.vdf",
           VDF_LIBS % (VDF_LIB % (0, native) + VDF_LIB % (1, second)))
    _runtime(native / "steamapps", "1628350", "SteamLinuxRuntime_sniper")
    _proton(second / "steamapps" / "common" / "Proton 9.0 (Beta)", version="proton-9.0-4",
            wine="wine-9.0", dxvk="v2.4-1-gaaa1234", vkd3d="v2.13", require="1628350", lib="lib64")
    _write(second / "steamapps" / "libraryfolders.vdf", VDF_LIBS % "")
    return home


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {str(p): (p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(root.rglob("*"))}


def _runner(found: list[dict], name: str) -> dict:
    return next(r for r in found if r["name"] == name)


# ---- runners ----------------------------------------------------------------------------------


def test_every_runner_is_found_with_its_versions(home):
    found = components.runners(home, flatpak_available=True)
    names = {r["name"] for r in found}
    assert names == {"Proton - Experimental", "Proton Hotfix", "GE-Proton10-25", "Proton 9.0 (Beta)"}
    exp = _runner(found, "Proton - Experimental")
    assert exp["id"] == "flatpak:Proton - Experimental"  # the id records already store
    assert exp["kind"] == "proton" and exp["backend"] == "flatpak" and exp["source"] == "steam"
    assert exp["version"] == "experimental-11.0-20261014"
    assert exp["wine"] == "11.0"
    assert exp["dxvk"] == "v3.1.1-97-ga78a467ca"
    assert exp["vkd3d"] == "vkd3d-1.1-5656-g0bb64c56c"
    assert exp["nvapi"] == "v0.9.2-94-g0f26995"
    assert exp["runtime"] == "SteamLinuxRuntime_4"
    assert exp["available"] is True and exp["reason"] == ""
    assert exp["path"] == str(home / FLATPAK / "steamapps/common/Proton - Experimental")
    assert exp["proton_path"].endswith("Proton - Experimental/proton")
    # how each value was read, so the UI can say it behind an (i)
    assert set(exp["detected"]) >= {"version", "wine", "dxvk", "vkd3d"}


def test_compatibilitytools_and_native_libraries_are_found(home):
    found = components.runners(home, flatpak_available=True)
    ge = _runner(found, "GE-Proton10-25")
    assert ge["kind"] == "ge-proton" and ge["source"] == "compatibilitytools.d"
    assert ge["version"] == "GE-Proton10-25" and ge["wine"] == "10.0-GE"
    assert ge["runtime"] == "SteamLinuxRuntime_sniper" and ge["available"] is True
    beta = _runner(found, "Proton 9.0 (Beta)")
    assert beta["backend"] == "native" and beta["wine"] == "9.0" and beta["dxvk"] == "v2.4-1-gaaa1234"
    assert beta["id"] == "native:Proton 9.0 (Beta)" and beta["available"] is True


def test_a_leftover_proton_folder_is_listed_as_not_installed(home):
    """His Proton Hotfix: Steam removed it (no proton script, no manifest); it is no choice."""
    hotfix = _runner(components.runners(home, flatpak_available=True), "Proton Hotfix")
    assert hotfix["available"] is False
    assert hotfix["reason"] == "incomplete"
    assert hotfix["version"] == "" and hotfix["proton_path"] == ""
    choices = components.runnable(components.runners(home, flatpak_available=True))
    assert "flatpak:Proton Hotfix" not in {r["id"] for r in choices}
    assert "flatpak:GE-Proton10-25" in {r["id"] for r in choices}


def test_a_runner_whose_runtime_is_missing_is_unavailable(home):
    (home / FLATPAK / "steamapps" / "appmanifest_4183110.acf").unlink()
    exp = _runner(components.runners(home, flatpak_available=True), "Proton - Experimental")
    assert exp["available"] is False and exp["reason"] == "runtime_missing"


def test_flatpak_runners_are_skipped_without_flatpak(home):
    found = components.runners(home, flatpak_available=False)
    assert {r["backend"] for r in found} == {"native"}


def test_the_inventory_reads_nothing_it_should_not_write(home):
    before = _snapshot(home)
    components.runners(home, flatpak_available=True)
    assert _snapshot(home) == before


def test_layers_say_what_each_translation_layer_covers(home):
    layers = components.layers(components.runners(home, flatpak_available=True))
    by_id = {layer["id"]: layer for layer in layers}
    assert set(by_id) == {"dxvk", "vkd3d"}
    assert by_id["dxvk"]["apis"] == ["dx9", "dx10", "dx11"]
    assert by_id["vkd3d"]["apis"] == ["dx12"]
    assert by_id["dxvk"]["versions"]["flatpak:Proton - Experimental"] == "v3.1.1-97-ga78a467ca"
    assert "flatpak:Proton Hotfix" not in by_id["dxvk"]["versions"]


# ---- prefix -------------------------------------------------------------------------------------

SYSTEM_REG = r'''WINE REGISTRY Version 2
;; All keys relative to \\Machine

#arch=win64

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{2E15F519-4FDA-4834-B4EE-7EFCE7D8D4EE}] 1793626759
#time=1dc52a1b4d1e6c2
"DisplayName"="Microsoft Visual C++ 2022 X64 Minimum Runtime - 14.42.34438"
"DisplayVersion"="14.42.34438"
"Publisher"="Microsoft Corporation"
"SystemComponent"=dword:00000001

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{OTHER}] 1793626759
"DisplayName"="Caf\xe9 \"Tool\" 1.0"
"DisplayVersion"="1.0"

[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\NoName] 1793626759
"Publisher"="Nobody"

[Software\\Wine\\Something] 1
"DisplayName"="Not an uninstall key"

[Software\\Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{844FFFE4-801E-5614-B230-1A47C6191569}] 1791989092
"DisplayName"="Wine Mono Windows Support"
"DisplayVersion"="11.3.0"
"Publisher"="The Wine Project"

[Software\\Wow6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{b49c10dd-4d54-45f8-ad13-fa25704456a4}] 1794336464
"DisplayName"="Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.42.34438"
"DisplayVersion"="14.42.34438.0"
"Publisher"="Microsoft Corporation"
'''

WINE_BUILTIN = b"MZ" + b"\x00" * 62 + b"Wine builtin DLL\x00" + b"\x00" * 64
NATIVE_DLL = b"MZ" + b"\x90" * 62 + b"This program cannot be run in DOS mode." + b"\x00" * 64


@pytest.fixture
def prefix(tmp_path: Path) -> Path:
    root = tmp_path / "compatdata"
    _write(root / "config_info",
           "11.0-100\n/home/u/.local/share/Steam/steamapps/common/Proton - Experimental/files/share/fonts/\n"
           "/home/u/.local/share/Steam/steamapps/common/Proton - Experimental/files/lib/\n")
    _write(root / "version", "11.0-100\n")
    _write(root / "pfx" / "system.reg", SYSTEM_REG)
    sys32 = root / "pfx" / "drive_c" / "windows" / "system32"
    _write(sys32 / "d3dx9_43.dll", WINE_BUILTIN)
    _write(sys32 / "d3dx9_42.dll", WINE_BUILTIN)
    _write(sys32 / "d3dcompiler_47.dll", NATIVE_DLL)
    _write(sys32 / "xinput1_3.dll", WINE_BUILTIN)
    _write(sys32 / "msvcp140.dll", NATIVE_DLL)
    _write(sys32 / "kernel32.dll", WINE_BUILTIN)  # not notable: never listed
    return root


def test_prefix_says_which_proton_built_it_and_what_it_has(prefix):
    before = _snapshot(prefix)
    info = components.prefix_info(prefix)
    assert _snapshot(prefix) == before
    assert info["kind"] == "proton" and info["exists"] is True
    assert info["proton_version"] == "11.0-100"
    assert info["built_by"] == "Proton - Experimental"
    deps = {d["name"]: d for d in info["dependencies"]}
    redist = deps["Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.42.34438"]
    assert redist["version"] == "14.42.34438.0" and redist["component"] is False
    assert redist["view"] == "32" and redist["how"] == "registry"  # under Wow6432Node
    runtime = deps["Microsoft Visual C++ 2022 X64 Minimum Runtime - 14.42.34438"]
    assert runtime["component"] is True and runtime["view"] == "64"
    assert deps["Wine Mono Windows Support"]["from_wine"] is True
    assert 'Café "Tool" 1.0' in deps  # Wine's escapes decoded
    assert "Not an uninstall key" not in deps and "Nobody" not in {d.get("publisher") for d in deps.values()}
    # the redistributable comes before its components and Wine's own entries
    names = [d["name"] for d in info["dependencies"]]
    assert names.index(redist["name"]) < names.index(runtime["name"])


def test_prefix_dlls_tell_wine_builtins_from_native_ones(prefix):
    dlls = {d["family"]: d for d in components.prefix_info(prefix)["dlls"]}
    assert dlls["d3dx9"]["origin"] == "wine" and dlls["d3dx9"]["files"] == 2
    assert dlls["d3dcompiler"]["origin"] == "native" and dlls["d3dcompiler"]["native"] == ["d3dcompiler_47.dll"]
    assert dlls["xinput"]["origin"] == "wine"
    assert dlls["vcruntime"]["origin"] == "native"
    assert "kernel32" not in dlls
    assert all(d["how"] for d in dlls.values())


def test_a_missing_or_plain_wine_prefix_is_reported_honestly(tmp_path):
    missing = components.prefix_info(tmp_path / "nope")
    assert missing["exists"] is False and missing["kind"] == "missing" and missing["dependencies"] == []
    plain = tmp_path / "wineprefix"
    _write(plain / "system.reg", SYSTEM_REG)
    info = components.prefix_info(plain)
    assert info["kind"] == "wine" and info["proton_version"] == "" and info["dependencies"]


def test_a_huge_registry_is_read_within_its_bound(prefix, monkeypatch):
    monkeypatch.setattr(components, "REGISTRY_MAX_BYTES", 400)
    info = components.prefix_info(prefix)  # the bound cuts the file; no error, partial list
    assert info["truncated"] is True


# ---- Direct3D from the PE import table ---------------------------------------------------------


def build_pe(imports: list[str], delay: tuple[str, ...] | list[str] = (), *, pe32: bool = False) -> bytes:
    """A minimal valid PE with one section holding import and delay-import descriptors."""
    section_rva, section_raw, section_size = 0x1000, 0x400, 0x400
    body = bytearray(section_size)
    names_at = 0x200
    cursor = names_at
    name_rvas = []
    for dll in [*imports, *delay]:
        encoded = dll.encode() + b"\x00"
        body[cursor:cursor + len(encoded)] = encoded
        name_rvas.append(section_rva + cursor)
        cursor += len(encoded)
    for i, _dll in enumerate(imports):  # IMAGE_IMPORT_DESCRIPTOR, 20 bytes, Name at +12
        struct.pack_into("<IIIII", body, i * 20, 0, 0, 0, name_rvas[i], 0)
    delay_at = 0x100
    for j, _dll in enumerate(delay):  # IMAGE_DELAYLOAD_DESCRIPTOR, 32 bytes, attrs=1 (RVA), name at +4
        struct.pack_into("<IIIIIIII", body, delay_at + j * 32, 1, name_rvas[len(imports) + j], 0, 0, 0, 0, 0, 0)
    opt_size = 224 if pe32 else 240
    dd_offset = 96 if pe32 else 112
    optional = bytearray(opt_size)
    struct.pack_into("<H", optional, 0, 0x10B if pe32 else 0x20B)
    struct.pack_into("<I", optional, dd_offset - 4, 16)  # NumberOfRvaAndSizes
    struct.pack_into("<II", optional, dd_offset + 8, section_rva, 20 * (len(imports) + 1))
    if delay:
        struct.pack_into("<II", optional, dd_offset + 13 * 8, section_rva + delay_at, 32 * (len(delay) + 1))
    coff = struct.pack("<HHIIIHH", 0x14C if pe32 else 0x8664, 1, 0, 0, 0, opt_size, 0x22)
    section = struct.pack("<8sIIIIIIHHI", b".rdata", section_size, section_rva, section_size, section_raw,
                          0, 0, 0, 0, 0x40000040)
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 64)
    head = bytes(dos) + b"PE\x00\x00" + coff + bytes(optional) + section
    return head + b"\x00" * (section_raw - len(head)) + bytes(body)


def test_pe_imports_are_read_from_the_import_tables(tmp_path):
    exe = _write(tmp_path / "game.exe", build_pe(["KERNEL32.dll", "d3d11.dll", "DXGI.dll"], ["d3d12.dll"]))
    found = components.pe_imports(exe)
    assert found["imports"] == ["kernel32.dll", "d3d11.dll", "dxgi.dll"]
    assert found["delay"] == ["d3d12.dll"] and found["error"] == ""
    pe32 = _write(tmp_path / "old.exe", build_pe(["d3d9.dll", "user32.dll"], pe32=True))
    assert components.pe_imports(pe32)["imports"] == ["d3d9.dll", "user32.dll"]


def test_direct3d_of_a_plain_game_comes_from_its_imports(tmp_path):
    exe = _write(tmp_path / "Game" / "game.exe", build_pe(["d3d11.dll", "dxgi.dll"], ["d3d12.dll"]))
    d3d = components.exe_direct3d(exe, engine="generic")
    assert d3d["apis"] == ["dx11", "dx12"] and d3d["runtime_loaded"] is False
    assert d3d["how"] == "imports"
    assert d3d["imports"] == ["d3d11.dll", "dxgi.dll", "d3d12.dll"]


def test_unreal_loads_direct3d_at_run_time_so_its_rhi_modules_say_it(tmp_path):
    """Satisfactory's layout: a launcher exe, the RHIs as modules under Engine/Binaries/Win64."""
    root = tmp_path / "satisfactory"
    exe = _write(root / "FactoryGameSteam.exe", build_pe(["KERNEL32.dll", "SHELL32.dll"]))
    win64 = root / "Engine" / "Binaries" / "Win64"
    for module in ("D3D11RHI", "D3D12RHI", "VulkanRHI", "RHI", "SlateRHIRenderer"):
        _write(win64 / f"FactoryGameSteam-{module}-Win64-Shipping.dll", b"MZ")
    d3d = components.exe_direct3d(exe, engine="unreal")
    assert d3d["runtime_loaded"] is True and d3d["how"] == "unreal-rhi"
    assert d3d["renderers"] == ["dx11", "dx12", "vulkan"]
    assert d3d["apis"] == ["dx11", "dx12", "vulkan"]


def test_unreadable_or_foreign_files_never_raise(tmp_path):
    for data in (b"", b"MZ", b"MZ" + b"\xff" * 200, b"\x7fELF" + b"\x00" * 100, build_pe(["d3d9.dll"])[:300]):
        path = _write(tmp_path / "x.exe", data)
        found = components.pe_imports(path)
        assert found["imports"] == [] and found["error"]
    assert components.exe_direct3d(tmp_path / "missing.exe", engine="generic")["error"]


def test_launch_paths_can_skip_the_version_reads(home):
    quick = {r["id"]: r for r in components.runners(home, flatpak_available=True, versions=False)}
    full = {r["id"]: r for r in components.runners(home, flatpak_available=True)}
    assert set(quick) == set(full)
    exp = quick["flatpak:Proton - Experimental"]
    assert exp["available"] and exp["wine"] == "" and exp["dxvk"] == "" and exp["version"]
    assert {k: r["available"] for k, r in quick.items()} == {k: r["available"] for k, r in full.items()}
