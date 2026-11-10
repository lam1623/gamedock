"""Issue #7: a dead Flatpak document portal is detected, repaired and reported as a sandbox failure.

Every stat and command goes through the seams of ``gamedock.sandbox``: no test unmounts anything,
restarts a service or starts flatpak. The measured failure line is replayed verbatim.
"""
from __future__ import annotations

import errno
import json
import os
import sys
import time
from pathlib import Path

import pytest

from gamedock import runner, sandbox
from gamedock.errors import GameDockError
from gamedock.service import GameService

MEASURED = (
    "bwrap: Can't find source path /run/user/1000/doc/by-app/com.valvesoftware.Steam: "
    "Transport endpoint is not connected"
)


def _raise(code: int):
    def stat(path):
        raise OSError(code, os.strerror(code), str(path))
    return stat


def _ok(path):
    return os.stat_result((0o40700, 1, 1, 2, 1000, 1000, 0, 0, 0, 0))


# ---- M1: portal_health ------------------------------------------------------------------

def test_portal_path_follows_xdg_runtime_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    assert sandbox.portal_path() == str(tmp_path / "run" / "doc")
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert sandbox.portal_path() == f"/run/user/{os.getuid()}/doc"


@pytest.mark.parametrize("code", [errno.ENOTCONN, errno.ECONNABORTED, errno.EIO])
def test_dead_portal_mount_is_not_ok(code):
    health = sandbox.portal_health(path="/run/user/1000/doc", stat=_raise(code))
    assert health["ok"] is False and health["portal_path"] == "/run/user/1000/doc"
    assert os.strerror(code) in health["error"] and f"errno {code}" in health["error"]
    assert "portal" in health["message"].lower() and "Flatpak" in health["message"]


def test_healthy_portal_is_ok():
    health = sandbox.portal_health(path="/run/user/1000/doc", stat=_ok)
    assert health == {"ok": True, "portal_path": "/run/user/1000/doc", "error": "", "message": ""}


def test_missing_portal_directory_is_ok_with_a_note(tmp_path):
    health = sandbox.portal_health(path=str(tmp_path / "doc"))
    assert health["ok"] is True and health["error"] == ""
    assert "sin el portal" in health["message"]


def test_other_stat_errors_do_not_claim_a_dead_portal():
    health = sandbox.portal_health(path="/run/user/1000/doc", stat=_raise(errno.EACCES))
    assert health["ok"] is True and health["error"] == ""
    assert "no se pudo comprobar" in health["message"].lower()


