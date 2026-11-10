"""Executable ranking for extracted or installed game trees (issue #5, milestone 1)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from gamedock import exe_detect

EXE = b"MZ" + b"\x90" * 64
ELF = b"\x7fELF" + b"\x00" * 64


def tree(root: Path, files: dict[str, bytes | tuple[bytes, int]]) -> Path:
    for rel, value in files.items():
        data, mode = value if isinstance(value, tuple) else (value, 0o644)
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.chmod(path, mode)
    return root


def ranked(root: Path, title: str = "") -> list[dict]:
    return exe_detect.rank_executables(root, title)


def names(candidates: list[dict], root: Path) -> list[str]:
    return [str(Path(c["path"]).relative_to(root)) for c in candidates]


def test_unreal_prefers_the_root_bootstrap_over_the_shipping_binary(tmp_path):
    root = tree(tmp_path / "x", {
        "Game.exe": EXE,
        "Engine/Binaries/ThirdParty/readme.txt": b"",
        "Engine/Extras/Redist/en-us/vc_redist.x64.exe": EXE,
        "Game/Binaries/Win64/Game-Win64-Shipping.exe": EXE,
        "Game/Binaries/Win64/CrashReportClient.exe": EXE,
        "Game/Content/Paks/Game.pak": b"pak",
    })
    found = ranked(root)
    assert names(found, root)[:2] == ["Game.exe", "Game/Binaries/Win64/Game-Win64-Shipping.exe"]
    assert exe_detect.pick(found) == str(root / "Game.exe")
    assert "Unreal" in found[0]["reason"]
    assert all(set(c) == {"path", "score", "reason"} for c in found)
    assert all(0.0 <= c["score"] <= 1.0 for c in found)


def test_unreal_shipping_binary_alone_is_picked(tmp_path):
    root = tree(tmp_path / "x", {"Game/Binaries/Win64/Game-Win64-Shipping.exe": EXE, "Engine/x.txt": b""})
    assert exe_detect.pick(ranked(root)) == str(root / "Game/Binaries/Win64/Game-Win64-Shipping.exe")


def test_unity_game_beats_its_crash_handler(tmp_path):
    root = tree(tmp_path / "x", {
        "Game.exe": EXE, "UnityCrashHandler64.exe": EXE, "UnityPlayer.dll": b"MZ",
        "Game_Data/globalgamemanagers": b"",
    })
    found = ranked(root)
    assert exe_detect.pick(found) == str(root / "Game.exe")
    assert found[0]["reason"].startswith("Juego Unity")
    assert found[-1]["score"] < 0.1


def test_single_wrapper_folder_counts_as_the_root(tmp_path):
    root = tree(tmp_path / "x", {"Cinder Valley/CinderValley.exe": EXE, "Cinder Valley/data.pak": b""})
    found = ranked(root)
    assert found[0]["reason"].startswith("Ejecutable en la raíz")
    assert exe_detect.pick(found) == str(root / "Cinder Valley/CinderValley.exe")


@pytest.mark.parametrize("helper", ["Launcher.exe", "GameConfig.exe", "Settings.exe", "ConfigTool.exe"])
def test_launchers_and_config_tools_lose_to_the_game(tmp_path, helper):
    root = tree(tmp_path / "x", {"Game.exe": EXE, helper: EXE})
    found = ranked(root)
    assert exe_detect.pick(found) == str(root / "Game.exe")
    tool = next(c for c in found if c["path"].endswith(helper))
    assert "Lanzador" in tool["reason"]


def test_a_launcher_alone_is_ambiguous_not_guessed(tmp_path):
    root = tree(tmp_path / "x", {"Launcher.exe": EXE, "data.pak": b""})
    found = ranked(root)
    assert len(found) == 1 and exe_detect.pick(found) is None


@pytest.mark.parametrize("name", ["setup.exe", "unins000.exe", "Uninstall.exe", "Game-Installer.exe"])
def test_installers_are_never_picked(tmp_path, name):
    root = tree(tmp_path / "x", {name: EXE, "setup-1.bin": b"payload"})
    found = ranked(root)
    assert found and found[0]["score"] < exe_detect.THRESHOLD
    assert exe_detect.pick(found) is None
    assert "nstalador" in found[0]["reason"]


@pytest.mark.parametrize("rel", [
    "_CommonRedist/vcredist/2019/VC_redist.x64.exe",
    "_CommonRedist/DirectX/Jun2010/DXSETUP.exe",
    "_CommonRedist/DotNet/4.8/dotNetFx48_Full_x86_x64.exe",
    "Redist/vcredist_x86.exe",
    "oalinst.exe",
    "PhysX_9.21_SystemSoftware.exe",
])
def test_redistributables_rank_at_the_bottom(tmp_path, rel):
    root = tree(tmp_path / "x", {"Game.exe": EXE, rel: EXE})
    found = ranked(root)
    assert exe_detect.pick(found) == str(root / "Game.exe")
    redist = next(c for c in found if c["path"].endswith(Path(rel).name))
    assert redist["score"] < 0.1 and "redistribuible" in redist["reason"]


@pytest.mark.parametrize("rel", [
    "EasyAntiCheat/EasyAntiCheat_EOS_Setup.exe", "BattlEye/BEService_x64.exe", "EasyAntiCheat_Setup.exe",
])
def test_anticheat_setups_rank_at_the_bottom(tmp_path, rel):
    root = tree(tmp_path / "x", {"Game.exe": EXE, rel: EXE})
    found = ranked(root)
    assert exe_detect.pick(found) == str(root / "Game.exe")
    anti = next(c for c in found if c["path"].endswith(Path(rel).name))
    assert anti["score"] < 0.1 and "antitrampas" in anti["reason"]


@pytest.mark.parametrize("name", ["CrashReportClient.exe", "crashpad_handler.exe", "BugSplatHD64.exe",
                                  "CrashSender1403.exe"])
def test_crash_reporters_rank_at_the_bottom(tmp_path, name):
    root = tree(tmp_path / "x", {"Game.exe": EXE, name: EXE})
    found = ranked(root)
    reporter = next(c for c in found if c["path"].endswith(name))
    assert reporter["score"] < 0.1 and "errores" in reporter["reason"]
    assert exe_detect.pick(found) == str(root / "Game.exe")


def test_two_plain_executables_are_ambiguous_until_the_title_decides(tmp_path):
    root = tree(tmp_path / "x", {"Alpha.exe": EXE, "Beta.exe": EXE})
    assert exe_detect.pick(ranked(root)) is None
    found = ranked(root, "Beta v1.3.2 (Deluxe Edition)")
    assert exe_detect.pick(found) == str(root / "Beta.exe")
    assert "título" in found[0]["reason"]


def test_title_match_survives_spaces_and_punctuation(tmp_path):
    root = tree(tmp_path / "x", {"OrbitalFreightCo.exe": EXE, "Tools.exe": EXE})
    assert exe_detect.pick(ranked(root, "Orbital Freight Co.")) == str(root / "OrbitalFreightCo.exe")


def test_only_real_programs_count(tmp_path):
    root = tree(tmp_path / "x", {
        "Game.exe": EXE, "fake.exe": b"<html>", "lib.so": (ELF, 0o755),
        "run.sh": (b"#!/bin/sh\n", 0o755), "native": (ELF, 0o755), "noexec": (ELF, 0o644),
    })
    assert sorted(names(ranked(root), root)) == ["Game.exe", "native"]


def test_symlinks_are_ignored_and_never_followed(tmp_path):
    outside = tree(tmp_path / "outside", {"Evil.exe": EXE})
    root = tree(tmp_path / "x", {"Game.exe": EXE})
    (root / "link.exe").symlink_to(outside / "Evil.exe")
    (root / "linkdir").symlink_to(outside, target_is_directory=True)
    assert names(ranked(root), root) == ["Game.exe"]


def test_native_unity_build_is_recognised(tmp_path):
    root = tree(tmp_path / "x", {"Game.x86_64": (ELF, 0o755), "Game_Data/level0": b""})
    found = ranked(root)
    assert exe_detect.pick(found) == str(root / "Game.x86_64")


def test_deeper_plain_executables_score_lower(tmp_path):
    root = tree(tmp_path / "x", {"Game.exe": EXE, "bin/tools/deep/Other.exe": EXE})
    found = ranked(root)
    assert names(found, root)[0] == "Game.exe"
    assert found[0]["score"] > found[1]["score"]


def test_empty_or_missing_tree_gives_nothing(tmp_path):
    assert ranked(tmp_path) == []
    assert ranked(tmp_path / "missing") == []
    assert exe_detect.pick([]) is None


def test_walk_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(exe_detect, "MAX_ENTRIES", 20)
    root = tree(tmp_path / "x", {f"d{i}/f{i}.exe": EXE for i in range(60)})
    assert len(ranked(root)) <= 20


def test_pick_needs_a_clear_winner():
    assert exe_detect.pick([{"path": "/a", "score": 0.9, "reason": ""},
                            {"path": "/b", "score": 0.85, "reason": ""}]) is None
    assert exe_detect.pick([{"path": "/a", "score": 0.9, "reason": ""},
                            {"path": "/b", "score": 0.6, "reason": ""}]) == "/a"
    assert exe_detect.pick([{"path": "/a", "score": 0.3, "reason": ""}]) is None
    # unsorted input is handled
    assert exe_detect.pick([{"path": "/b", "score": 0.2, "reason": ""},
                            {"path": "/a", "score": 0.9, "reason": ""}]) == "/a"
