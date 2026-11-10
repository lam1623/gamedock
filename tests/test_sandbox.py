"""Issue #7: a dead Flatpak document portal is detected, repaired and reported as a sandbox failure.

Every stat and command goes through the seams of ``gamedock.sandbox``: no test unmounts anything,
restarts a service or starts flatpak. The measured failure line is replayed verbatim.
"""
from __future__ import annotations

import errno
import os

import pytest

from gamedock import sandbox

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
