"""Runtime discovery from real Steam manifests (fake tree under tmp)."""

from pathlib import Path

import pytest

from gamedock import runtimes

VDF_LIBS = '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'


def make_steam(root: Path, *, runtime_id="4183110", with_runtime=True, runtime_dir="SteamLinuxRuntime_4"):
    steamapps = root / "steamapps"
    common = steamapps / "common"
    proton = common / "Proton - Experimental"
    proton.mkdir(parents=True)
    (proton / "proton").write_text("#!/bin/sh\n")
    (proton / "toolmanifest.vdf").write_text(
        f'"manifest"\n{{\n  "version" "2"\n  "require_tool_appid" "{runtime_id}"\n}}\n'
    )
    (steamapps / "libraryfolders.vdf").write_text(VDF_LIBS % root)
    if with_runtime:
        rt = common / runtime_dir
        rt.mkdir()
        entry = rt / "_v2-entry-point"
        entry.write_text("#!/bin/sh\n")
        entry.chmod(0o755)
        (steamapps / f"appmanifest_{runtime_id}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t"{runtime_id}"\n\t"installdir"\t"{runtime_dir}"\n}}\n'
        )
    return root


def test_parse_vdf_nested():
    data = runtimes.parse_vdf('"a"\n{\n "b" "c d"\n "n"\n {\n "k" "v"\n }\n}\n')
    assert data["a"]["b"] == "c d"
    assert data["a"]["n"]["k"] == "v"


def test_flatpak_runtime_resolved_from_toolmanifest(tmp_path):
    steam = make_steam(tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam")
    found = runtimes.discover(home=tmp_path, flatpak_available=True)
    assert len(found) == 1
    rt = found[0]
    assert rt["backend"] == "flatpak"
    assert rt["available"] is True
    assert rt["name"] == "Proton - Experimental"
    assert rt["proton_path"] == str(steam / "steamapps/common/Proton - Experimental/proton")
    assert rt["runtime_path"].endswith("SteamLinuxRuntime_4/_v2-entry-point")
    assert rt["steam_root"] == str(steam)
    assert set(rt) == {"id", "name", "backend", "proton_path", "runtime_path", "steam_root", "available"}


def test_required_runtime_is_not_hardcoded(tmp_path):
    make_steam(
        tmp_path / ".local/share/Steam", runtime_id="9999999", runtime_dir="SteamLinuxRuntime_future"
    )
    rt = runtimes.discover(home=tmp_path, flatpak_available=False)[0]
    assert rt["backend"] == "native"
    assert rt["runtime_path"].endswith("SteamLinuxRuntime_future/_v2-entry-point")
    assert rt["available"] is True


def test_missing_runtime_dependency_marks_unavailable(tmp_path):
    make_steam(tmp_path / ".local/share/Steam", with_runtime=False)
    rt = runtimes.discover(home=tmp_path, flatpak_available=False)[0]
    assert rt["available"] is False
    assert rt["runtime_path"] == ""


def test_flatpak_root_unavailable_without_flatpak(tmp_path):
    make_steam(tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam")
    assert runtimes.discover(home=tmp_path, flatpak_available=False) == []


def test_no_steam_means_no_runtimes(tmp_path):
    assert runtimes.discover(home=tmp_path, flatpak_available=True) == []


def test_sandbox_path_translation(tmp_path):
    host = tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps"
    assert runtimes.to_sandbox_path(host, home=tmp_path) == str(tmp_path / ".local/share/Steam/steamapps")
    outside = tmp_path / "elsewhere"
    assert runtimes.to_sandbox_path(outside, home=tmp_path) == str(outside)


def test_pick_runtime_auto_prefers_available(tmp_path):
    make_steam(tmp_path / ".local/share/Steam")
    found = runtimes.discover(home=tmp_path, flatpak_available=False)
    assert runtimes.pick(found, "auto")["id"] == found[0]["id"]
    assert runtimes.pick(found, found[0]["id"])["id"] == found[0]["id"]
    assert runtimes.pick(found, "no-such") is None