def test_default_health_uses_the_module_seam(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    health = sandbox.portal_health()
    assert health["ok"] is False and health["portal_path"] == str(tmp_path / "doc")


# ---- M1: repair_portal ------------------------------------------------------------------

class FakeHost:
    """Plays the user session: a dead mount that a lazy unmount plus a portal restart revive."""

    def __init__(self, *, fusermount3=True, fusermount=True, unmount_ok=True, restart_ok=True,
                 revives=True, revive_after=0):
        self.calls: list[list[str]] = []
        self.dead = True
        self.unmounted = False
        self.restarted = False
        self.found = {"fusermount3": fusermount3, "fusermount": fusermount, "systemctl": True}
        self.unmount_ok, self.restart_ok, self.revives = unmount_ok, restart_ok, revives
        self.revive_after = revive_after
        self.now = 0.0
        self.sleeps = 0

    def which(self, name):
        return f"/usr/bin/{name}" if self.found.get(name) else None

    def run(self, argv, timeout):
        self.calls.append(list(argv))
        assert "sudo" not in argv and timeout <= 30
        name = os.path.basename(argv[0])
        if name in ("fusermount3", "fusermount"):
            if self.unmount_ok:
                self.unmounted = True
                return 0, ""
            return 1, f"{name}: failed to unmount /run/user/1000/doc: Operation not permitted"
        if name == "systemctl":
            if self.restart_ok:
                self.restarted = True
                return 0, ""
            return 5, "Failed to restart xdg-document-portal.service: Unit not found."
        raise AssertionError(f"unexpected command {argv}")

    def stat(self, path):
        alive = self.unmounted and self.restarted and self.revives and self.sleeps >= self.revive_after
        if self.dead and not alive:
            raise OSError(errno.ENOTCONN, os.strerror(errno.ENOTCONN), path)
        self.dead = False
        return _ok(path)

    def sleep(self, seconds):
        self.sleeps += 1
        self.now += seconds

    def clock(self):
        return self.now

    def seams(self):
        return {"path": "/run/user/1000/doc", "stat": self.stat, "run": self.run, "which": self.which,
                "sleep": self.sleep, "clock": self.clock}


def test_repair_unmounts_lazily_restarts_the_portal_and_rechecks():
    host = FakeHost(revive_after=2)
    result = sandbox.repair_portal(**host.seams())
    assert result["ok"] is True, result
    assert host.calls == [
        ["/usr/bin/fusermount3", "-u", "-z", "/run/user/1000/doc"],
        ["/usr/bin/systemctl", "--user", "restart", "xdg-document-portal.service"],
    ]
    assert [s["name"] for s in result["steps"]] == ["unmount", "restart", "recheck"]
    assert all(s["ok"] for s in result["steps"])
    assert host.sleeps >= 2 and "funciona" in result["message"]


def test_repair_never_touches_a_healthy_mount():
    calls = []
    result = sandbox.repair_portal(
        path="/run/user/1000/doc", stat=_ok, run=lambda argv, timeout: calls.append(argv) or (0, ""),
        which=lambda name: f"/usr/bin/{name}",
    )
    assert result["ok"] is True and result["steps"] == [] and calls == []
    assert "no se ha tocado nada" in result["message"]


def test_repair_leaves_a_missing_portal_alone(tmp_path):
    calls = []
    result = sandbox.repair_portal(
        path=str(tmp_path / "doc"), run=lambda argv, timeout: calls.append(argv) or (0, ""),
        which=lambda name: f"/usr/bin/{name}",
    )
    assert result["ok"] is True and calls == []


def test_repair_falls_back_to_fusermount_when_fusermount3_fails():
    host = FakeHost()
    host_unmount = host.run

    def run(argv, timeout):
        if argv[0].endswith("fusermount3"):
            host.calls.append(list(argv))
            return 1, "fusermount3: failed to unmount"
        return host_unmount(argv, timeout)

    result = sandbox.repair_portal(**{**host.seams(), "run": run})
    assert result["ok"] is True
    assert [c[0] for c in host.calls] == [
        "/usr/bin/fusermount3", "/usr/bin/fusermount", "/usr/bin/systemctl",
    ]
    assert host.calls[1] == ["/usr/bin/fusermount", "-u", "-z", "/run/user/1000/doc"]
    assert result["steps"][0]["ok"] is True and "fusermount" in result["steps"][0]["detail"]


def test_repair_uses_fusermount_when_fusermount3_is_missing():
    host = FakeHost(fusermount3=False)
    result = sandbox.repair_portal(**host.seams())
    assert result["ok"] is True and host.calls[0][0] == "/usr/bin/fusermount"


def test_repair_reports_every_failed_step_and_the_final_state():
    host = FakeHost(unmount_ok=False, restart_ok=False)
    result = sandbox.repair_portal(**host.seams())
    assert result["ok"] is False
    steps = {s["name"]: s for s in result["steps"]}
    assert steps["unmount"]["ok"] is False and "Operation not permitted" in steps["unmount"]["detail"]
    assert steps["restart"]["ok"] is False and "Unit not found" in steps["restart"]["detail"]
    assert steps["recheck"]["ok"] is False
    assert host.now <= sandbox.RECHECK_SECONDS + 1
    assert "fusermount3 -u -z" in result["message"]  # the manual fix, in one line


def test_repair_gives_up_after_the_recheck_window():
    host = FakeHost(revives=False)
    result = sandbox.repair_portal(**host.seams())
    assert result["ok"] is False and result["steps"][-1]["name"] == "recheck"
    assert sandbox.RECHECK_SECONDS <= host.now <= sandbox.RECHECK_SECONDS + 1


def test_repair_without_unmount_tools_still_restarts_and_says_so():
    host = FakeHost(fusermount3=False, fusermount=False)
    result = sandbox.repair_portal(**host.seams())
    assert result["ok"] is False
    assert result["steps"][0]["ok"] is False and "fusermount" in result["steps"][0]["detail"]
    assert any(c[0].endswith("systemctl") for c in host.calls)


def test_default_command_seam_never_raises(monkeypatch):
    rc, out = sandbox._run(["/nonexistent/fusermount3", "-u", "-z", "/nowhere"], 5)
    assert rc != 0 and out


# ---- shared service fixture: isolated HOME, fake flatpak on an isolated PATH -------------

SRC = Path(__file__).resolve().parents[1] / "src"
STUB = ("import sys; from gamedock.service import GameService; "
        "sys.exit(GameService(sys.argv[2]).run_game(sys.argv[4]))")
# Records its arguments, prints $FAKE_DIR/<kind>_out (the replayed failure) and exits with
# $FAKE_DIR/<kind>_exit, where <kind> is redist or game. Never starts anything.
FAKE_FLATPAK = """#!/bin/sh
d="$FAKE_DIR"
printf '%s\\n' "---" "$@" >> "$d/calls.log"
case "$*" in
  *vc_redist*) k=redist ;;
  *) k=game ;;
esac
[ -f "$d/${k}_out" ] && while IFS= read -r l; do printf '%s\\n' "$l"; done < "$d/${k}_out"
c=0
[ -f "$d/${k}_exit" ] && read -r c < "$d/${k}_exit"
exit "$c"
"""


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


def _flatpak_steam(home: Path) -> None:
    root = home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    common = root / "steamapps/common"
    _script(common / "Proton - Experimental/proton", "#!/bin/sh\n")
    (common / "Proton - Experimental/toolmanifest.vdf").write_text(
        '"manifest"\n{\n "require_tool_appid" "4183110"\n}\n'
    )
    _script(common / "SteamLinuxRuntime_4/_v2-entry-point", "#!/bin/sh\n")
    (root / "steamapps/appmanifest_4183110.acf").write_text(
        '"AppState"\n{\n "appid" "4183110"\n "installdir" "SteamLinuxRuntime_4"\n}\n'
    )


def _native_steam(home: Path) -> None:
    # Native Proton without a required runtime: GameDock calls the proton script directly.
    proton = home / ".local/share/Steam/steamapps/common/Proton 9.0/proton"
    _script(proton, FAKE_FLATPAK)


def _windows_game(tmp_path: Path, redist: bool = True) -> Path:
    root = tmp_path / "games" / "Win Game"
    (root / "Engine").mkdir(parents=True)
    exe = root / "Game.exe"
    exe.write_text("MZ")
    if redist:
        r = root / "Engine/Extras/Redist/en-us/vc_redist.x64.exe"
        r.parent.mkdir(parents=True)
        r.write_text("MZ")
    return exe


def _wait_for(fn, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timeout")


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    bindir = tmp_path / "bin"
    fake = tmp_path / "fake"
    fake.mkdir()
    _script(bindir / "flatpak", FAKE_FLATPAK)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setenv("FAKE_DIR", str(fake))
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))  # no portal: ok
    return {"home": home, "fake": fake, "tmp": tmp_path}


