"""Regressions for the independent release review findings GD-01 .. GD-05.

Every fixture lives under pytest's tmp_path (inherited TMPDIR). Native fixtures keep the
installation directory separate from the output/state directories they write to.
"""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from gamedock import desktop, runner
from gamedock.errors import GameDockError
from gamedock.service import GameService

SRC = Path(__file__).resolve().parents[1] / "src"

# Native game fixture: records its PID in the output dir, waits for a private finish file
# with a finite self-exit fallback (20 s), exits 0.
WAITING_GAME = """#!/bin/sh
out="$1"
echo $$ >> "$out/pids"
i=0
while [ ! -e "$out/finish-$$" ] && [ $i -lt 400 ]; do sleep 0.05; i=$((i+1)); done
exit 0
"""

# Writes beside its own executable (installation dir) and into a separate output dir.
WRITER_GAME = """#!/bin/sh
printf changed > "$(dirname "$0")/original-marker"
printf ok > "$1/outside"
"""

FAKE_FLATPAK = """#!/bin/sh
d="$FAKE_DIR"
printf '%s\\n' "---" "$@" >> "$d/calls.log"
case "$*" in
  *vc_redist*)
    prev=""
    for a in "$@"; do
      if [ "$prev" = "/log" ]; then log="${a#Z:}"; fi
      prev="$a"
    done
    [ -f "$d/redist_sleep" ] && sleep "$(cat "$d/redist_sleep")"
    if [ -f "$d/redist_log" ] && [ -n "$log" ]; then cat "$d/redist_log" > "$log"; fi
    f="$d/redist_exit" ;;
  *) echo game >> "$d/game_calls"; f="$d/game_exit" ;;
esac
c=0
[ -f "$f" ] && read -r c < "$f"
exit "$c"
"""


def script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


def wait_for(fn, timeout=15.0, interval=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("timeout")


def pid_alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    bindir = tmp_path / "bin"
    fake = tmp_path / "fake"
    fake.mkdir()
    script(bindir / "flatpak", FAKE_FLATPAK)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}")
    monkeypatch.setenv("FAKE_DIR", str(fake))
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.delenv("GAMEDOCK_RUN_GENERATION", raising=False)
    out = tmp_path / "output"
    out.mkdir()
    return {"home": home, "fake": fake, "tmp": tmp_path, "bin": bindir, "out": out}


def make_steam(home: Path) -> None:
    root = home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    common = root / "steamapps/common"
    (common / "Proton - Experimental").mkdir(parents=True)
    (common / "Proton - Experimental/proton").write_text("#!/bin/sh\n")
    (common / "Proton - Experimental/toolmanifest.vdf").write_text(
        '"manifest"\n{\n "require_tool_appid" "4183110"\n}\n'
    )
    script(common / "SteamLinuxRuntime_4/_v2-entry-point", "#!/bin/sh\n")
    (root / "steamapps/appmanifest_4183110.acf").write_text(
        '"AppState"\n{\n "appid" "4183110"\n "installdir" "SteamLinuxRuntime_4"\n}\n'
    )


def windows_game(svc: GameService, env) -> dict:
    make_steam(env["home"])
    root = env["tmp"] / "install" / "Win Game"
    (root / "Engine").mkdir(parents=True)
    exe = root / "Game.exe"
    exe.write_text("MZ")
    redist = root / "Engine/Extras/Redist/en-us/vc_redist.x64.exe"
    redist.parent.mkdir(parents=True)
    redist.write_text("MZ")
    return svc.add_game({"name": "W", "exe": str(exe), "app_id": "526870"})


def native_game(svc: GameService, env, body: str = WAITING_GAME) -> dict:
    exe = script(env["tmp"] / "install" / "native game" / "run.sh", body)
    return svc.add_game({"name": "Native", "exe": str(exe), "args": [str(env["out"])]})


def read_pids(out: Path) -> list[int]:
    path = out / "pids"
    if not path.exists():
        return []
    return [int(x) for x in path.read_text().split()]


def release_all(out: Path) -> None:
    for pid in read_pids(out):
        (out / f"finish-{pid}").touch()


# ---- GD-01: cross-process launch reservation and generation-owned updates ------------------

