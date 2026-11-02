"""Runner: command construction, process identity, redaction, bounded capture."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from gamedock import runner
from gamedock.errors import GameDockError


def game_for(tmp_path, **over):
    root = tmp_path / "Game Dir %ñ"
    root.mkdir(exist_ok=True)
    base = {
        "id": "gid",
        "exe": str(root / "Game.exe"),
        "platform": "windows",
        "working_dir": str(root),
        "args": ["-extra"],
        "engine": "unreal",
        "fullscreen": True,
        "renderer": "dx12",
        "app_id": "526870",
        "prefix_path": str(tmp_path / "state/compatdata"),
        "userdata_path": str(tmp_path / "state/userdata"),
        "writable_game_dir": False,
    }
    base.update(over)
    return base


def runtime_for(tmp_path, backend="flatpak"):
    steam = tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    if backend == "native":
        steam = tmp_path / ".local/share/Steam"
    common = steam / "steamapps/common"
    return {
        "id": f"{backend}:Proton - Experimental",
        "name": "Proton - Experimental",
        "backend": backend,
        "proton_path": str(common / "Proton - Experimental/proton"),
        "runtime_path": str(common / "SteamLinuxRuntime_4/_v2-entry-point"),
        "steam_root": str(steam),
        "available": True,
    }


def test_flatpak_command_keeps_proven_chain(tmp_path):
    game = game_for(tmp_path)
    cmd = runner.build_command(
        game, runtime_for(tmp_path), tmp_path / "gs", home=tmp_path, base_env={"PATH": "/bin"},
        nvidia=False, flatpak_bin="/usr/bin/flatpak",
    )
    argv = cmd.argv
    assert argv[:2] == ["/usr/bin/flatpak", "run"]
    sandbox_steam = tmp_path / ".local/share/Steam/steamapps/common"
    assert f"--command={sandbox_steam}/SteamLinuxRuntime_4/_v2-entry-point" in argv
    i = argv.index("com.valvesoftware.Steam")
    tail = argv[i + 1 :]
    assert tail[:3] == ["--verb=waitforexitandrun", "--", f"{sandbox_steam}/Proton - Experimental/proton"]
    assert tail[3:5] == ["waitforexitandrun", game["exe"]]
    assert tail[5] == f"-UserDir=Z:{tmp_path}/state/userdata/"
    assert tail[6] == f"-abslog=Z:{tmp_path}/gs/logs/unreal.log"
    assert tail[7:] == ["-dx12", "-fullscreen", "-extra"]
    assert f"--filesystem={tmp_path}/Game Dir %ñ:ro" in argv
    assert f"--filesystem={tmp_path}/state/compatdata:rw" in argv
    assert f"--filesystem={tmp_path}/state/userdata:rw" in argv
    assert f"--filesystem={tmp_path}/gs:rw" in argv
    assert f"--cwd={game['working_dir']}" in argv
    assert f"--env=STEAM_COMPAT_DATA_PATH={tmp_path}/state/compatdata" in argv
    assert f"--env=STEAM_COMPAT_CLIENT_INSTALL_PATH={tmp_path}/.local/share/Steam" in argv
    assert "--env=STEAM_COMPAT_APP_ID=526870" in argv
    assert "--env=SteamGameId=526870" in argv
    assert not any("__NV_PRIME" in a for a in argv)
    assert all(isinstance(a, str) for a in argv)


def test_writable_game_dir_and_nvidia_offload(tmp_path):
    cmd = runner.build_command(
        game_for(tmp_path, writable_game_dir=True), runtime_for(tmp_path), tmp_path / "gs",
        home=tmp_path, base_env={}, nvidia=True, flatpak_bin="flatpak",
    )
    assert f"--filesystem={tmp_path}/Game Dir %ñ:rw" in cmd.argv
    assert "--env=__NV_PRIME_RENDER_OFFLOAD=1" in cmd.argv
    assert "--env=__GLX_VENDOR_LIBRARY_NAME=nvidia" in cmd.argv


def test_generic_windows_game_gets_no_unreal_flags(tmp_path):
    cmd = runner.build_command(
        game_for(tmp_path, engine="generic", args=["--a"], app_id=""), runtime_for(tmp_path),
        tmp_path / "gs", home=tmp_path, base_env={}, nvidia=False, flatpak_bin="flatpak",
    )
    i = cmd.argv.index("waitforexitandrun", cmd.argv.index("--"))
    assert cmd.argv[i + 1 :] == [str(Path(tmp_path) / "Game Dir %ñ/Game.exe"), "--a"]
    assert not any("SteamGameId" in a or "STEAM_COMPAT_APP_ID" in a for a in cmd.argv)


def test_native_steam_backend_runs_without_flatpak(tmp_path):
    rt = runtime_for(tmp_path, "native")
    cmd = runner.build_command(
        game_for(tmp_path), rt, tmp_path / "gs", home=tmp_path, base_env={"HOME": "/h"},
        nvidia=False, flatpak_bin=None,
    )
    assert cmd.argv[:3] == [rt["runtime_path"], "--verb=waitforexitandrun", "--"]
    assert cmd.argv[3:5] == [rt["proton_path"], "waitforexitandrun"]
    assert cmd.env["STEAM_COMPAT_DATA_PATH"].endswith("state/compatdata")
    assert cmd.env["HOME"] == "/h"
    assert cmd.cwd == game_for(tmp_path)["working_dir"]


def test_linux_game_with_writable_opt_in_is_direct_argv_with_cwd(tmp_path):
    exe = tmp_path / "bin game"
    game = game_for(
        tmp_path, platform="linux", engine="generic", exe=str(exe), args=["--x", "a b"],
        working_dir=str(tmp_path), writable_game_dir=True,
    )
    cmd = runner.build_command(game, None, tmp_path / "gs", home=tmp_path, base_env={"A": "1"})
    assert cmd.argv == [str(exe), "--x", "a b"]
    assert cmd.cwd == str(tmp_path)
    assert cmd.env["A"] == "1"


def test_linux_game_default_mounts_installation_read_only(tmp_path):
    exe = tmp_path / "inst" / "bin game"
    game = game_for(
        tmp_path, platform="linux", engine="generic", exe=str(exe), args=["--x", "a b"],
        working_dir=str(tmp_path), writable_game_dir=False,
    )
    cmd = runner.build_command(
        game, None, tmp_path / "gs", home=tmp_path, base_env={"A": "1"}, bwrap="/usr/bin/bwrap"
    )
    root = str(exe.parent)
    assert cmd.argv[:7] == ["/usr/bin/bwrap", "--dev-bind", "/", "/", "--ro-bind", root, root]
    assert cmd.argv[-4:] == ["--", str(exe), "--x", "a b"]
    assert cmd.cwd == str(tmp_path)
    with pytest.raises(GameDockError, match="bwrap"):
        runner.build_command(game, None, tmp_path / "gs", home=tmp_path, base_env={})


def test_colon_in_flatpak_path_is_rejected(tmp_path):
    with pytest.raises(GameDockError, match="dos puntos"):
        runner.build_command(
            game_for(tmp_path, prefix_path=str(tmp_path / "a:b")), runtime_for(tmp_path),
            tmp_path / "gs", home=tmp_path, base_env={}, nvidia=False, flatpak_bin="flatpak",
        )


def test_flatpak_backend_without_flatpak_binary_fails(tmp_path):
    with pytest.raises(GameDockError, match="Flatpak"):
        runner.build_command(
            game_for(tmp_path), runtime_for(tmp_path), tmp_path / "gs", home=tmp_path,
            base_env={}, nvidia=False, flatpak_bin=None,
        )


def test_redist_command_uses_same_prefix_and_log(tmp_path):
    redist = tmp_path / "Game Dir %ñ/vc_redist.x64.exe"
    cmd = runner.build_redist_command(
        game_for(tmp_path), runtime_for(tmp_path), redist, tmp_path / "gs", home=tmp_path,
        base_env={}, nvidia=False, flatpak_bin="flatpak",
    )
    i = cmd.argv.index("waitforexitandrun", cmd.argv.index("--"))
    assert cmd.argv[i + 1 :] == [
        str(redist), "/install", "/quiet", "/norestart", "/log",
        f"Z:{tmp_path}/gs/logs/vc-redist-install.log",
    ]
    assert f"--env=STEAM_COMPAT_DATA_PATH={tmp_path}/state/compatdata" in cmd.argv


def test_find_redist(tmp_path):
    root = tmp_path / "g"
    path = root / "Engine/Extras/Redist/en-us/vc_redist.x64.exe"
    assert runner.find_redist(root) is None
    path.parent.mkdir(parents=True)
    path.write_text("x")
    assert runner.find_redist(root) == path


@pytest.mark.parametrize(
    "code,kind",
    [(0, "installed"), (3010, "installed"), (1641, "installed"), (1638, "newer"), (5, "failed")],
)
def test_redist_exit_classification(code, kind):
    assert runner.classify_redist_exit(code) == kind


@pytest.mark.parametrize(
    "code,kind",
    [(102, "newer"), (194, "installed"), (105, "installed"), (1, "failed")],
)
def test_redist_exit_truncated_to_eight_bits(code, kind):
    assert runner.classify_redist_exit(code) == kind


def test_redist_installer_log_wins_over_truncated_code(tmp_path):
    log = tmp_path / "vc.log"
    log.write_text("x\n[0123] Exit code: 0x666, restarting: No\n")
    assert runner.classify_redist_exit(1, runner.installer_exit_code(log)) == "newer"
    log.write_text("Exit code: 0x0\n")
    assert runner.installer_exit_code(log) == 0
    assert runner.installer_exit_code(tmp_path / "none.log") is None


def test_install_root_detection(tmp_path):
    (tmp_path / "G/Engine").mkdir(parents=True)
    assert runner.install_root(tmp_path / "G/G.exe") == tmp_path / "G"
    (tmp_path / "H/Proj/Binaries/Win64").mkdir(parents=True)
    assert runner.install_root(tmp_path / "H/Proj/Binaries/Win64/P.exe") == tmp_path / "H"
    assert runner.install_root(tmp_path / "x/y.exe") == tmp_path / "x"
    assert runner.detect_engine(tmp_path / "G/G.exe") == "unreal"
    assert runner.detect_engine(tmp_path / "H/Proj/Binaries/Win64/P.exe") == "unreal"
    assert runner.detect_engine(tmp_path / "x/y.exe") == "generic"


def test_process_identity_distinguishes_reused_pid():
    start = runner.process_start(os.getpid())
    assert start and runner.is_alive(os.getpid(), start)
    assert not runner.is_alive(os.getpid(), str(int(start) + 1))
    assert not runner.is_alive(2**22 + 12345, "1")
    assert runner.process_start(2**22 + 12345) is None


def test_redact_secrets():
    text = (
        "token=abc123 password: hunter2 Authorization: Bearer xyz.abc "
        "https://user:pw@host/x api_key=\"k-1\" ok=line"
    )
    out = runner.redact(text)
    for secret in ("abc123", "hunter2", "xyz.abc", "pw@", "k-1"):
        assert secret not in out
    assert "ok=line" in out


def test_tail_is_bounded_and_redacted(tmp_path):
    log = tmp_path / "l.log"
    log.write_text("old\n" * 100000 + "secret=zzz\nlast line\n")
    out = runner.tail(log, max_bytes=2000)
    assert len(out.encode()) <= 2100
    assert "zzz" not in out and out.endswith("last line\n")
    assert runner.tail(tmp_path / "missing.log") == ""


def test_run_captured_writes_bounded_log_and_returns_exit(tmp_path):
    log = tmp_path / "out.log"
    code = (
        "import sys;[print('x'*100) for _ in range(2000)];"
        "print('token=abc');sys.exit(7)"
    )
    seen = {}

    def on_start(pid, start):
        seen["pid"], seen["start"] = pid, start

    rc = runner.run_captured(
        [sys.executable, "-c", code], env=dict(os.environ), cwd=str(tmp_path), log_path=log,
        max_log_bytes=5000, on_start=on_start,
    )
    assert rc == 7
    assert seen["pid"] > 0 and seen["start"]
    body = log.read_text()
    assert log.stat().st_size < 6000
    assert "truncado" in body


def test_run_captured_redacts_and_missing_binary_raises(tmp_path):
    log = tmp_path / "o.log"
    runner.run_captured(
        [sys.executable, "-c", "print('password=hunter2')"], env=dict(os.environ),
        cwd=str(tmp_path), log_path=log,
    )
    assert "hunter2" not in log.read_text()
    with pytest.raises(GameDockError, match="No se pudo iniciar"):
        runner.run_captured(
            [str(tmp_path / "nope")], env={}, cwd=str(tmp_path), log_path=log
        )


def test_session_env_borrows_only_missing_vars(monkeypatch):
    class Done:
        stdout = "DISPLAY=:9\nXDG_RUNTIME_DIR=/run/x\nSECRET=no\n"
        returncode = 0

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Done())
    env = runner.session_env({"DISPLAY": ":1", "HOME": "/h"})
    assert env["DISPLAY"] == ":1"
    assert env["XDG_RUNTIME_DIR"] == "/run/x"
    assert env["HOME"] == "/h"
    assert "SECRET" not in env
