"""GameService software methods (#13) on fixture Steam trees: inventory, a game's software, the choice.

The choice of runner and renderer is checked where it acts: the launch command builder (Jugar) and
the VC++ step of Preparar, with the process call replaced by a recorder. Nothing is executed.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from test_components import FLATPAK, SYSTEM_REG, _write, build_pe
from test_components import home as steam_home  # noqa: F401  (fixture re-exported on purpose)

from gamedock import runner
from gamedock.errors import GameDockError
from gamedock.service import GameService

BETA = "native:Proton 9.0 (Beta)"
EXPERIMENTAL = "flatpak:Proton - Experimental"


@pytest.fixture
def svc(steam_home, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(steam_home))
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/flatpak" if name == "flatpak"
                        else real_which(name, *a, **k))
    monkeypatch.setattr(runner, "session_env", lambda base: dict(base))
    return GameService(tmp_path / "data")


def _unreal_game(svc: GameService, tmp_path: Path, **values) -> dict:
    root = tmp_path / "games" / "Factory"
    exe = _write(root / "FactoryGame.exe", build_pe(["KERNEL32.dll"]))
    for module in ("D3D11RHI", "D3D12RHI"):
        _write(root / "Engine" / "Binaries" / "Win64" / f"FactoryGame-{module}-Win64-Shipping.dll", b"MZ")
    prefix = tmp_path / "prefix"
    _write(prefix / "version", "11.0-100\n")
    _write(prefix / "pfx" / "system.reg", SYSTEM_REG)
    return svc.add_game({"name": "Factory", "exe": str(exe), "engine": "unreal", "renderer": "dx12",
                         "prefix_path": str(prefix), **values})


def _generic_game(svc: GameService, tmp_path: Path) -> dict:
    exe = _write(tmp_path / "games" / "Old" / "old.exe", build_pe(["d3d9.dll"], pe32=True))
    return svc.add_game({"name": "Old", "exe": str(exe)})


def test_the_inventory_lists_every_runner_and_the_games_on_it(svc, tmp_path):
    game = _unreal_game(svc, tmp_path)
    pinned = _generic_game(svc, tmp_path)
    svc.update_game(pinned["id"], {"runtime_id": BETA})
    inv = svc.software_inventory()
    by_id = {r["id"]: r for r in inv["runners"]}
    assert set(by_id) == {EXPERIMENTAL, "flatpak:Proton Hotfix", "flatpak:GE-Proton10-25", BETA}
    # "auto" resolves to the first available runner, exactly as Jugar does
    assert by_id[EXPERIMENTAL]["games"] == [{"id": game["id"], "name": "Factory", "auto": True}]
    assert by_id[BETA]["games"] == [{"id": pinned["id"], "name": "Old", "auto": False}]
    assert by_id["flatpak:Proton Hotfix"]["games"] == []
    assert {layer["id"] for layer in inv["layers"]} == {"dxvk", "vkd3d"}
    assert inv["unmatched"] == []


def test_a_game_pinned_to_a_runner_that_is_gone_is_reported(svc, tmp_path):
    game = _generic_game(svc, tmp_path)
    svc.update_game(game["id"], {"runtime_id": "flatpak:Proton 7.0"})
    inv = svc.software_inventory()
    assert inv["unmatched"] == [{"id": game["id"], "name": "Old", "auto": False,
                                 "runtime_id": "flatpak:Proton 7.0"}]
    info = svc.game_software(game["id"])
    assert info["runner"] is None
    assert {"id": "flatpak:Proton 7.0", "name": "Proton 7.0", "version": "", "backend": "flatpak",
            "available": False} in info["runners"]


def test_a_game_shows_its_runner_renderer_direct3d_and_prefix(svc, tmp_path):
    game = _unreal_game(svc, tmp_path)
    info = svc.game_software(game["id"])
    assert info["auto"] is True and info["runner"]["id"] == EXPERIMENTAL
    assert info["runner"]["dxvk"] == "v3.1.1-97-ga78a467ca"
    assert info["renderer"] == "dx12" and info["renderers"] == ["auto", "dx11", "dx12"]
    assert info["direct3d"]["how"] == "unreal-rhi" and info["direct3d"]["runtime_loaded"] is True
    assert info["prefix"]["proton_version"] == "11.0-100"
    assert any(d["name"].startswith("Microsoft Visual C++ 2015-2022") for d in info["prefix"]["dependencies"])
    # every available runner is a choice; the leftover Hotfix folder is not
    assert [c["id"] for c in info["runners"]] == [EXPERIMENTAL, "flatpak:GE-Proton10-25", BETA]


def test_a_generic_game_only_has_the_automatic_renderer(svc, tmp_path):
    game = _generic_game(svc, tmp_path)
    info = svc.game_software(game["id"])
    assert info["renderers"] == ["auto"]
    assert info["direct3d"]["apis"] == ["dx9"] and info["direct3d"]["how"] == "imports"
    with pytest.raises(GameDockError):
        svc.set_game_software(game["id"], renderer="dx11")


def test_the_chosen_runner_and_renderer_reach_the_next_launch_command(svc, tmp_path):
    game = _unreal_game(svc, tmp_path)
    record = svc.set_game_software(game["id"], runtime_id=BETA, renderer="dx11")
    assert record["runtime_id"] == BETA and record["renderer"] == "dx11"
    cmd = svc._command(svc.get_game(game["id"]))
    beta = str(steam_dir(svc) / "Proton 9.0 (Beta)" / "proton")
    assert beta in cmd.argv and "-dx11" in cmd.argv and "-dx12" not in cmd.argv
    assert cmd.argv[0].endswith("SteamLinuxRuntime_sniper/_v2-entry-point")  # native: no flatpak
    svc.set_game_software(game["id"], runtime_id="auto", renderer="auto")
    cmd = svc._command(svc.get_game(game["id"]))
    assert cmd.argv[0] == "/usr/bin/flatpak"
    assert not any(a in cmd.argv for a in ("-dx11", "-dx12", "-vulkan"))
    assert any("Proton - Experimental/proton" in a for a in cmd.argv)


def test_the_chosen_runner_reaches_preparar(svc, tmp_path, monkeypatch):
    game = _unreal_game(svc, tmp_path)
    svc.set_game_software(game["id"], runtime_id=BETA)
    redist = _write(tmp_path / "games" / "Factory" / "Engine/Extras/Redist/en-us/vc_redist.x64.exe", b"MZ")
    seen: list[list[str]] = []

    def recorder(argv, **_kwargs):
        seen.append(list(argv))
        return 0

    monkeypatch.setattr(runner, "find_redist", lambda root: redist)
    monkeypatch.setattr(runner, "run_captured", recorder)
    report = svc.prepare_game(game["id"])
    assert report["status"] == "prepared", report
    assert report["checks"][2]["detail"] == "Proton 9.0 (Beta) (native)"
    assert len(seen) == 1 and str(steam_dir(svc) / "Proton 9.0 (Beta)" / "proton") in seen[0]
    assert str(redist) in seen[0]


def test_a_runner_that_cannot_run_is_refused(svc, tmp_path):
    game = _unreal_game(svc, tmp_path)
    with pytest.raises(GameDockError):
        svc.set_game_software(game["id"], runtime_id="flatpak:Proton Hotfix")
    with pytest.raises(GameDockError):
        svc.set_game_software(game["id"], renderer="vulkan")  # the game ships no Vulkan RHI
    assert svc.get_game(game["id"])["runtime_id"] == "auto"


def test_list_runtimes_adds_runners_of_the_flatpak_data_folder(svc, steam_home):  # noqa: F811
    extra = steam_home / ".var/app/com.valvesoftware.Steam/data/Steam/compatibilitytools.d/GE-Proton9-20"
    _write(extra / "proton", "#!/bin/sh\n")
    _write(extra / "toolmanifest.vdf", '"manifest"\n{\n "require_tool_appid" "1628350"\n}\n')
    ids = [r["id"] for r in svc.list_runtimes()]
    assert "flatpak:GE-Proton9-20" in ids
    assert ids.count("flatpak:GE-Proton10-25") == 1
    added = next(r for r in svc.list_runtimes() if r["id"] == "flatpak:GE-Proton9-20")
    assert added["runtime_path"].endswith("SteamLinuxRuntime_sniper/_v2-entry-point")
    assert added["steam_root"].endswith(FLATPAK)


def steam_dir(svc: GameService) -> Path:
    return Path.home() / "Games" / "SteamLibrary" / "steamapps" / "common"