CALLER = r"""
import json, sys, time
from pathlib import Path
from gamedock.service import GameService
data, gid, sync, name = sys.argv[1:5]
svc = GameService(data)
original = svc._command
def gated(game):
    cmd = original(game)
    Path(sync, name).touch()
    end = time.monotonic() + 3
    while time.monotonic() < end and len(list(Path(sync).iterdir())) < 2:
        time.sleep(0.01)
    return cmd
svc._command = gated
print(json.dumps(svc.launch_game(gid)))
"""


def _assert_single_owned_run(svc: GameService, game_id: str, out: Path, results: list[dict]):
    pids = wait_for(lambda: read_pids(out))
    time.sleep(1.5)  # leave room for a duplicate fixture to show up
    pids = read_pids(out)
    assert len(pids) == 1, f"two game processes were started: {pids}"
    assert all(r["status"] == "running" for r in results), results
    status = svc.game_status(game_id)
    assert status["status"] == "running" and status["pid"] is not None
    (out / f"finish-{pids[0]}").touch()
    wait_for(lambda: not pid_alive(pids[0]))
    final = wait_for(lambda: (s := svc.game_status(game_id))["status"] != "running" and s)
    assert final["status"] == "exited" and final["exit_code"] == 0, final


def test_gd01_two_caller_processes_start_only_one_game(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env)
    sync = env["tmp"] / "sync"
    sync.mkdir()
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", CALLER, str(svc.data_dir), game["id"], str(sync), name],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for name in ("a", "b")
    ]
    try:
        results = []
        for proc in procs:
            stdout, stderr = proc.communicate(timeout=30)
            assert proc.returncode == 0, stderr
            results.append(json.loads(stdout))
        _assert_single_owned_run(svc, game["id"], env["out"], results)
    finally:
        release_all(env["out"])


def test_gd01_two_caller_threads_start_only_one_game(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env)
    barrier = threading.Barrier(2)
    original = svc._command

    def gated(g):
        cmd = original(g)
        try:
            barrier.wait(2)
        except threading.BrokenBarrierError:
            pass
        return cmd

    svc._command = gated
    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(svc.launch_game, [game["id"], game["id"]]))
        _assert_single_owned_run(svc, game["id"], env["out"], results)
    finally:
        release_all(env["out"])


def test_gd01_foreign_or_duplicate_worker_cannot_touch_live_generation(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env)
    try:
        assert svc.launch_game(game["id"])["status"] == "running"
        pids = wait_for(lambda: read_pids(env["out"]))
        before = svc.storage.get_run(game["id"])
        cli = [sys.executable, "-m", "gamedock", "--data-dir", str(svc.data_dir), "_run", game["id"]]
        stale = subprocess.run(
            cli, env={**os.environ, "GAMEDOCK_RUN_GENERATION": "not-the-owner"},
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert stale.returncode != 0
        duplicate = subprocess.run(cli, capture_output=True, text=True, timeout=30, check=False)
        assert duplicate.returncode != 0
        with pytest.raises(GameDockError):
            svc.run_game(game["id"])
        time.sleep(0.5)
        assert read_pids(env["out"]) == pids
        after = svc.storage.get_run(game["id"])
        assert after["generation"] == before["generation"]
        assert after["state"] == "running" and after["pid"] == before["pid"]
        assert svc.game_status(game["id"])["status"] == "running"
    finally:
        release_all(env["out"])
    wait_for(lambda: svc.game_status(game["id"])["status"] == "exited")


def test_gd01_starting_record_is_kept_while_its_owner_lives(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env)
    me = os.getpid()
    svc.storage.set_run(game["id"], {
        "state": "starting", "generation": "g-owner", "owner_pid": me,
        "owner_start": runner.process_start(me), "worker_pid": None, "worker_start": None,
        "pid": None, "pid_start": None, "started_at": time.time() - 3600,
    })
    svc.storage.update_game(game["id"], {"status": "running"})
    assert svc.game_status(game["id"])["status"] == "running"
    assert svc.launch_game(game["id"])["status"] == "running"
    assert read_pids(env["out"]) == []
    assert svc.storage.get_run(game["id"])["generation"] == "g-owner"


def test_gd01_direct_run_game_still_works_for_smoke_tests(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env, WRITER_GAME)
    assert svc.run_game(game["id"]) == 0
    status = svc.game_status(game["id"])
    assert status["status"] == "exited" and status["exit_code"] == 0


def test_gd01_launch_is_refused_while_preparation_runs(env):
    svc = GameService(env["tmp"] / "data", worker_argv=[sys.executable, "-m", "gamedock"])
    game = windows_game(svc, env)
    (env["fake"] / "redist_sleep").write_text("2")
    with ThreadPoolExecutor(1) as pool:
        prep = pool.submit(svc.prepare_game, game["id"])
        wait_for(lambda: (env["fake"] / "calls.log").exists())
        res = svc.launch_game(game["id"])
        assert res["status"] == "failed" and "prepar" in res["message"].lower()
        assert prep.result(timeout=30)["status"] == "prepared"
    assert not (env["fake"] / "game_calls").exists()
    assert svc.get_game(game["id"])["status"] == "prepared"


# ---- GD-02: read-only installation directory for native games -----------------------------


def test_gd02_native_default_cannot_write_installation_dir(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env, WRITER_GAME)
    assert game["writable_game_dir"] is False
    svc.run_game(game["id"])
    assert not (Path(game["exe"]).parent / "original-marker").exists()
    assert (env["out"] / "outside").read_text() == "ok"


def test_gd02_native_explicit_opt_in_can_write_installation_dir(env):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env, WRITER_GAME)
    svc.update_game(game["id"], {"writable_game_dir": True})
    assert svc.run_game(game["id"]) == 0
    assert (Path(game["exe"]).parent / "original-marker").read_text() == "changed"
    assert (env["out"] / "outside").read_text() == "ok"


