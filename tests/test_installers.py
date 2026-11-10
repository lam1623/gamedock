"""Installer signatures, silent switches, shipped redistributables and the Proton command builder."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest

from gamedock import installers, runner
from gamedock.downloads import Cancelled
from gamedock.errors import GameDockError

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
STUB = b"MZ" + b"\x90" * 1022


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def inno_exe(path: Path) -> Path:
    return write(path, STUB + b"\x00" * 4096 + b"Inno Setup Setup Data (6.2.2)" + b"\x00" * 512)


def nsis_exe(path: Path) -> Path:
    return write(path, STUB + b"\x00" * 2048 + b"\xef\xbe\xad\xdeNullsoftInst" + b"\x00" * 512)


# ---- classify ---------------------------------------------------------------------------------


def test_classify_reads_signatures_not_names(tmp_path):
    assert installers.classify(inno_exe(tmp_path / "anything.exe")) == "inno"
    assert installers.classify(nsis_exe(tmp_path / "setup.exe")) == "nsis"
    assert installers.classify(write(tmp_path / "pkg.bin", OLE + b"\x00" * 600)) == "msi"
    assert installers.classify(write(tmp_path / "setup2.exe", STUB + b"\x00" * 900)) == "unknown"
    assert installers.classify(write(tmp_path / "notes.exe", b"Inno Setup Setup Data")) == "unknown"
    assert installers.classify(tmp_path / "missing.exe") == "unknown"


def test_classify_finds_inno_loader_marker_at_0x30(tmp_path):
    data = bytearray(STUB + b"\x00" * 200)
    data[0x30:0x34] = b"Inno"
    assert installers.classify(write(tmp_path / "s.exe", bytes(data))) == "inno"


def test_classify_scan_is_bounded_and_sees_markers_across_chunks(tmp_path, monkeypatch):
    monkeypatch.setattr(installers, "CHUNK", 64)
    split = write(tmp_path / "split.exe", STUB + b"\x00" * (64 * 20 - 1030) + b"NullsoftInst" + b"\x00" * 64)
    assert installers.classify(split) == "nsis"
    monkeypatch.setattr(installers, "SCAN_LIMIT", 2048)
    far = write(tmp_path / "far.exe", STUB + b"\x00" * 8192 + b"NullsoftInst")
    assert installers.classify(far) == "unknown"


# ---- silent switches --------------------------------------------------------------------------


def test_silent_args_per_kind():
    target = r"Z:\data\installs\abc\game"
    assert installers.silent_args("inno", target) == [
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", rf"/DIR={target}"]
    nsis = installers.silent_args("nsis", target)
    assert nsis == ["/S", rf"/D={target}"] and nsis[-1].startswith("/D=") and '"' not in nsis[-1]
    assert installers.silent_args("msi", target) == ["/qn", "/norestart", rf"TARGETDIR={target}"]
    assert installers.silent_args("unknown", target) is None


def test_nsis_cannot_take_a_path_with_spaces_silently():
    # /D= must be last and unquoted, so a path with spaces would be cut: use the window instead
    assert installers.silent_args("nsis", r"Z:\My Games\x") is None
    assert installers.silent_args("inno", r"Z:\My Games\x")[-1] == r"/DIR=Z:\My Games\x"


def test_win_path_maps_through_z_drive(tmp_path):
    assert installers.win_path(Path("/home/u/a b/game")) == r"Z:\home\u\a b\game"
    with pytest.raises(GameDockError):
        installers.win_path(Path("relative/x"))


def test_install_invocation_uses_msiexec_for_msi(tmp_path):
    msi = write(tmp_path / "game.msi", OLE)
    exe, args = installers.install_invocation("msi", msi, Path("/t/game"))
    assert exe == "msiexec" and args == ["/i", installers.win_path(msi), "/qn", "/norestart", r"TARGETDIR=Z:\t\game"]
    inno = inno_exe(tmp_path / "setup.exe")
    assert installers.install_invocation("inno", inno, Path("/t/game")) == (
        str(inno), ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", r"/DIR=Z:\t\game"])
    assert installers.install_invocation("unknown", inno, Path("/t/game")) == (str(inno), None)


# ---- installers inside a tree -----------------------------------------------------------------


def test_find_installer_prefers_a_recognised_top_level_setup(tmp_path):
    root = tmp_path / "x"
    write(root / "Repack/setup-1.bin", b"payload")
    nsis_exe(root / "Repack/install.exe")
    inno_exe(root / "Repack/setup.exe")
    inno_exe(root / "Repack/unins000.exe")
    write(root / "Repack/MD5/QuickSFV.exe", STUB)
    assert installers.find_installer(root) == str(root / "Repack/setup.exe")


def test_find_installer_ignores_redists_anticheat_and_nested_setups(tmp_path):
    root = tmp_path / "x"
    write(root / "Game.exe", STUB)
    write(root / "EasyAntiCheat_Setup.exe", STUB)
    write(root / "vcredist_x64_setup.exe", STUB)
    inno_exe(root / "Tools/deep/setup.exe")
    assert installers.find_installer(root) is None


def test_find_installer_accepts_msi_and_unknown_named_setups(tmp_path):
    write(tmp_path / "a/Game.msi", OLE + b"\x00" * 64)
    assert installers.find_installer(tmp_path / "a") == str(tmp_path / "a/Game.msi")
    write(tmp_path / "b/Setup.exe", STUB)
    assert installers.find_installer(tmp_path / "b") == str(tmp_path / "b/Setup.exe")
    write(tmp_path / "c/fake.msi", b"not ole")
    assert installers.find_installer(tmp_path / "c") is None


# ---- redistributables -------------------------------------------------------------------------


def test_find_redistributables_uses_each_kind_switches(tmp_path):
    root = tmp_path / "game"
    write(root / "Game.exe", STUB)
    write(root / "_CommonRedist/vcredist/2019/VC_redist.x64.exe", STUB)
    write(root / "_CommonRedist/vcredist/2019/VC_redist.x86.exe", STUB)
    write(root / "_CommonRedist/vcredist/2013/vcredist_x64.exe", STUB)
    write(root / "Redist/vcredist_2008_x86.exe", STUB)
    write(root / "_CommonRedist/DirectX/Jun2010/DXSETUP.exe", STUB)
    write(root / "_CommonRedist/DotNet/4.8/dotNetFx48_Full_x86_x64.exe", STUB)
    write(root / "redist/dxwebsetup.exe", STUB)
    write(root / "Tools/vcredist_x64.exe", STUB)  # not in a redist folder: not ours to run
    write(root / "_CommonRedist/vcredist/2019/readme.txt", b"")
    found = {str(Path(r["path"]).relative_to(root)): r for r in installers.find_redistributables(root)}
    assert found["_CommonRedist/vcredist/2019/VC_redist.x64.exe"]["args"] == ["/install", "/quiet", "/norestart"]
    assert found["_CommonRedist/vcredist/2019/VC_redist.x86.exe"]["kind"] == "vcredist"
    assert found["_CommonRedist/vcredist/2013/vcredist_x64.exe"]["args"] == ["/q", "/norestart"]
    assert found["Redist/vcredist_2008_x86.exe"]["args"] == ["/q", "/norestart"]
    assert found["_CommonRedist/DirectX/Jun2010/DXSETUP.exe"] == {
        "path": str(root / "_CommonRedist/DirectX/Jun2010/DXSETUP.exe"), "kind": "directx",
        "args": ["/silent"], "label": "DirectX"}
    assert set(found) == {
        "_CommonRedist/vcredist/2019/VC_redist.x64.exe", "_CommonRedist/vcredist/2019/VC_redist.x86.exe",
        "_CommonRedist/vcredist/2013/vcredist_x64.exe", "Redist/vcredist_2008_x86.exe",
        "_CommonRedist/DirectX/Jun2010/DXSETUP.exe",
    }  # .NET is skipped (Proton ships Wine Mono); the web DirectX setup needs the network


def test_find_redistributables_ignores_fakes_links_and_is_bounded(tmp_path, monkeypatch):
    root = tmp_path / "game"
    write(root / "Redist/vcredist_x64.exe", b"not a program")
    outside = write(tmp_path / "elsewhere/DXSETUP.exe", STUB)
    (root / "DirectX").mkdir(parents=True)
    (root / "DirectX/DXSETUP.exe").symlink_to(outside)
    assert installers.find_redistributables(root) == []
    monkeypatch.setattr(installers, "MAX_REDISTS", 2)
    for year in (2015, 2017, 2019, 2022):
        write(root / f"Redist/{year}/VC_redist.x64.exe", STUB)
    assert len(installers.find_redistributables(root)) == 2


# ---- Proton command builder -------------------------------------------------------------------

NATIVE = {"id": "native:Proton 9.0", "name": "Proton 9.0", "backend": "native", "available": True,
          "proton_path": "/steam/common/Proton 9.0/proton", "runtime_path": "/steam/common/SLR/_v2-entry-point",
          "steam_root": "/steam"}
FLATPAK = {**NATIVE, "id": "flatpak:Proton 9.0", "backend": "flatpak", "steam_root": "/h/.var/app/x/Steam"}


def record(tmp_path, *, writable=True) -> dict:
    root = tmp_path / "installs" / "i1"
    exe = write(root / "game" / "Game.exe", STUB)
    return {"id": "g1", "exe": str(exe), "working_dir": str(exe.parent), "platform": "windows",
            "prefix_path": str(root / "prefix"), "userdata_path": str(root / "userdata"),
            "writable_game_dir": writable, "app_id": "", "runtime_id": "auto"}


def test_build_windows_command_runs_any_exe_in_the_prefix_like_the_redist_builder(tmp_path):
    game = record(tmp_path)
    state = tmp_path / "installs" / "i1"
    tool = str(tmp_path / "installs/i1/game/_CommonRedist/DirectX/DXSETUP.exe")
    cmd = installers.build_windows_command(game, NATIVE, tool, ["/silent"], state, home=Path("/h"),
                                           base_env={"PATH": "/usr/bin"}, nvidia=False)
    assert isinstance(cmd, runner.Command)
    assert cmd.argv == [NATIVE["runtime_path"], "--verb=waitforexitandrun", "--", NATIVE["proton_path"],
                        "waitforexitandrun", tool, "/silent"]
    assert cmd.env["STEAM_COMPAT_DATA_PATH"] == game["prefix_path"] and cmd.env["PATH"] == "/usr/bin"
    redist = runner.build_redist_command(game, NATIVE, Path(tool), state, home=Path("/h"),
                                         base_env={"PATH": "/usr/bin"}, nvidia=False)
    assert redist.argv[:5] == cmd.argv[:5] and redist.env == cmd.env


def test_build_windows_command_through_flatpak_grants_prefix_and_state(tmp_path):
    game = record(tmp_path, writable=False)
    installer = write(tmp_path / "downloads/setup.exe", STUB)
    game = {**game, "exe": str(installer), "working_dir": str(installer.parent)}
    state = tmp_path / "installs" / "i1"
    cmd = installers.build_windows_command(game, FLATPAK, str(installer), ["/S"], state, home=Path("/h"),
                                           base_env={}, nvidia=False, flatpak_bin="/usr/bin/flatpak")
    assert cmd.argv[:2] == ["/usr/bin/flatpak", "run"]
    assert f"--filesystem={installer.parent}:ro" in cmd.argv
    assert f"--filesystem={state}:rw" in cmd.argv and f"--filesystem={game['prefix_path']}:rw" in cmd.argv
    assert cmd.argv[-2:] == [str(installer), "/S"]


def test_build_windows_command_keeps_the_read_only_guard(tmp_path):
    game = record(tmp_path, writable=False)
    with pytest.raises(GameDockError, match="solo lectura"):
        installers.build_windows_command(game, NATIVE, game["exe"], [], tmp_path / "installs/i1/game",
                                         home=Path("/h"), base_env={}, nvidia=False)


# ---- process supervision (harmless /bin/sh children only) -------------------------------------


def sh(script: str, tmp_path) -> runner.Command:
    return runner.Command(["/bin/sh", "-c", script], {"PATH": os.environ.get("PATH", "/usr/bin")}, str(tmp_path))


def test_run_setup_returns_the_exit_code_and_logs_output(tmp_path):
    started = []
    code = installers.run_setup(sh("echo hello; exit 3", tmp_path), log_path=tmp_path / "logs/x.log",
                                timeout=30, on_start=lambda pid, start: started.append(pid))
    assert code == 3 and started and "hello" in (tmp_path / "logs/x.log").read_text()


def test_run_setup_cancel_kills_the_owned_group_promptly(tmp_path):
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        installers.run_setup(sh("sleep 30 & sleep 30; wait", tmp_path), log_path=tmp_path / "c.log",
                             timeout=60, cancel=cancel)
    assert time.monotonic() - began < 10


def test_run_setup_with_cancel_already_set_starts_nothing(tmp_path):
    cancel = threading.Event()
    cancel.set()
    marker = tmp_path / "ran"
    with pytest.raises(Cancelled):
        installers.run_setup(sh(f"touch {marker}", tmp_path), log_path=tmp_path / "n.log", timeout=5,
                             cancel=cancel)
    assert not marker.exists()


def test_run_setup_reports_a_missing_program(tmp_path):
    cmd = runner.Command([str(tmp_path / "nope")], {}, str(tmp_path))
    with pytest.raises(GameDockError):
        installers.run_setup(cmd, log_path=tmp_path / "m.log", timeout=5)


# ---- default runner seam ----------------------------------------------------------------------


def test_proton_runner_builds_in_the_prefix_and_hands_off_to_the_executor(tmp_path):
    seen = {}

    def fake_run(cmd, *, log_path, timeout, cancel=None, on_start=None):
        seen.update(cmd=cmd, log=log_path, timeout=timeout)
        return 0

    proton = installers.ProtonRunner(home=Path("/h"), discover=lambda: [NATIVE], execute=fake_run,
                                     flatpak_bin=None, base_env={"PATH": "/usr/bin"})
    game = record(tmp_path)
    state = tmp_path / "installs/i1"
    assert proton.run_windows(game, "/x/DXSETUP.exe", ["/silent"], state_dir=state,
                              log_path=state / "logs/dx.log", timeout=900) == 0
    assert seen["cmd"].argv[-2:] == ["/x/DXSETUP.exe", "/silent"] and seen["timeout"] == 900
    assert Path(game["prefix_path"]).is_dir() and (state / "logs").is_dir()


def test_proton_runner_without_a_runtime_explains_what_to_install(tmp_path):
    proton = installers.ProtonRunner(home=Path("/h"), discover=lambda: [{**NATIVE, "available": False}],
                                     execute=lambda *a, **k: pytest.fail("must not run"))
    with pytest.raises(GameDockError, match="Proton"):
        proton.run_windows(record(tmp_path), "/x/setup.exe", [], state_dir=tmp_path / "s",
                           log_path=tmp_path / "s/l.log")


def test_module_never_imports_qt():
    assert "PySide6" not in Path(installers.__file__).read_text()


def test_run_setup_cancel_does_not_wait_for_an_escaped_child_holding_the_output(tmp_path, monkeypatch):
    # a descendant in its own session keeps stdout open: the cancel must not wait for the timeout
    monkeypatch.setattr(installers, "CANCEL_GRACE", 0.5)
    pidfile = tmp_path / "escaped.pid"
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    began = time.monotonic()
    try:
        with pytest.raises(Cancelled):
            installers.run_setup(sh(f"setsid sh -c 'echo $$ > {pidfile}; exec sleep 30' & sleep 30", tmp_path),
                                 log_path=tmp_path / "e.log", timeout=20, cancel=cancel)
        assert time.monotonic() - began < 5
    finally:
        for _ in range(50):
            if pidfile.exists() and pidfile.read_text().strip():
                break
            time.sleep(0.05)
        if pidfile.exists() and pidfile.read_text().strip():
            try:
                os.kill(int(pidfile.read_text()), 9)  # exactly the process this test started
            except ProcessLookupError:
                pass