@pytest.fixture
def svc(env):
    return GameService(env["tmp"] / "data", worker_argv=[sys.executable, "-c", STUB])


def _flatpak_game(svc, env, redist=True):
    _flatpak_steam(env["home"])
    return svc.add_game({"name": "W", "exe": str(_windows_game(env["tmp"], redist)), "app_id": "526870"})


def _flatpak_calls(env) -> str:
    log = env["fake"] / "calls.log"
    return log.read_text() if log.exists() else ""


# ---- M2: the portal check in preparation ------------------------------------------------

def test_dead_portal_fails_preparation_before_any_sandboxed_step(svc, env, monkeypatch):
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    game = _flatpak_game(svc, env)
    res = svc.prepare_game(game["id"])
    assert res["status"] == "failed"
    names = [c["name"] for c in res["checks"]]
    assert names == ["exe", "userdata", "runtime", "portal", "prefix"]  # no vc_redist step
    portal = res["checks"][3]
    assert portal["passed"] is False and portal["action"] == "repair_sandbox"
    assert "portal de documentos" in portal["detail"] and "errno 107" in portal["detail"]
    assert _flatpak_calls(env) == ""  # flatpak never ran
    assert "VC++" not in res["message"] and res["message"].startswith("Preparación fallida: El portal")
    assert svc.get_game(game["id"])["last_error"] == res["message"]
    assert "FALLO portal" in Path(res["log_path"]).read_text()