def test_gd02_without_enforcement_backend_fails_actionably(env, monkeypatch):
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env, WRITER_GAME)
    monkeypatch.setattr(runner, "find_bwrap", lambda: None)
    with pytest.raises(GameDockError, match="bwrap"):
        svc.run_game(game["id"])
    res = svc.launch_game(game["id"])
    assert res["status"] == "failed" and "bwrap" in res["message"]
    assert not (env["out"] / "outside").exists()
    assert not (Path(game["exe"]).parent / "original-marker").exists()


def test_gd02_broken_enforcement_backend_fails_actionably(env, monkeypatch):
    broken = script(env["bin"] / "bwrap", "#!/bin/sh\nexit 1\n")
    monkeypatch.setattr(runner, "find_bwrap", lambda: str(broken))
    svc = GameService(env["tmp"] / "data")
    game = native_game(svc, env, WRITER_GAME)
    with pytest.raises(GameDockError, match="bwrap"):
        svc.run_game(game["id"])
    assert not (env["out"] / "outside").exists()


def _runtime(tmp_path: Path) -> dict:
    steam = tmp_path / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    common = steam / "steamapps/common"
    return {
        "id": "flatpak:Proton - Experimental", "name": "Proton - Experimental",
        "backend": "flatpak", "proton_path": str(common / "Proton - Experimental/proton"),
        "runtime_path": str(common / "SteamLinuxRuntime_4/_v2-entry-point"),
        "steam_root": str(steam), "available": True,
    }


@pytest.mark.parametrize("writable", [False, True])
def test_gd02_windows_inner_runtime_matches_outer_grant(tmp_path, writable):
    root = tmp_path / "Win Game"
    game = {
        "id": "g", "name": "W", "exe": str(root / "Game.exe"), "platform": "windows",
        "working_dir": str(root), "args": [], "engine": "generic", "fullscreen": False,
        "renderer": "auto", "runtime_id": "auto", "app_id": "", "writable_game_dir": writable,
        "prefix_path": str(tmp_path / "prefix"), "userdata_path": str(tmp_path / "userdata"),
    }
    cmd = runner.build_command(
        game, _runtime(tmp_path), tmp_path / "state", home=tmp_path, base_env={},
        nvidia=False, flatpak_bin="/usr/bin/flatpak",
    )
    envs = dict(a[len("--env="):].split("=", 1) for a in cmd.argv if a.startswith("--env="))
    ro = envs.get("PRESSURE_VESSEL_FILESYSTEMS_RO", "").split(":")
    rw = envs["PRESSURE_VESSEL_FILESYSTEMS_RW"].split(":")
    if writable:
        assert f"--filesystem={root}:rw" in cmd.argv
        assert str(root) in rw and str(root) not in ro
    else:
        assert f"--filesystem={root}:ro" in cmd.argv
        assert str(root) in ro and str(root) not in rw


