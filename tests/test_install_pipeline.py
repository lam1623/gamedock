"""The one-click install pipeline against a real local HTTP server (127.0.0.1:18742) and fake runners.

No Wine, Proton, installer or game process runs: the runner seam is a fake that "installs" files,
and GameService.prepare_game / create_desktop are stubbed on a real GameService.
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gamedock import catalog_http, install_pipeline
from gamedock.catalog import CatalogService, _entry_id
from gamedock.errors import GameDockError
from gamedock.install_pipeline import InstallService
from gamedock.service import GameService
from gamedock.settings import Settings

PORT = 18742
EXE = b"MZ" + b"\x90" * 64
INNO = b"MZ" + b"\x90" * 1022 + b"\x00" * 256 + b"Inno Setup Setup Data (6.2.2)" + b"\x00" * 64
UNKNOWN_SETUP = b"MZ" + b"\x90" * 1022 + b"\x00" * 512
CONTRACT_KEYS = {
    "id", "key", "entry_id", "title", "label", "cover_path", "mode", "stage", "waiting_for", "next_stage",
    "progress", "bytes_done", "bytes_total", "speed", "eta_seconds", "message", "error", "action",
    "candidates", "game_id", "job_id", "created", "updated",
}


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buffer.getvalue()


PORTABLE = make_zip({
    "Cinder Valley/CinderValley.exe": EXE + b"v1",
    "Cinder Valley/_CommonRedist/DirectX/Jun2010/DXSETUP.exe": EXE,
    "Cinder Valley/Content/data.pak": os.urandom(4096),
})
PORTABLE_V2 = make_zip({"Cinder Valley/CinderValley.exe": EXE + b"v2", "Cinder Valley/Content/data.pak": b"2"})
REPACK = make_zip({"Repack/setup.exe": INNO, "Repack/setup-1.bin": os.urandom(2048)})
WINDOWED = make_zip({"W/setup.exe": UNKNOWN_SETUP, "W/data1.cab": b"cab"})
AMBIGUOUS = make_zip({"Alpha.exe": EXE, "Beta.exe": EXE, "readme.txt": b""})
BIG = make_zip({"Big Game/BigGame.exe": EXE, "Big Game/data.pak": os.urandom(64 * 1024 * 24)})


class Site:
    def __init__(self):
        self.routes: dict = {}
        self.hits: list[str] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                site.hits.append(self.path)
                route = site.routes.get(self.path.split("?")[0])
                if route is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if callable(route):
                    return route(self)
                body, ctype = route
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:  # the port is busy (another run): any free port keeps the test meaningful
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def count(self, path: str) -> int:
        return sum(1 for hit in self.hits if hit.split("?")[0] == path)


def slow(body: bytes, delay: float = 0.03):
    def route(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/zip")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        try:
            for start in range(0, len(body), 64 * 1024):
                handler.wfile.write(body[start:start + 64 * 1024])
                handler.wfile.flush()
                time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError):
            pass
    return route


class FakeRunner:
    """Runner seam: records calls and plays installers without running anything."""

    def __init__(self, *, codes: dict | None = None):
        self.calls: list[dict] = []
        self.codes = codes or {}

    def run_windows(self, game, exe, args, *, state_dir, log_path, cancel=None, timeout=None, on_start=None):
        self.calls.append({"game": dict(game), "exe": exe, "args": list(args), "state_dir": Path(state_dir),
                           "log": Path(log_path), "timeout": timeout})
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(log_path).write_text("fake run\n")
        name = Path(exe).name
        if name in self.codes:
            return self.codes[name]
        target = next((a.split("=", 1)[1] for a in args if a.startswith("/DIR=")), None)
        if target:  # a silent Inno run: the game lands in /DIR
            root = Path(target.removeprefix("Z:").replace("\\", "/")) / "Repacked Game"
            root.mkdir(parents=True, exist_ok=True)
            (root / "RepackedGame.exe").write_bytes(EXE)
            (root / "unins000.exe").write_bytes(EXE)
        elif name.casefold() == "setup.exe" and not args:  # a window: the user picks Program Files
            root = Path(game["prefix_path"]) / "pfx/drive_c/Program Files/Windowed Game"
            root.mkdir(parents=True, exist_ok=True)
            (root / "WindowedGame.exe").write_bytes(EXE)
        return 0


class Env:
    def __init__(self, tmp_path: Path, site: Site, monkeypatch):
        self.tmp = tmp_path
        self.site = site
        self.data = tmp_path / "data"
        self.catalog = CatalogService(self.data)
        self.catalog.allowed_hosts = {"127.0.0.1"}
        self.games = GameService(self.data)
        self.prepared: list[str] = []
        self.desktops: list[str] = []
        self.prepare_result = None
        monkeypatch.setattr(self.games, "prepare_game", self._prepare)
        monkeypatch.setattr(self.games, "create_desktop", lambda gid, desktop=True: self.desktops.append(gid) or {})
        self.runner = FakeRunner()
        self.service = InstallService(self.data, self.games, self.catalog, runner=self.runner)

    def _prepare(self, game_id):
        self.prepared.append(game_id)
        if self.prepare_result:
            return {"game_id": game_id, **self.prepare_result}
        return {"game_id": game_id, "status": "prepared", "message": "Preparado",
                "checks": [{"name": "exe", "passed": True, "detail": "ok"}], "log_path": ""}

    def page(self, slug: str, title: str, archive: str, body, *, links: str | None = None) -> str:
        """Publish a catalog page plus its archive; returns the entry id."""
        url = f"{self.site.base}/{slug}/"
        anchor = links if links is not None else f'<a class="gp-download-buttons" href="{self.site.base}/{archive}">Direct</a>'
        html = f"<html><body><h1>{title}</h1><article>{anchor}</article></body></html>".encode()
        self.site.routes[f"/{slug}/"] = (html, "text/html")
        if body is not None:
            self.site.routes[f"/{archive}"] = body if callable(body) else (body, "application/zip")
        self.catalog._save_batch([(url, "2026-11-01T00:00:00+00:00")])
        return _entry_id(url)

    def reopen(self) -> InstallService:
        """A new service on the same data: what the app sees after a restart."""
        return InstallService(self.data, self.games, self.catalog, runner=self.runner)


@pytest.fixture
def env(tmp_path, monkeypatch):
    real = catalog_http._is_public
    monkeypatch.setattr(catalog_http, "_is_public", lambda ip: ip == "127.0.0.1" or real(ip))
    site = Site()
    try:
        yield Env(tmp_path, site, monkeypatch)
    finally:
        site.close()


def stages(snapshots: list[dict]) -> list[str]:
    out: list[str] = []
    for snap in snapshots:
        if not out or out[-1] != snap["stage"]:
            out.append(snap["stage"])
    return out


# ---- auto mode --------------------------------------------------------------------------------


def test_auto_install_carries_a_catalog_game_to_ready(env):
    entry = env.page("cinder-valley-free-download", "Cinder Valley v1.3.2 Free Download", "cinder.zip", PORTABLE)
    snaps: list[dict] = []
    done = env.service.start("", entry, mode="auto", shortcut=True, progress=snaps.append)
    assert set(done) == CONTRACT_KEYS
    assert done["stage"] == "ready" and done["waiting_for"] == "" and done["error"] == ""
    assert done["title"] == "Cinder Valley" and done["label"] == "v1.3.2" and done["mode"] == "auto"
    assert stages(snaps) == ["resolving", "downloading", "extracting", "detecting", "registering",
                             "preparing", "shortcut", "ready"]
    assert all(set(s) == CONTRACT_KEYS for s in snaps)
    assert any(s["stage"] == "downloading" and s["bytes_total"] == len(PORTABLE) for s in snaps)
    game = env.games.get_game(done["game_id"])
    root = env.data / "installs" / done["id"]
    assert game["exe"].endswith("Cinder Valley/CinderValley.exe") and done["job_id"] in game["exe"]
    assert game["prefix_path"] == str(root / "prefix") and game["userdata_path"] == str(root / "userdata")
    assert game["writable_game_dir"] is True and game["installed_by"] == "gamedock"
    assert game["install_dir"] == str(Path(game["exe"]).parent)
    assert game["source_entry_id"] == entry and game["source_url"].endswith("/cinder-valley-free-download/")
    assert game["installed_label"] == "v1.3.2" and game["installed_at"] > 0 and game["name"] == "Cinder Valley"
    # the shipped DirectX ran in the record's prefix before GameService.prepare_game
    assert [(Path(c["exe"]).name, c["args"]) for c in env.runner.calls] == [("DXSETUP.exe", ["/silent"])]
    assert env.runner.calls[0]["game"]["prefix_path"] == game["prefix_path"]
    assert env.prepared == [game["id"]] and env.desktops == [game["id"]]
    # persisted: a new service (restart) reads the same record
    again = env.reopen()
    assert again.get(done["id"])["stage"] == "ready" and again.list()[0]["id"] == done["id"]


def test_shortcut_follows_the_setting_when_not_given(env):
    Settings(env.data).update({"create_shortcut": False})
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    done = env.service.start("", entry, mode="auto")
    assert done["stage"] == "ready" and env.desktops == []


def test_manual_only_page_fails_at_resolving(env):
    entry = env.page("m", "Manual Game Free Download", "x.zip", None,
                     links='<a class="gp-download-buttons" href="https://gofile.io/d/abc">Gofile</a>')
    done = env.service.start("", entry, mode="auto")
    assert done["stage"] == "failed" and done["next_stage"] == "resolving"
    assert "manual" in done["error"]


def test_start_refuses_bad_arguments_before_creating_a_record(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    with pytest.raises(GameDockError):
        env.service.start("", "missing-entry")
    with pytest.raises(GameDockError):
        env.service.start("", entry, mode="fast")
    with pytest.raises(GameDockError):
        env.service.start("", entry, update_game_id="00000000-0000-0000-0000-000000000000")
    assert env.service.list() == []


# ---- steps mode -------------------------------------------------------------------------------


def test_steps_mode_waits_before_every_stage(env):
    Settings(env.data).update({"auto_install": False})  # mode=None reads the setting
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    rec = env.service.start("", entry, shortcut=False)
    assert rec["mode"] == "steps"
    seen = [rec["next_stage"]]
    while rec["stage"] == "waiting":
        assert rec["waiting_for"] == "next_stage"
        if rec["next_stage"] == "extracting":  # a waiting record survives a restart untouched
            rec = env.reopen().get(rec["id"])
            assert rec["stage"] == "waiting"
        snaps: list[dict] = []
        rec = env.service.resume(rec["id"], progress=snaps.append)
        ran = [s for s in stages(snaps) if s not in ("waiting", "ready")]
        assert ran == [seen[-1]]  # exactly the announced stage ran
        seen.append(rec["next_stage"])
    assert rec["stage"] == "ready"
    assert seen[:-1] == ["downloading", "extracting", "detecting", "registering", "preparing"]
    assert env.site.count("/cinder.zip") == 1


# ---- choice -----------------------------------------------------------------------------------


def test_ambiguous_executable_waits_for_a_choice_in_auto_mode(env):
    entry = env.page("tw", "Twin Tools Free Download", "amb.zip", AMBIGUOUS)
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "waiting" and rec["waiting_for"] == "choice"
    paths = [c["path"] for c in rec["candidates"]]
    assert sorted(Path(p).name for p in paths) == ["Alpha.exe", "Beta.exe"]
    assert all(c["reason"] for c in rec["candidates"])
    with pytest.raises(GameDockError):
        env.service.resume(rec["id"])
    with pytest.raises(GameDockError):
        env.service.resume(rec["id"], choice=str(env.tmp / "elsewhere.exe"))
    beta = next(p for p in paths if p.endswith("Beta.exe"))
    done = env.service.resume(rec["id"], choice=beta)
    assert done["stage"] == "ready" and env.games.get_game(done["game_id"])["exe"] == beta


# ---- cancellation and interruption ------------------------------------------------------------


def test_cancel_mid_download_then_resume_downloads_again(env):
    entry = env.page("big", "Big Game Free Download", "big.zip", slow(BIG, 0.04))
    cancel = threading.Event()
    snaps: list[dict] = []

    def watch(snap):
        snaps.append(snap)
        if snap["stage"] == "downloading" and snap["bytes_done"] >= 10 * 64 * 1024:
            cancel.set()

    began = time.monotonic()
    rec = env.service.start("", entry, mode="auto", progress=watch, cancel=cancel)
    elapsed = time.monotonic() - began
    assert rec["stage"] == "cancelled" and rec["next_stage"] == "downloading" and rec["message"] == "Cancelado"
    transfers = [s for s in snaps if s["stage"] == "downloading" and s["bytes_done"]]
    assert transfers and len(transfers) <= elapsed / install_pipeline.EMIT_INTERVAL + 3  # throttled
    assert any(s["speed"] > 0 and s["eta_seconds"] is not None for s in transfers)
    done = env.service.resume(rec["id"])
    assert done["stage"] == "ready" and env.site.count("/big.zip") == 2


class Crash(BaseException):
    """Stands for the process dying: not an Exception, so nothing in the pipeline handles it."""


def test_restart_mid_stage_fails_as_interrupted_and_resumes_without_download(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)

    def die(snap):
        if snap["stage"] == "extracting":
            raise Crash

    with pytest.raises(Crash):
        env.service.start("", entry, mode="auto", progress=die)
    after = env.reopen()
    rec = after.list()[0]
    assert rec["stage"] == "failed" and rec["next_stage"] == "extracting"
    assert "interrumpido" in rec["error"].casefold()
    done = after.resume(rec["id"])
    assert done["stage"] == "ready" and env.site.count("/cinder.zip") == 1


# ---- failure with an action -------------------------------------------------------------------


def test_failed_check_carries_its_action_and_resume_skips_finished_work(env):
    env.prepare_result = {"status": "failed", "message": "Preparación fallida", "log_path": "", "checks": [
        {"name": "runtime", "passed": True, "detail": "Proton"},
        {"name": "portal", "passed": False, "detail": "El portal de documentos no responde",
         "action": "repair_sandbox"}]}
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "failed" and rec["next_stage"] == "preparing"
    assert rec["error"] == "El portal de documentos no responde" and rec["action"] == "repair_sandbox"
    assert rec["game_id"]
    env.prepare_result = None
    done = env.service.resume(rec["id"])
    assert done["stage"] == "ready" and done["game_id"] == rec["game_id"] and done["action"] == ""
    assert env.site.count("/cinder.zip") == 1 and len(env.games.list_games()) == 1


def test_redistributable_failure_names_the_sandbox_when_the_log_says_so(env, monkeypatch):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    env.runner.codes["DXSETUP.exe"] = 1
    original = env.runner.run_windows

    def sandboxed(*args, **kwargs):
        code = original(*args, **kwargs)
        Path(kwargs["log_path"]).write_text(
            "bwrap: Can't find source path /run/user/1000/doc/by-app/com.valvesoftware.Steam: "
            "Transport endpoint is not connected\n")
        return code

    monkeypatch.setattr(env.runner, "run_windows", sandboxed)
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "failed" and rec["action"] == "repair_sandbox"
    assert rec["error"].startswith("El sandbox de Flatpak no pudo iniciar: bwrap:")
    assert "VC++" not in rec["error"]


# ---- installers -------------------------------------------------------------------------------


def test_silent_installer_installs_into_the_install_game_folder(env):
    entry = env.page("rp", "Repacked Game v2.0 Free Download", "repack.zip", REPACK)
    snaps: list[dict] = []
    done = env.service.start("", entry, mode="auto", progress=snaps.append)
    assert done["stage"] == "ready", done["error"]
    assert "installing" in stages(snaps)
    target = env.data / "installs" / done["id"] / "game"
    call = env.runner.calls[0]
    assert Path(call["exe"]).name == "setup.exe"
    assert call["args"] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                            "/DIR=Z:" + str(target).replace("/", "\\")]
    assert call["game"]["prefix_path"] == str(env.data / "installs" / done["id"] / "prefix")
    game = env.games.get_game(done["game_id"])
    assert game["exe"] == str(target / "Repacked Game/RepackedGame.exe")
    assert game["install_dir"] == str(target / "Repacked Game") and game["writable_game_dir"] is True
    assert "(instalador)" not in game["name"]


def test_installer_without_silent_mode_waits_for_its_window(env):
    entry = env.page("wg", "Windowed Game Free Download", "windowed.zip", WINDOWED)
    snaps: list[dict] = []
    done = env.service.start("", entry, mode="auto", progress=snaps.append)
    assert done["stage"] == "ready", done["error"]
    window = [s for s in snaps if s["waiting_for"] == "installer_window"]
    assert window and window[0]["stage"] == "waiting" and window[0]["next_stage"] == "installing"
    assert env.runner.calls[0]["args"] == []
    exe = env.games.get_game(done["game_id"])["exe"]
    assert exe.endswith("pfx/drive_c/Program Files/Windowed Game/WindowedGame.exe")


def test_installer_failure_reports_its_code_and_log(env):
    entry = env.page("rp", "Repacked Game Free Download", "repack.zip", REPACK)
    env.runner.codes["setup.exe"] = 2
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "failed" and rec["next_stage"] == "installing"
    assert "código 2" in rec["error"] and "installer.log" in rec["error"]


# ---- update mode ------------------------------------------------------------------------------


def test_update_switches_the_record_and_keeps_prefix_userdata_and_old_root(env):
    first = env.page("cv1", "Cinder Valley v1.0 Free Download", "cinder1.zip", PORTABLE)
    second = env.page("cv2", "Cinder Valley v1.1 Free Download", "cinder2.zip", PORTABLE_V2)
    old = env.games.get_game(env.service.start("", first, mode="auto")["game_id"])
    save = Path(old["userdata_path"]) / "SaveGames" / "slot1.sav"
    save.parent.mkdir(parents=True)
    save.write_bytes(b"progress")
    done = env.service.start("", second, mode="auto", update_game_id=old["id"])
    assert done["stage"] == "ready" and done["game_id"] == old["id"]
    new = env.games.get_game(old["id"])
    assert new["exe"] != old["exe"] and Path(new["exe"]).read_bytes().endswith(b"v2")
    assert new["prefix_path"] == old["prefix_path"] and new["userdata_path"] == old["userdata_path"]
    assert save.read_bytes() == b"progress"
    assert new["previous_install_dir"] == old["install_dir"] and Path(old["install_dir"]).is_dir()
    assert new["installed_label"] == "v1.1" and new["source_entry_id"] == second
    assert new["install_dir"] != old["install_dir"] and len(env.games.list_games()) == 1


def test_update_of_a_running_game_is_refused(env):
    first = env.page("cv1", "Cinder Valley v1.0 Free Download", "cinder1.zip", PORTABLE)
    second = env.page("cv2", "Cinder Valley v1.1 Free Download", "cinder2.zip", PORTABLE_V2)
    gid = env.service.start("", first, mode="auto")["game_id"]
    exe = env.games.get_game(gid)["exe"]
    env.games.storage.update_game(gid, {"status": "running"})
    with pytest.raises(GameDockError, match="ejecución"):  # nothing may touch its prefix meanwhile
        env.service.start("", second, mode="auto", update_game_id=gid)
    assert len(env.service.list()) == 1
    env.games.storage.update_game(gid, {"status": "prepared"})

    def launched_meanwhile(snap):
        if snap["stage"] == "detecting":
            env.games.storage.update_game(gid, {"status": "running"})

    rec = env.service.start("", second, mode="auto", update_game_id=gid, progress=launched_meanwhile)
    assert rec["stage"] == "failed" and rec["next_stage"] == "registering" and "ejecución" in rec["error"]
    assert env.games.get_game(gid)["exe"] == exe


def test_resume_refuses_while_the_previous_installer_is_still_open(env, monkeypatch):
    from gamedock.downloads import process_start

    entry = env.page("wg", "Windowed Game Free Download", "windowed.zip", WINDOWED)
    original = env.runner.run_windows

    def window_then_crash(game, exe, args, **kwargs):
        kwargs["on_start"](os.getpid(), process_start(os.getpid()))  # a live process holds the window
        raise Crash

    monkeypatch.setattr(env.runner, "run_windows", window_then_crash)
    with pytest.raises(Crash):
        env.service.start("", entry, mode="auto")
    rec = env.reopen().list()[0]
    assert rec["stage"] == "failed" and rec["next_stage"] == "installing"
    with pytest.raises(GameDockError, match="sigue abierto"):
        env.service.resume(rec["id"])
    assert env.reopen().get(rec["id"])["stage"] == "failed"  # the refusal leaves the record as it was
    monkeypatch.setattr(env.runner, "run_windows", original)
    with env.service.store.connect() as conn:  # the window closed: its process is gone
        state = json.loads(conn.execute("SELECT state FROM installs WHERE id=?", (rec["id"],)).fetchone()[0])
        state["installer_start"] = "0"
        conn.execute("UPDATE installs SET state=? WHERE id=?", (json.dumps(state), rec["id"]))
    assert env.service.resume(rec["id"])["stage"] == "ready"


# ---- local files ------------------------------------------------------------------------------


def test_start_local_archive_extracts_into_the_install_folder(env):
    archive = env.tmp / "downloads" / "Cinder Valley.zip"
    archive.parent.mkdir()
    archive.write_bytes(PORTABLE)
    snaps: list[dict] = []
    done = env.service.start_local(str(archive), mode="auto", shortcut=False, progress=snaps.append)
    assert done["stage"] == "ready", done["error"]
    assert stages(snaps)[0] == "extracting" and "downloading" not in stages(snaps)
    game = env.games.get_game(done["game_id"])
    assert game["exe"] == str(env.data / "installs" / done["id"] / "extracted/Cinder Valley/CinderValley.exe")
    assert game["name"] == "Cinder Valley" and game["installed_by"] == "gamedock"
    assert archive.read_bytes() == PORTABLE and env.site.hits == []


def test_start_local_installer_goes_through_the_installer_stage(env):
    setup = env.tmp / "downloads" / "Repacked Game" / "setup.exe"
    setup.parent.mkdir(parents=True)
    setup.write_bytes(INNO)
    done = env.service.start_local(str(setup), mode="auto", shortcut=False)
    assert done["stage"] == "ready", done["error"]
    assert done["title"] == "Repacked Game"
    call = env.runner.calls[0]
    assert call["exe"] == str(setup) and call["game"]["writable_game_dir"] is False  # not ours: read-only
    assert env.games.get_game(done["game_id"])["exe"].startswith(str(env.data / "installs" / done["id"] / "game"))


def test_start_local_bare_exe_registers_in_place_read_only(env):
    exe = env.tmp / "Games" / "Solo" / "Solo.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(EXE)
    snaps: list[dict] = []
    done = env.service.start_local(str(exe), name="Solo", mode="auto", shortcut=False, progress=snaps.append)
    assert done["stage"] == "ready"
    assert stages(snaps) == ["registering", "preparing", "ready"]
    game = env.games.get_game(done["game_id"])
    assert game["exe"] == str(exe) and game["writable_game_dir"] is False
    assert game["install_dir"] == "" and game["installed_by"] == ""
    assert game["prefix_path"] == str(env.data / "installs" / done["id"] / "prefix")


def test_start_local_refuses_unknown_or_missing_files(env):
    text = env.tmp / "notes.txt"
    text.write_text("hi")
    fake = env.tmp / "fake.exe"
    fake.write_text("<html>")
    for path in (text, fake, env.tmp / "missing.zip"):
        with pytest.raises(GameDockError):
            env.service.start_local(str(path))
    assert env.service.list() == []


# ---- records ----------------------------------------------------------------------------------


def test_dismiss_forgets_the_record_but_never_deletes_files(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    done = env.service.start("", entry, mode="auto")
    exe = Path(env.games.get_game(done["game_id"])["exe"])
    env.service.dismiss(done["id"])
    with pytest.raises(GameDockError):
        env.service.get(done["id"])
    assert exe.is_file() and (env.data / "installs" / done["id"]).is_dir()
    env.service.dismiss(done["id"])  # idempotent


def test_ready_record_cannot_be_resumed_and_list_is_newest_first(env):
    a = env.page("a", "Cinder Valley Free Download", "a.zip", PORTABLE)
    b = env.page("b", "Twin Tools Free Download", "b.zip", AMBIGUOUS)
    first = env.service.start("", a, mode="auto")
    second = env.service.start("", b, mode="auto")
    assert [r["id"] for r in env.service.list()] == [second["id"], first["id"]]
    with pytest.raises(GameDockError):
        env.service.resume(first["id"])
    with pytest.raises(GameDockError):
        env.service.get("nope")


def test_records_live_in_their_own_sqlite_file(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    env.service.start("", entry, mode="auto")
    import sqlite3

    with sqlite3.connect(env.data / "catalog" / "installs.sqlite3") as conn:
        rows = conn.execute("SELECT record FROM installs").fetchall()
    assert len(rows) == 1 and json.loads(rows[0][0])["stage"] == "ready"


# ---- hardening --------------------------------------------------------------------------------

HELPERS_ONLY = make_zip({"Tools/unins000.exe": EXE, "Tools/_CommonRedist/vcredist_x64.exe": EXE, "Tools/a.txt": b""})


def test_installers_and_helpers_are_never_offered_as_the_game(env):
    entry = env.page("hl", "Helper Pack Free Download", "helpers.zip", HELPERS_ONLY)
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "failed" and rec["next_stage"] == "detecting" and rec["candidates"] == []
    assert "instaladores" in rec["error"]
    assert env.games.list_games() == []


def test_a_silent_installer_that_leaves_only_its_uninstaller_fails(env, monkeypatch):
    entry = env.page("rp", "Repacked Game Free Download", "repack.zip", REPACK)

    def only_uninstaller(game, exe, args, **kwargs):
        target = Path(next(a for a in args if a.startswith("/DIR=")).split("=", 1)[1].removeprefix("Z:").replace("\\", "/"))
        target.mkdir(parents=True, exist_ok=True)
        (target / "unins000.exe").write_bytes(EXE)
        return 0

    monkeypatch.setattr(env.runner, "run_windows", only_uninstaller)
    rec = env.service.start("", entry, mode="auto")
    assert rec["stage"] == "failed" and rec["next_stage"] == "installing"
    assert env.games.list_games() == []


def test_program_folder_scan_after_a_window_is_bounded_and_skips_wine_defaults(tmp_path, monkeypatch):
    drive = tmp_path / "prefix/pfx/drive_c"
    for name in ("Alpha Game", "Beta Game", "Internet Explorer"):
        (drive / "Program Files" / name).mkdir(parents=True)
        (drive / "Program Files" / name / f"{name.split()[0]}.exe").write_bytes(EXE)
    scan = install_pipeline._Run._new_program_folders
    assert [Path(p).name for p in scan(str(tmp_path / "prefix"), 0.0)] == ["Alpha Game", "Beta Game"]
    assert scan(str(tmp_path / "prefix"), time.time() + 60) == []  # older than the installer run
    monkeypatch.setattr(install_pipeline, "MAX_PROGRAM_FOLDERS", 1)
    assert len(scan(str(tmp_path / "prefix"), 0.0)) == 1


def test_a_failing_progress_callback_fails_the_record_instead_of_leaving_it_running(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)

    def broken(snap):
        if snap["stage"] == "detecting":
            raise ValueError("ui bug")

    rec = env.service.start("", entry, mode="auto", progress=broken)
    assert rec["stage"] == "failed" and rec["next_stage"] == "detecting"
    assert rec["error"] == "Error inesperado: ValueError"
    assert env.service.get(rec["id"])["stage"] == "failed"
    assert env.service.resume(rec["id"])["stage"] == "ready"


def test_the_grouped_page_is_used_only_for_its_own_versions(env, monkeypatch):
    from fakes_redesign import write_png

    entry = env.page("cv", "Cinder Valley v1.3.2 Free Download", "cinder.zip", PORTABLE)
    art = {k: str(write_png(env.tmp / "art" / f"{k}.png", 8, 8, (0, 0, 0), (9, 9, 9)))
           for k in ("cover_path", "hero_path", "logo_path")}
    page = {"key": "cindervalley", "title": "Cinder Valley", **art, "art_appid": "4242",
            "versions": [{"entry_id": entry, "label": "v1.3.2 TENOKE", "recommended_link": ""}]}
    monkeypatch.setattr(env.catalog, "get_game", lambda key: page if key == "cindervalley" else {})
    done = env.service.start("cindervalley", entry, mode="auto")
    assert done["stage"] == "ready" and done["label"] == "v1.3.2 TENOKE" and done["cover_path"] == art["cover_path"]
    game = env.games.get_game(done["game_id"])
    assert (game["hero_path"], game["logo_path"], game["art_appid"]) == (art["hero_path"], art["logo_path"], "4242")
    assert game["source_key"] == "cindervalley"
    other = {**page, "title": "Another Game", "versions": [{"entry_id": "someone-else", "label": "v7"}]}
    monkeypatch.setattr(env.catalog, "get_game", lambda key: other)
    second = env.service.start("cindervalley", entry, mode="auto", shortcut=False)
    assert second["title"] == "Cinder Valley" and second["label"] == "v1.3.2" and second["cover_path"] == ""


def test_start_refuses_a_key_with_control_characters(env):
    entry = env.page("cv", "Cinder Valley Free Download", "cinder.zip", PORTABLE)
    with pytest.raises(GameDockError):
        env.service.start("bad\nkey", entry)


def test_nothing_downloaded_runs_without_a_click(env):
    entry = env.page("rp", "Repacked Game Free Download", "repack.zip", REPACK)
    rec = env.service.start("", entry, mode="steps")
    while rec["next_stage"] != "installing":
        rec = env.service.resume(rec["id"])
    assert rec["stage"] == "waiting" and env.runner.calls == []
    again = env.reopen()  # a restart, a list and a get never run the waiting stage
    assert again.get(rec["id"])["stage"] == "waiting" and again.list()[0]["next_stage"] == "installing"
    assert env.runner.calls == []
    assert again.resume(rec["id"])["next_stage"] == "detecting"  # the click runs the installer
    assert [Path(c["exe"]).name for c in env.runner.calls] == ["setup.exe"]