def test_healthy_portal_passes_and_preparation_continues(svc, env, monkeypatch):
    monkeypatch.setattr(sandbox, "_stat", _ok)
    game = _flatpak_game(svc, env)
    res = svc.prepare_game(game["id"])
    assert res["status"] == "prepared"
    portal = next(c for c in res["checks"] if c["name"] == "portal")
    assert portal["passed"] is True and "action" not in portal
    assert [c["name"] for c in res["checks"]][-1] == "vc_redist" and "vc_redist" in _flatpak_calls(env)


def test_missing_portal_does_not_block_preparation(svc, env):
    res = svc.prepare_game(_flatpak_game(svc, env, redist=False)["id"])
    portal = next(c for c in res["checks"] if c["name"] == "portal")
    assert res["status"] == "prepared" and portal["passed"] is True


def test_native_runtime_and_linux_games_have_no_portal_check(svc, env, monkeypatch):
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    _native_steam(env["home"])
    win = svc.add_game({"name": "N", "exe": str(_windows_game(env["tmp"], redist=False))})
    res = svc.prepare_game(win["id"])
    assert res["status"] == "prepared" and "portal" not in [c["name"] for c in res["checks"]]
    exe = _script(env["tmp"] / "linux" / "game", "#!/bin/sh\nexit 0\n")
    res = svc.prepare_game(svc.add_game({"name": "L", "exe": str(exe)})["id"])
    assert res["status"] == "prepared" and "portal" not in [c["name"] for c in res["checks"]]


# ---- M3: classification of sandbox failures ---------------------------------------------

@pytest.mark.parametrize("text", [
    MEASURED,
    f"\x1b[1;31m{MEASURED}\x1b[0m",
    "error: app/com.valvesoftware.Steam/x86_64/stable not installed",
    "error: Failed to execute child process \u201cbwrap\u201d (No such file or directory)",
    "error: ldconfig failed, exit status 256",
    "error: Unable to allocate instance id",
    "ls: cannot access '/run/user/1000/doc': Transport endpoint is not connected",
])
def test_sandbox_failure_lines_are_found(text):
    out = f"some setup noise\n{text}\nmore noise\n"
    assert runner.sandbox_failure(out) == runner._ANSI_RE.sub("", text).strip()


@pytest.mark.parametrize("text", [
    "", "error: shader compilation failed", "0024:err:module:import_dll Library X not found",
    "LowLevelFatalError [File:Unknown] [Line: 0]", "wine: Unhandled page fault",
])
def test_game_and_wine_errors_are_not_sandbox_failures(text):
    assert runner.sandbox_failure(f"{text}\n") is None