# ---- GD-03: newer VC++ HRESULT ---------------------------------------------------------------


@pytest.mark.parametrize(
    "code,log_code,kind",
    [
        (102, 0x80070666, "newer"),
        (102, 0x80070666 - 2**32, "newer"),  # signed int32 form of 0x80070666
        (102, None, "newer"),  # truncated exit status, no log
        (1638, None, "newer"),
        (194, 0x80070BC2, "installed"),  # 3010 reboot required, HRESULT form
        (102, 0x80040666, "failed"),  # different facility: not ERROR_PRODUCT_VERSION
        (102, 0x10000666, "failed"),  # unrelated high bits
        (103, 0x80070667, "failed"),
        (5, 0x80070005, "failed"),
    ],
)
def test_gd03_classify_hresult_forms(code, log_code, kind):
    assert runner.classify_redist_exit(code, log_code) == kind


def test_gd03_log_parser_keeps_full_hresult(tmp_path):
    log = tmp_path / "i.log"
    log.write_text("[0150:0154]i007: Exit code: 0x80070666, restarting: No\n")
    assert runner.installer_exit_code(log) == 0x80070666


@pytest.mark.parametrize(
    "line,exit_code,status",
    [
        ("[0150:0154]i007: Exit code: 0x80070666, restarting: No", 102, "prepared"),
        ("[0150:0154]i007: Exit code: 0x80070005, restarting: No", 5, "failed"),
    ],
)
def test_gd03_service_preparation_with_installer_hresult_log(env, line, exit_code, status):
    svc = GameService(env["tmp"] / "data")
    game = windows_game(svc, env)
    (env["fake"] / "redist_log").write_text(line + "\n")
    (env["fake"] / "redist_exit").write_text(str(exit_code))
    res = svc.prepare_game(game["id"])
    vc = next(c for c in res["checks"] if c["name"] == "vc_redist")
    assert res["status"] == status, res
    assert vc["passed"] is (status == "prepared")
    if status == "prepared":
        assert "más reciente" in vc["detail"]
    assert svc.get_game(game["id"])["status"] == status


# ---- GD-04: desktop temporary path ----------------------------------------------------------

CONTENT = "[Desktop Entry]\nX-GameDock-Id=abc-123\n"


def test_gd04_tmp_symlink_never_clobbers_unrelated_target(tmp_path):
    apps = tmp_path / "applications"
    apps.mkdir()
    victim = tmp_path / "unrelated.txt"
    victim.write_text("do not overwrite")
    victim.chmod(0o600)
    legacy_tmp = apps / "gamedock-abc-123.desktop.tmp"
    legacy_tmp.symlink_to(victim)
    desktop.write_entries("abc-123", CONTENT, apps, None, trust=False, desktop_requested=False)
    assert victim.read_text() == "do not overwrite"
    assert stat.S_IMODE(victim.stat().st_mode) == 0o600
    final = apps / "gamedock-abc-123.desktop"
    assert not final.is_symlink() and final.read_text() == CONTENT
    assert stat.S_IMODE(final.stat().st_mode) == 0o755
    assert legacy_tmp.is_symlink() and os.readlink(legacy_tmp) == str(victim)
    assert sorted(p.name for p in apps.iterdir()) == [final.name, legacy_tmp.name]


def test_gd04_final_symlink_is_rejected_even_with_marker(tmp_path):
    apps = tmp_path / "applications"
    apps.mkdir()
    victim = tmp_path / "elsewhere.desktop"
    victim.write_text(CONTENT)
    victim.chmod(0o600)
    (apps / "gamedock-abc-123.desktop").symlink_to(victim)
    with pytest.raises(GameDockError, match="enlace"):
        desktop.write_entries("abc-123", CONTENT + "Name=x\n", apps, None, trust=False)
    assert victim.read_text() == CONTENT and stat.S_IMODE(victim.stat().st_mode) == 0o600
    assert [p.name for p in apps.iterdir()] == ["gamedock-abc-123.desktop"]


def test_gd04_failed_publication_cleans_its_temporary_file(tmp_path, monkeypatch):
    apps = tmp_path / "applications"
    apps.mkdir()
    existing = apps / "gamedock-abc-123.desktop"
    existing.write_text(CONTENT + "Name=old\n")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(desktop.os, "replace", boom)
    with pytest.raises(GameDockError):
        desktop.write_entries("abc-123", CONTENT, apps, None, trust=False)
    assert [p.name for p in apps.iterdir()] == [existing.name]
    assert existing.read_text() == CONTENT + "Name=old\n"


def test_gd04_existing_owned_regular_entry_is_updated(tmp_path):
    apps = tmp_path / "applications"
    apps.mkdir()
    existing = apps / "gamedock-abc-123.desktop"
    existing.write_text(CONTENT)
    desktop.write_entries("abc-123", CONTENT + "Name=new\n", apps, None, trust=False)
    assert existing.read_text() == CONTENT + "Name=new\n"
    assert [p.name for p in apps.iterdir()] == [existing.name]


# ---- GD-05: bounded setup timeout -----------------------------------------------------------

SPAWNER = (
    "import subprocess, sys, time\n"
    "p = subprocess.Popen(['/bin/sleep', sys.argv[1]], start_new_session=sys.argv[2] == '1')\n"
    "print(p.pid, flush=True)\n"
    "time.sleep(30)\n"
)


def _logged_pid(log: Path) -> int:
    return int(wait_for(lambda: log.exists() and log.read_text().split()[0:1] or None)[0])


def test_gd05_timeout_kills_owned_tree_and_returns_promptly(tmp_path):
    log = tmp_path / "setup.log"
    unrelated = subprocess.Popen(["/bin/sleep", "20"])
    try:
        t0 = time.monotonic()
        code = runner.run_captured(
            [sys.executable, "-c", SPAWNER, "8", "0"], env=dict(os.environ), cwd=str(tmp_path),
            log_path=log, timeout=0.5,
        )
        elapsed = time.monotonic() - t0
        assert code != 0
        assert elapsed < 3.0, elapsed
        child = _logged_pid(log)
        wait_for(lambda: not pid_alive(child), timeout=3)
        assert unrelated.poll() is None, "an unrelated process was killed"
    finally:
        unrelated.kill()
        unrelated.wait()


def test_gd05_escaped_descendant_holding_stdout_cannot_block_past_bound(tmp_path):
    log = tmp_path / "setup.log"
    t0 = time.monotonic()
    code = runner.run_captured(
        [sys.executable, "-c", SPAWNER, "6", "1"], env=dict(os.environ), cwd=str(tmp_path),
        log_path=log, timeout=0.5,
    )
    elapsed = time.monotonic() - t0
    escaped = _logged_pid(log)
    try:
        assert code != 0
        assert elapsed < 0.5 + runner.DRAIN_GRACE + 1.5, elapsed
        # Not part of the owned group: never broad-killed by GameDock.
        assert pid_alive(escaped)
    finally:
        if pid_alive(escaped):
            os.kill(escaped, signal.SIGKILL)


def test_gd05_run_without_timeout_keeps_session_and_waits(tmp_path):
    log = tmp_path / "game.log"
    code = runner.run_captured(
        [sys.executable, "-c", "import os,time; time.sleep(0.3); print(os.getsid(0))"],
        env=dict(os.environ), cwd=str(tmp_path), log_path=log,
    )
    assert code == 0
    assert int(log.read_text().split()[0]) == os.getsid(0)


# ---- Follow-up: variants reproduced by the parent after ce7ee60 -----------------------------


def test_gd05_silent_leader_closing_stdout_is_bounded_and_owned_group_killed(tmp_path):
    """EOF before the leader exits must not turn the timeout into an unbounded wait."""
    log = tmp_path / "setup.log"
    unrelated = subprocess.Popen(["/bin/sleep", "20"])
    try:
        t0 = time.monotonic()
        code = runner.run_captured(
            [sys.executable, "-c", "import os,time; os.close(1); os.close(2); time.sleep(3)"],
            env=dict(os.environ), cwd=str(tmp_path), log_path=log, timeout=0.2,
        )
        elapsed = time.monotonic() - t0
        assert code == -signal.SIGKILL, code
        assert elapsed < 0.2 + runner.DRAIN_GRACE, elapsed
        assert unrelated.poll() is None, "an unrelated process was killed"
    finally:
        unrelated.kill()
        unrelated.wait()