def test_sandbox_failure_reads_only_the_head_of_a_log(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(f"{MEASURED}\n")
    assert runner.sandbox_failure(log) == MEASURED
    log.write_text("x" * 100 + f"\n{MEASURED}\n")
    assert runner.sandbox_failure(log, max_bytes=50) is None
    assert runner.sandbox_failure(tmp_path / "missing.log") is None
    long = "bwrap: " + "y" * 1000
    assert len(runner.sandbox_failure(long)) == 300


def test_vc_redist_step_failing_in_the_sandbox_is_not_blamed_on_vc(svc, env):
    (env["fake"] / "redist_out").write_text(MEASURED + "\n")
    (env["fake"] / "redist_exit").write_text("1")
    game = _flatpak_game(svc, env)
    res = svc.prepare_game(game["id"])
    assert res["status"] == "failed"
    failed = [c for c in res["checks"] if not c["passed"]]
    assert failed == [{"name": "sandbox", "passed": False, "action": "repair_sandbox",
                       "detail": f"El sandbox de Flatpak no pudo iniciar: {MEASURED}"}]
    assert res["message"] == f"Preparación fallida: El sandbox de Flatpak no pudo iniciar: {MEASURED}"
    last_error = svc.get_game(game["id"])["last_error"]
    assert "VC++" not in last_error and "El instalador de VC++ falló" not in str(res)
    assert Path(res["log_path"]).read_text().startswith(MEASURED)  # first line, as measured


def test_only_the_current_run_output_is_classified(svc, env):
    game = _flatpak_game(svc, env)
    (env["fake"] / "redist_out").write_text(MEASURED + "\n")
    (env["fake"] / "redist_exit").write_text("1")
    assert svc.prepare_game(game["id"])["checks"][-1]["name"] == "sandbox"
    (env["fake"] / "redist_out").unlink()
    (env["fake"] / "redist_exit").write_text("5")
    res = svc.prepare_game(game["id"])
    vc = res["checks"][-1]
    assert vc["name"] == "vc_redist" and "El instalador de VC++ falló con código 5" in vc["detail"]


def test_run_game_reports_the_sandbox_line(svc, env):
    (env["fake"] / "game_out").write_text(MEASURED + "\n")
    (env["fake"] / "game_exit").write_text("1")
    game = _flatpak_game(svc, env, redist=False)
    assert svc.run_game(game["id"]) == 1
    expected = f"El sandbox de Flatpak no pudo iniciar: {MEASURED}"
    assert svc.get_game(game["id"])["last_error"] == expected
    status = svc.game_status(game["id"])
    assert status["status"] == "failed" and status["message"] == expected and status["exit_code"] == 1


def test_run_game_without_a_sandbox_line_keeps_the_exit_code_message(svc, env):
    (env["fake"] / "game_out").write_text("error: shader compilation failed\n")
    (env["fake"] / "game_exit").write_text("3")
    game = _flatpak_game(svc, env, redist=False)
    assert svc.run_game(game["id"]) == 3
    assert svc.get_game(game["id"])["last_error"] == "El proceso terminó con código 3"


def test_native_runtime_sandbox_failure_names_the_steam_runtime(svc, env):
    _native_steam(env["home"])
    (env["fake"] / "game_out").write_text("bwrap: execvp: No such file or directory\n")
    (env["fake"] / "game_exit").write_text("1")
    game = svc.add_game({"name": "N", "exe": str(_windows_game(env["tmp"], redist=False))})
    assert svc.run_game(game["id"]) == 1
    assert svc.get_game(game["id"])["last_error"] == (
        "El sandbox del runtime de Steam no pudo iniciar: bwrap: execvp: No such file or directory"
    )


def test_launch_reports_the_sandbox_failure(svc, env):
    (env["fake"] / "game_out").write_text(MEASURED + "\n")
    (env["fake"] / "game_exit").write_text("1")
    game = _flatpak_game(svc, env, redist=False)
    res = svc.launch_game(game["id"])
    expected = f"El sandbox de Flatpak no pudo iniciar: {MEASURED}"
    final = _wait_for(lambda: (s := svc.game_status(game["id"]))["status"] == "failed" and s)
    assert final["message"] == expected and final["exit_code"] == 1
    assert res["status"] == "running" or res["message"] == expected


# ---- the repair action travels with the failure (UI: Reparar after a failed Jugar) -------

def test_a_sandbox_failure_of_a_run_offers_the_repair_action(svc, env):
    (env["fake"] / "game_out").write_text(MEASURED + "\n")
    (env["fake"] / "game_exit").write_text("1")
    game = _flatpak_game(svc, env, redist=False)
    assert svc.run_game(game["id"]) == 1
    assert svc.game_status(game["id"])["action"] == "repair_sandbox"
    assert svc.get_game(game["id"])["last_action"] == "repair_sandbox"
    (env["fake"] / "game_out").write_text("")  # the portal works again: a clean run clears it
    (env["fake"] / "game_exit").write_text("0")
    assert svc.run_game(game["id"]) == 0
    status = svc.game_status(game["id"])
    assert status["status"] == "exited" and status["action"] == ""
    assert svc.get_game(game["id"])["last_action"] == ""


def test_other_run_failures_offer_no_action(svc, env):
    (env["fake"] / "game_out").write_text("error: shader compilation failed\n")
    (env["fake"] / "game_exit").write_text("3")
    game = _flatpak_game(svc, env, redist=False)
    assert svc.run_game(game["id"]) == 3
    assert svc.game_status(game["id"])["action"] == ""


def test_a_dead_portal_at_preparation_offers_the_repair_action_until_prepared(svc, env, monkeypatch):
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    game = _flatpak_game(svc, env, redist=False)
    assert svc.prepare_game(game["id"])["status"] == "failed"
    assert svc.game_status(game["id"])["action"] == "repair_sandbox"
    monkeypatch.setattr(sandbox, "_stat", _ok)
    assert svc.prepare_game(game["id"])["status"] == "prepared"
    assert svc.game_status(game["id"])["action"] == ""


def test_last_action_cannot_be_written_from_outside(svc, env):
    game = _flatpak_game(svc, env, redist=False)
    with pytest.raises(GameDockError):
        svc.update_game(game["id"], {"last_action": "repair_sandbox"})


# ---- M4: diagnose and CLI ---------------------------------------------------------------

def test_diagnose_includes_sandbox_health_and_the_portal_check(svc, env, monkeypatch):
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    game = _flatpak_game(svc, env, redist=False)
    diag = svc.diagnose_game(game["id"])
    assert diag["sandbox"]["ok"] is False and diag["sandbox"]["portal_path"].endswith("/doc")
    portal = next(c for c in diag["checks"] if c["name"] == "portal")
    assert portal["passed"] is False and portal["action"] == "repair_sandbox"
    monkeypatch.setattr(sandbox, "_stat", _ok)
    healthy = svc.diagnose_game(game["id"])
    assert healthy["sandbox"]["ok"] is True
    assert "action" not in next(c for c in healthy["checks"] if c["name"] == "portal")


def test_diagnose_of_a_linux_game_reports_sandbox_without_a_portal_check(svc, env):
    exe = _script(env["tmp"] / "linux" / "game", "#!/bin/sh\nexit 0\n")
    diag = svc.diagnose_game(svc.add_game({"name": "L", "exe": str(exe)})["id"])
    assert diag["sandbox"]["ok"] is True and "portal" not in [c["name"] for c in diag["checks"]]


def _cli(argv, capsys):
    from gamedock import cli

    code = cli.main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_cli_check_sandbox_prints_json_and_fails_on_a_dead_portal(env, monkeypatch, capsys):
    data = str(env["tmp"] / "data")
    monkeypatch.setattr(sandbox, "_stat", _raise(errno.ENOTCONN))
    code, out = _cli(["--data-dir", data, "check-sandbox"], capsys)
    assert code == 1 and out["ok"] is False and "errno 107" in out["error"]
    monkeypatch.setattr(sandbox, "_stat", _ok)
    code, out = _cli(["--data-dir", data, "check-sandbox"], capsys)
    assert code == 0 and out == {"ok": True, "portal_path": str(env["tmp"] / "run" / "doc"),
                                 "error": "", "message": ""}


def test_cli_repair_sandbox_runs_the_repair_through_the_seams(env, monkeypatch, capsys):
    data = str(env["tmp"] / "data")
    revived = {"done": False}
    calls = []

    def stat(path):
        if not revived["done"]:
            raise OSError(errno.ENOTCONN, os.strerror(errno.ENOTCONN), path)
        return _ok(path)

    def run(argv, timeout):
        calls.append(argv)
        if argv[1:3] == ["--user", "restart"]:
            revived["done"] = True
        return 0, ""

    monkeypatch.setattr(sandbox, "_stat", stat)
    monkeypatch.setattr(sandbox, "_run", run)
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: f"/usr/bin/{name}")
    code, out = _cli(["--data-dir", data, "repair-sandbox"], capsys)
    assert code == 0 and out["ok"] is True
    assert [s["name"] for s in out["steps"]] == ["unmount", "restart", "recheck"]
    assert calls[0] == ["/usr/bin/fusermount3", "-u", "-z", str(env["tmp"] / "run" / "doc")]
    code, out = _cli(["--data-dir", data, "repair-sandbox"], capsys)  # now healthy: untouched
    assert code == 0 and out["steps"] == [] and len(calls) == 2


def test_cli_parser_lists_the_sandbox_commands():
    from gamedock import cli

    parser = cli.make_parser()
    assert parser.parse_args(["check-sandbox"]).command == "check-sandbox"
    assert parser.parse_args(["repair-sandbox"]).command == "repair-sandbox"