def test_gd05_silent_leader_finishing_in_time_keeps_its_exit_code(tmp_path):
    code = runner.run_captured(
        [sys.executable, "-c", "import os,sys,time; os.close(1); os.close(2); time.sleep(0.2); "
         "sys.exit(7)"],
        env=dict(os.environ), cwd=str(tmp_path), log_path=tmp_path / "s.log", timeout=5,
    )
    assert code == 7


def test_gd02_native_userdata_equal_to_install_root_is_rejected_before_launch(env):
    svc = GameService(env["tmp"] / "data")
    install = env["tmp"] / "install" / "owned ro"
    exe = script(install / "game.sh", "#!/bin/sh\nprintf changed > original-marker\n")
    game = svc.add_game({
        "name": "Owned RO fixture", "exe": str(exe), "userdata_path": str(install),
        "writable_game_dir": False,
    })
    with pytest.raises(GameDockError, match="solo lectura"):
        svc.run_game(game["id"])
    res = svc.launch_game(game["id"])
    assert res["status"] == "failed" and "solo lectura" in res["message"]
    assert not (install / "original-marker").exists()


def test_gd02_native_writable_subdirectory_inside_root_still_works(env):
    svc = GameService(env["tmp"] / "data")
    install = env["tmp"] / "install" / "sub ok"
    exe = script(
        install / "game.sh",
        '#!/bin/sh\nprintf changed > "$(dirname "$0")/original-marker"\n'
        'printf ok > "$(dirname "$0")/saves/inside"\n',
    )
    game = svc.add_game({
        "name": "Sub", "exe": str(exe), "userdata_path": str(install / "saves"),
    })
    assert svc.run_game(game["id"]) == 0
    assert not (install / "original-marker").exists()
    assert (install / "saves" / "inside").read_text() == "ok"


def _windows_game(tmp_path: Path, writable: bool, **paths) -> tuple[dict, Path]:
    root = tmp_path / "Win Game"
    game = {
        "id": "g", "name": "W", "exe": str(root / "Game.exe"), "platform": "windows",
        "working_dir": str(root), "args": [], "engine": "generic", "fullscreen": False,
        "renderer": "auto", "runtime_id": "auto", "app_id": "", "writable_game_dir": writable,
        "prefix_path": str(tmp_path / "prefix"), "userdata_path": str(tmp_path / "userdata"),
    }
    game.update({k: str(v) for k, v in paths.items()})
    return game, root


@pytest.mark.parametrize("field", ["prefix_path", "userdata_path", "state_dir", "ancestor"])
def test_gd02_windows_readonly_root_cannot_be_overridden_by_mutable_paths(tmp_path, field):
    root = tmp_path / "Win Game"
    state = tmp_path / "state"
    if field == "state_dir":
        game, root = _windows_game(tmp_path, False)
        state = root
    elif field == "ancestor":
        game, root = _windows_game(tmp_path, False, userdata_path=tmp_path)
    else:
        game, root = _windows_game(tmp_path, False, **{field: root})
    with pytest.raises(GameDockError, match="solo lectura"):
        runner.build_command(
            game, _runtime(tmp_path), state, home=tmp_path, base_env={}, nvidia=False,
            flatpak_bin="/usr/bin/flatpak",
        )


def test_gd02_windows_writable_subdirectory_and_opt_in_keep_existing_behavior(tmp_path):
    root = tmp_path / "Win Game"
    game, _ = _windows_game(tmp_path, False, prefix_path=root / "pfx")
    cmd = runner.build_command(
        game, _runtime(tmp_path), tmp_path / "state", home=tmp_path, base_env={}, nvidia=False,
        flatpak_bin="/usr/bin/flatpak",
    )
    assert f"--filesystem={root}:ro" in cmd.argv
    assert f"--filesystem={root / 'pfx'}:rw" in cmd.argv
    game, _ = _windows_game(tmp_path, True, userdata_path=root)
    cmd = runner.build_command(
        game, _runtime(tmp_path), tmp_path / "state", home=tmp_path, base_env={}, nvidia=False,
        flatpak_bin="/usr/bin/flatpak",
    )
    assert f"--filesystem={root}:rw" in cmd.argv
