# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
"""Final catalog review regressions CAT-R1..R4, each through the real service (and real Qt).

Every server, socket and child process here is finite, owned by the test and stopped in its
teardown. All state lives under pytest's tmp_path (inherited TMPDIR); nothing touches the user's
games, prefixes or the real GameDock data root, and no public host is contacted.
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_archives import EXE, make_job, make_zip
from test_catalog import (  # noqa: F401  (fixtures are re-exported on purpose)
    Site,
    allow_loopback,
    indexed_service,
    make_service,
    site_factory,
    sitemap_index,
    urlset,
)
from test_downloads import part_files, prepared

from gamedock import archives, catalog, catalog_http, downloads
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

SRC = Path(__file__).resolve().parents[1] / "src"
ARTICLE = (b'<article><h1>Slow Fixture Free Download</h1>'
           b'<a class="gp-download-buttons" href="https://example.org/x.zip">Download</a></article>')


# --- finite fixture servers -------------------------------------------------------------------


@pytest.fixture
def stop():
    """Set at teardown so every trickling handler ends at once (they are finite anyway)."""
    event = threading.Event()
    yield event
    event.set()


def trickle_body(body: bytes, *, delay: float, stop: threading.Event, content_type="text/html"):
    """Route that sends complete headers, then one byte per `delay` seconds."""

    def route(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        try:
            for index in range(len(body)):
                handler.wfile.write(body[index:index + 1])
                handler.wfile.flush()
                if stop.wait(delay):
                    return
        except OSError:
            pass  # the client went away: exactly what cancellation should cause

    return route


def trickle_headers(*, delay: float, count: int, stop: threading.Event):
    """Route that sends a status line, then never-finishing header bytes, one per `delay`."""

    def route(handler):
        try:
            handler.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            handler.wfile.flush()
            for _ in range(count):
                if stop.wait(delay):
                    return
                handler.wfile.write(b"a")
                handler.wfile.flush()
        except OSError:
            pass
        handler.close_connection = True

    return route


def stall_after_first_byte(body: bytes, *, pause: float, stop: threading.Event):
    def route(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/zip")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        try:
            handler.wfile.write(body[:1])
            handler.wfile.flush()
            if not stop.wait(pause):
                handler.wfile.write(body[1:])
        except OSError:
            pass

    return route


@contextmanager
def silent_tcp_server(stop: threading.Event, *, hold: float = 6.0):
    """Accepts connections and never answers (a TLS server stuck before its ServerHello)."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    listener.settimeout(0.1)
    held: list[socket.socket] = []

    def serve():
        deadline = time.monotonic() + hold
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            held.append(conn)
        for conn in held:
            conn.close()

    thread = threading.Thread(target=serve, name="fixture-silent-tcp")
    thread.start()
    try:
        yield listener.getsockname()[1]
    finally:
        stop.set()
        thread.join(5)
        listener.close()
        assert not thread.is_alive()


@contextmanager
def full_backlog_listener():
    """A real listener whose accept queue is full, so a new TCP connect stays pending."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(0)
    port = listener.getsockname()[1]
    filler = socket.create_connection(("127.0.0.1", port), timeout=2)
    probe = socket.socket()
    probe.settimeout(0.3)
    try:
        with pytest.raises(TimeoutError):  # proves the next connect really hangs on this host
            probe.connect(("127.0.0.1", port))
    finally:
        probe.close()
    try:
        yield port
    finally:
        filler.close()
        listener.close()


class Outcome(SimpleNamespace):
    def join(self, timeout: float) -> None:
        self.thread.join(timeout)


def in_thread(work) -> Outcome:
    outcome = Outcome(result=None, error=None, finished=None)

    def run():
        try:
            outcome.result = work()
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            outcome.error = exc
        finally:
            outcome.finished = time.monotonic()

    outcome.thread = threading.Thread(target=run, name="fixture-caller")
    outcome.thread.start()
    return outcome


def wait_for(predicate, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "finite fixture timeout"
        time.sleep(0.01)


def resolver_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("gamedock-resolve")]


def entry_for(svc: CatalogService, url: str) -> str:
    svc._save_batch([(url, "")])
    return svc.search(catalog._slug(url).split("-")[0])["items"][0]["id"]


# --- CAT-R1: hostile XML independent of byte encoding ----------------------------------------


@pytest.mark.parametrize("codec,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
def test_utf16_entity_sitemap_is_refused_through_sync(tmp_path, site_factory, codec, bom):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml", f"{base}/post-sitemap2.xml")
    text = (
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE urlset [<!ENTITY a "abcd">]>'
        f"<urlset><url><loc>{base}/&a;&a;-free-download/</loc></url></urlset>"
    )
    body = bom + text.encode(codec)
    assert len(body) < 400  # a tiny finite payload, not the report's 134M-character expansion
    site.routes["/post-sitemap.xml"] = (200, {"Content-Type": "application/xml"}, body)
    site.routes["/post-sitemap2.xml"] = urlset(f"{base}/ok-free-download/")
    svc = make_service(tmp_path, site)
    result = svc.sync_index()
    assert result["indexed"] == 1 and result["complete"] is False
    assert any(e.startswith("post-sitemap.xml:") for e in result["errors"])
    assert svc.search("abcd")["matched"] == 0 and svc.search("ok")["matched"] == 1


def test_plain_utf16_sitemap_without_declarations_still_indexes(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    text = urlset(f"{base}/utf-sixteen-free-download/").replace('version="1.0"', 'version="1.0" encoding="UTF-16"')
    site.routes["/post-sitemap.xml"] = (200, {"Content-Type": "application/xml"}, text.encode("utf-16"))
    result = make_service(tmp_path, site).sync_index()
    assert result["indexed"] == 1 and result["complete"] is True and result["errors"] == []


def test_overlong_loc_is_dropped_before_url_splitting(tmp_path, site_factory, monkeypatch):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = urlset(f"{base}/" + "x" * 600 + "-free-download/", f"{base}/short-free-download/")
    real = catalog.urlsplit
    lengths: list[int] = []

    def recording(url, *args, **kwargs):
        lengths.append(len(url))
        return real(url, *args, **kwargs)

    monkeypatch.setattr(catalog, "urlsplit", recording)
    result = make_service(tmp_path, site).sync_index()
    assert result["indexed"] == 1
    assert lengths and max(lengths) <= 500  # the existing source URL bound


# --- CAT-R2: wall-clock budgets and real cancellation -----------------------------------------


def test_details_cancel_interrupts_a_sub_chunk_trickle(tmp_path, site_factory, stop):
    svc, site = indexed_service(tmp_path, site_factory, ["slow-free-download"])
    site.routes["/slow-free-download/"] = trickle_body(ARTICLE, delay=0.1, stop=stop)  # ~12 s finite
    entry_id = svc.search("slow")["items"][0]["id"]
    cancel = threading.Event()
    outcome = in_thread(lambda: svc.details(entry_id, cancel=cancel))
    wait_for(lambda: "/slow-free-download/" in site.hits or outcome.finished, 5)
    time.sleep(0.3)
    cancelled_at = time.monotonic()
    cancel.set()
    outcome.join(5)
    assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0
    assert isinstance(outcome.error, GameDockError)
    assert svc.get_entry(entry_id)["details_loaded"] is False


def test_metadata_budget_bounds_partial_headers_after_a_redirect(tmp_path, site_factory, stop, monkeypatch):
    monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 1.0, raising=False)
    svc, site = indexed_service(tmp_path, site_factory, ["slow-free-download"])
    site.routes["/slow-free-download/"] = (302, {"Location": f"{site.base}/hop/"}, b"")
    site.routes["/hop/"] = trickle_headers(delay=0.1, count=80, stop=stop)  # ~8 s finite
    entry_id = svc.search("slow")["items"][0]["id"]
    started = time.monotonic()
    with pytest.raises(GameDockError):
        svc.details(entry_id)
    assert time.monotonic() - started < 2.5
    assert "/hop/" in site.hits  # the redirect hop shared the request's one wall-clock budget


def test_slow_dns_resolution_is_bounded_and_cancellable(tmp_path, monkeypatch):
    # Hold the OS lookup boundary in a real child; production must terminate/reap it,
    # not rely on releasing a fixture gate or on a daemon thread eventually finishing.
    processes = []
    real_start = catalog_http._start_resolver

    def observed_start(host, port):
        process = real_start(host, port)
        processes.append(process)
        return process

    monkeypatch.setattr(catalog_http, "_RESOLVER_CODE", "import time; time.sleep(6)")
    monkeypatch.setattr(catalog_http, "_start_resolver", observed_start)
    monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 1.0, raising=False)
    svc = CatalogService(tmp_path / "data")
    svc.allowed_hosts = {"slow-dns.test"}
    entry_id = entry_for(svc, "http://slow-dns.test/resolver-free-download/")
    try:
        started = time.monotonic()
        with pytest.raises(GameDockError):
            svc.details(entry_id)
        assert time.monotonic() - started < 2.5
        assert processes and all(p.poll() is not None for p in processes)
        cancel = threading.Event()
        outcome = in_thread(lambda: svc.details(entry_id, cancel=cancel))
        time.sleep(0.3)
        cancelled_at = time.monotonic()
        cancel.set()
        outcome.join(5)
        assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0
        assert isinstance(outcome.error, GameDockError)
        assert all(p.poll() is not None for p in processes)
        assert resolver_threads() == []
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=2)



def test_slow_tcp_connect_is_bounded_and_cancellable(tmp_path, allow_loopback, monkeypatch):
    monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 1.0, raising=False)
    with full_backlog_listener() as port:
        svc = CatalogService(tmp_path / "data")
        svc.allowed_hosts = {"127.0.0.1"}
        entry_id = entry_for(svc, f"http://127.0.0.1:{port}/connect-free-download/")
        started = time.monotonic()
        with pytest.raises(GameDockError):
            svc.details(entry_id)
        assert time.monotonic() - started < 2.5
        cancel = threading.Event()
        outcome = in_thread(lambda: svc.details(entry_id, cancel=cancel))
        time.sleep(0.3)
        cancelled_at = time.monotonic()
        cancel.set()
        outcome.join(5)
        assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0


def test_stalled_tls_handshake_is_bounded_and_cancellable(tmp_path, allow_loopback, stop, monkeypatch):
    monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 1.0, raising=False)
    with silent_tcp_server(stop) as port:
        svc = CatalogService(tmp_path / "data")
        svc.allowed_hosts = {"127.0.0.1"}
        entry_id = entry_for(svc, f"https://127.0.0.1:{port}/handshake-free-download/")
        started = time.monotonic()
        with pytest.raises(GameDockError):
            svc.details(entry_id)
        assert time.monotonic() - started < 2.5
        cancel = threading.Event()
        outcome = in_thread(lambda: svc.details(entry_id, cancel=cancel))
        time.sleep(0.3)
        cancelled_at = time.monotonic()
        cancel.set()
        outcome.join(5)
        assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0


def test_download_cancel_interrupts_a_sub_chunk_trickle(tmp_path, site_factory, stop):
    body = b"PK" + b"x" * 78  # far below one 64 KiB read
    route = trickle_body(body, delay=0.1, stop=stop, content_type="application/zip")  # ~8 s finite
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/slow.zip", routes={"/slow.zip": route})
    cancel = threading.Event()
    outcome = in_thread(lambda: svc.download(entry_id, f"{site.base}/slow.zip", cancel=cancel))
    wait_for(lambda: "/slow.zip" in site.hits, 5)
    time.sleep(0.4)
    cancelled_at = time.monotonic()
    cancel.set()
    outcome.join(5)
    assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0
    assert outcome.error is None and outcome.result["status"] == "cancelled"
    assert not part_files(svc.data_dir)


def test_a_legitimate_transfer_outlives_the_metadata_and_header_budgets(tmp_path, site_factory, stop, monkeypatch):
    monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 0.5, raising=False)
    monkeypatch.setattr(downloads, "HEADER_BUDGET", 0.5, raising=False)
    body = b"PK" + b"y" * 13
    route = trickle_body(body, delay=0.1, stop=stop, content_type="application/zip")  # ~1.5 s
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/ok.zip", routes={"/ok.zip": route})
    job = svc.download(entry_id, f"{site.base}/ok.zip")
    assert job["status"] == "downloaded" and Path(job["archive_path"]).read_bytes() == body


def test_the_explicit_transfer_budget_ends_an_endless_trickle(tmp_path, site_factory, stop, monkeypatch):
    monkeypatch.setattr(downloads, "TRANSFER_BUDGET", 1.0, raising=False)
    body = b"PK" + b"z" * 78
    route = trickle_body(body, delay=0.1, stop=stop, content_type="application/zip")  # ~8 s finite
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/long.zip", routes={"/long.zip": route})
    started = time.monotonic()
    with pytest.raises(GameDockError):
        svc.download(entry_id, f"{site.base}/long.zip")
    assert time.monotonic() - started < 2.5
    assert svc.list_jobs()[0]["status"] == "failed" and not part_files(svc.data_dir)


def test_a_stalled_transfer_fails_after_the_idle_limit(tmp_path, site_factory, stop, monkeypatch):
    monkeypatch.setattr(downloads, "IDLE_LIMIT", 0.5, raising=False)
    route = stall_after_first_byte(b"PK" + b"q" * 30, pause=6, stop=stop)
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/idle.zip", routes={"/idle.zip": route})
    started = time.monotonic()
    with pytest.raises(GameDockError):
        svc.download(entry_id, f"{site.base}/idle.zip")
    assert time.monotonic() - started < 2.0


# --- CAT-R2: the real MainWindow closes promptly over real trickling requests --------------------


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o700)
    for key, value in {"HOME": home, "XDG_DATA_HOME": home / "data", "XDG_CONFIG_HOME": home / "config",
                       "XDG_CACHE_HOME": home / "cache", "XDG_RUNTIME_DIR": runtime}.items():
        monkeypatch.setenv(key, str(value))
    return home


def select_entry(panel, entry_id: str) -> None:
    from gamedock.ui.catalog import ROW_ROLE

    for row in range(panel.result_list.count()):
        if panel.result_list.item(row).data(ROW_ROLE)["id"] == entry_id:
            panel.result_list.setCurrentRow(row)
            return
    raise AssertionError("entry not listed")


def test_real_main_window_close_is_prompt_over_trickled_download_and_details(
    qtbot, tmp_path, site_factory, stop, isolated_home, monkeypatch
):
    from gamedock import steam_store
    from gamedock.service import GameService
    from gamedock.ui.window import MainWindow

    class OfflineSteam:  # no public host in tests: Steam art is simply missing
        def __init__(self, **_kw):
            pass

        def search(self, *_a, **_k):
            raise steam_store.SteamUnavailable("offline")

        appdetails = image = image_at = search

    svc, site = indexed_service(tmp_path, site_factory, ["cached-free-download", "slow-free-download"])
    svc.steam = OfflineSteam()
    monkeypatch.setattr(steam_store, "SteamStore", OfflineSteam)
    base = site.base
    site.routes["/cached-free-download/"] = (
        f'<article><h1>Cached Fixture Free Download</h1>'
        f'<a class="gp-download-buttons" href="{base}/slow.zip">Download</a></article>'
    )
    site.routes["/slow.zip"] = trickle_body(b"PK" + b"x" * 126, delay=0.1, stop=stop,
                                            content_type="application/zip")  # ~13 s finite
    site.routes["/slow-free-download/"] = trickle_body(ARTICLE, delay=0.1, stop=stop)  # ~12 s finite
    cached = svc.search("cached")["items"][0]["id"]
    svc.details(cached)
    keys = {card["title"].split()[0].casefold(): card["key"] for card in svc.search_games("")["items"]}

    win = MainWindow(GameService(svc.data_dir))
    win.catalog_service_factory = lambda: svc
    qtbot.addWidget(win)
    win.show()
    win.catalog_nav.click()
    panel = win.catalog_panel
    try:
        assert panel.objectName() == "catalogWorkspace"
        # the slow card's artwork already reads its trickled page (no Steam match): not idle
        qtbot.waitUntil(lambda: panel.grid.count() == 2, timeout=5000)
        panel.show_game(keys["cached"])
        install = panel.game_page.install
        qtbot.waitUntil(lambda: install.isVisible() and install.isEnabled()
                        and panel.game_page.link().get("url") == f"{base}/slow.zip", timeout=5000)
        install.click()
        qtbot.waitUntil(lambda: "/slow.zip" in site.hits, timeout=5000)
        panel.show_browse()
        panel.show_game(keys["slow"])
        qtbot.waitUntil(lambda: "/slow-free-download/" in site.hits, timeout=5000)
        assert panel.downloads.is_busy()  # the install pipeline is downloading
        qtbot.waitUntil(lambda: panel._runner.any_busy("details:"), timeout=5000)  # its page loads
        closed_at = time.monotonic()
        win.close()
        assert win.isVisible()  # it first waits for its owned workers to acknowledge
        qtbot.waitUntil(lambda: not win.isVisible(), timeout=3000)
        assert time.monotonic() - closed_at < 3.0
        assert not panel.is_busy()
        job = svc.list_jobs()[0]
        assert job["status"] == "cancelled" and not part_files(svc.data_dir)
    finally:
        stop.set()
        qtbot.waitUntil(lambda: not panel.is_busy(), timeout=10000)
        win.close()


# --- CAT-R3: retry extraction from the retained archive (real service + Qt) ---------------------


def many_files_zip(count: int = 6000) -> bytes:
    entries: dict = {f"Game/data/{index:05d}.bin": b"x" for index in range(count)}
    entries["Game/Game.exe"] = EXE
    return make_zip(entries)


def open_panel(qtbot, svc, library):
    from gamedock.ui.catalog import CatalogPanel

    panel = CatalogPanel(svc, library)
    qtbot.addWidget(panel)
    panel.show()
    qtbot.waitUntil(lambda: not panel.is_busy() and panel.job_list.count() == 1, timeout=5000)
    panel.job_list.setCurrentRow(0)
    return panel


def close_panel(qtbot, panel) -> None:
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=10000)
    panel.close()


def test_ui_retries_extraction_after_a_real_cancel_and_after_reopening(qtbot, tmp_path, isolated_home):
    from gamedock.service import GameService

    svc = CatalogService(tmp_path / "data")
    library = GameService(svc.data_dir)
    job_id, job_dir, archive = make_job(svc, many_files_zip())
    panel = open_panel(qtbot, svc, library)
    try:
        assert panel.extract_button.isEnabled()
        panel.extract_button.click()
        qtbot.waitUntil(lambda: any(op.kind == "extract" and op.progress for op in panel._ops.values()),
                        timeout=5000)
        panel.cancel_button.click()
        qtbot.waitUntil(lambda: not panel.is_busy(), timeout=10000)
        job = svc.get_job(job_id)
        assert job["status"] == "cancelled" and archive.exists() and not (job_dir / "extracted").exists()
        panel.job_list.setCurrentRow(0)
        assert panel.extract_button.isEnabled()  # the action guard and predicate agree with the backend
    finally:
        close_panel(qtbot, panel)

    reopened = open_panel(qtbot, CatalogService(svc.data_dir), library)
    try:
        assert reopened.extract_button.isEnabled()
        reopened.extract_button.click()
        qtbot.waitUntil(lambda: svc.get_job(job_id)["status"] == "ready" and not reopened.is_busy(), timeout=20000)
        reopened.job_list.setCurrentRow(0)
        assert reopened.exe_combo.count() == 1 and reopened.register_button.isEnabled()
    finally:
        close_panel(qtbot, reopened)


def test_ui_retries_extraction_after_a_recoverable_failure(qtbot, tmp_path, isolated_home, monkeypatch):
    from gamedock.service import GameService

    svc = CatalogService(tmp_path / "data")
    job_id, _, archive = make_job(svc, make_zip({"Game/Game.exe": EXE}))
    panel = open_panel(qtbot, svc, GameService(svc.data_dir))
    try:
        with monkeypatch.context() as patched:  # a transient "disk full" at preflight
            patched.setattr(archives.shutil, "disk_usage", lambda _p: SimpleNamespace(total=1, used=1, free=1))
            panel.extract_button.click()
            qtbot.waitUntil(lambda: svc.get_job(job_id)["status"] == "failed" and not panel.is_busy(),
                            timeout=5000)
        assert "espacio" in svc.get_job(job_id)["error"] and archive.exists()
        panel.job_list.setCurrentRow(0)
        assert panel.extract_button.isEnabled()
        panel.extract_button.click()
        qtbot.waitUntil(lambda: svc.get_job(job_id)["status"] == "ready" and not panel.is_busy(), timeout=5000)
    finally:
        close_panel(qtbot, panel)


def test_ui_never_offers_extraction_for_a_failed_download_without_an_archive(qtbot, tmp_path, isolated_home):
    from gamedock.service import GameService

    svc = CatalogService(tmp_path / "data")
    job_id, _, archive = make_job(svc, b"PK", status="failed")
    archive.unlink()
    with svc.store.write() as conn:
        conn.execute("UPDATE jobs SET archive_path='' WHERE id=?", (job_id,))
    panel = open_panel(qtbot, svc, GameService(svc.data_dir))
    try:
        assert not panel.extract_button.isEnabled()
    finally:
        close_panel(qtbot, panel)


# --- CAT-R4: a crash between publication and the durable ready state ---------------------------


CRASH_CHILD = """
import os, sys
from gamedock.catalog import CatalogService

class CrashAfterPublication(CatalogService):
    def _update_job(self, job_id, **fields):
        if fields.get("status") == "ready":
            os._exit(23)
        return super()._update_job(job_id, **fields)

CrashAfterPublication(sys.argv[1]).extract(sys.argv[2])
"""


def crash_at_publication(svc: CatalogService, job_id: str) -> None:
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-c", CRASH_CHILD, str(svc.data_dir), job_id],
                          env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 23, done.stderr


def crashed_job(svc: CatalogService):
    job_id, job_dir, archive = make_job(svc, make_zip({"Game/Game.exe": EXE, "Game/data/pak0.bin": b"p" * 4096}))
    crash_at_publication(svc, job_id)
    published = job_dir / "extracted"
    assert (published / "Game" / "Game.exe").is_file()
    restarted = CatalogService(svc.data_dir)
    job = restarted.get_job(job_id)
    assert job["status"] == "failed" and job["executables"] == [] and job["extracted_dir"] == ""
    return restarted, job_id, job_dir, archive


def test_crash_after_publication_is_recovered_by_a_ui_retry_without_redownloading(
    qtbot, tmp_path, isolated_home
):
    from gamedock.service import GameService

    svc, job_id, job_dir, archive = crashed_job(CatalogService(tmp_path / "data"))
    exe = job_dir / "extracted" / "Game" / "Game.exe"
    inode = exe.stat().st_ino
    library = GameService(svc.data_dir)
    panel = open_panel(qtbot, svc, library)
    try:
        assert panel.extract_button.isEnabled()
        panel.extract_button.click()
        qtbot.waitUntil(lambda: svc.get_job(job_id)["status"] == "ready" and not panel.is_busy(), timeout=5000)
        job = svc.get_job(job_id)
        assert job["executables"] == [str(exe)] and job["extracted_dir"] == str(job_dir / "extracted")
        assert exe.stat().st_ino == inode  # the owned published tree was adopted, not re-extracted
        assert archive.exists() and job["sha256"]
        panel.job_list.setCurrentRow(0)
        assert panel.register_button.isEnabled()
        with qtbot.waitSignal(panel.game_added, timeout=5000) as added:
            panel.register_button.click()
        assert library.get_game(added.args[0])["exe"] == str(exe)
    finally:
        close_panel(qtbot, panel)


def test_a_replaced_published_tree_is_never_adopted(tmp_path):
    svc, job_id, job_dir, _ = crashed_job(CatalogService(tmp_path / "data"))
    published = job_dir / "extracted"
    published.rename(job_dir / "moved-away")
    shutil.copytree(job_dir / "moved-away", published)  # same content, but not the tree we published
    (published / "foreign.txt").write_text("keep")
    with pytest.raises(GameDockError, match="existe"):
        svc.extract(job_id)
    assert (published / "foreign.txt").read_text() == "keep"
    assert (job_dir / "moved-away" / "Game" / "Game.exe").is_file()
    assert svc.get_job(job_id)["status"] == "failed"


def test_a_published_tree_that_no_longer_matches_the_archive_is_never_adopted(tmp_path):
    svc, job_id, job_dir, _ = crashed_job(CatalogService(tmp_path / "data"))
    pak = job_dir / "extracted" / "Game" / "data" / "pak0.bin"
    pak.write_bytes(b"changed")
    with pytest.raises(GameDockError, match="existe"):
        svc.extract(job_id)
    assert pak.read_bytes() == b"changed"
    assert svc.get_job(job_id)["status"] == "failed"


def test_a_foreign_extracted_dir_without_an_owner_record_is_untouched(tmp_path):
    svc = CatalogService(tmp_path / "data")
    job_id, job_dir, _ = make_job(svc, make_zip({"Game/Game.exe": EXE}))
    foreign = job_dir / "extracted"
    (foreign / "Game").mkdir(parents=True)
    (foreign / "Game" / "Game.exe").write_bytes(EXE)  # identical bytes, but not published by GameDock
    with pytest.raises(GameDockError, match="existe"):
        svc.extract(job_id)
    assert (foreign / "Game" / "Game.exe").read_bytes() == EXE
    assert svc.get_job(job_id)["status"] == "failed"


# --- TLS verification survives the guarded transport ------------------------------------------


def self_signed(tmp_path: Path) -> tuple[Path, Path]:
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                       critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path


@contextmanager
def tls_site(routes: dict, cert: Path, key: Path):
    site = Site(routes)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server: ThreadingHTTPServer = site.server
    server.socket = context.wrap_socket(server.socket, server_side=True)
    site.base = site.base.replace("http://", "https://")
    try:
        yield site
    finally:
        site.close()


def test_untrusted_tls_certificates_are_still_rejected(tmp_path, allow_loopback):
    cert, key = self_signed(tmp_path)
    with tls_site({"/robots.txt": (404, {}, b"")}, cert, key) as site:
        svc = CatalogService(tmp_path / "data")
        svc.allowed_hosts = {"127.0.0.1"}
        entry_id = entry_for(svc, f"{site.base}/tls-free-download/")
        with pytest.raises(GameDockError, match="CERTIFICATE_VERIFY_FAILED"):
            svc.details(entry_id)


def test_default_tls_context_still_requires_verified_certificates():
    context = catalog_http._tls_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname is True


def test_verified_tls_reads_are_bounded_and_cancellable(tmp_path, allow_loopback, stop, monkeypatch):
    cert, key = self_signed(tmp_path)
    trusted = catalog_http._tls_context.__wrapped__()  # same verifying factory, plus the fixture CA
    trusted.load_verify_locations(cert)
    monkeypatch.setattr(catalog_http, "_tls_context", lambda: trusted)
    routes = {
        "/robots.txt": (404, {}, b""),
        "/fast-free-download/": ARTICLE,
        "/slow-free-download/": trickle_body(ARTICLE, delay=0.1, stop=stop),  # ~12 s finite
    }
    with tls_site(routes, cert, key) as site:
        svc = CatalogService(tmp_path / "data")
        svc.allowed_hosts = {"127.0.0.1"}
        fast = svc.details(entry_for(svc, f"{site.base}/fast-free-download/"))
        assert fast["title_verified"] and fast["title"] == "Slow Fixture Free Download"
        slow = entry_for(svc, f"{site.base}/slow-free-download/")
        cancel = threading.Event()
        outcome = in_thread(lambda: svc.details(slow, cancel=cancel))
        wait_for(lambda: "/slow-free-download/" in site.hits or outcome.finished, 5)
        time.sleep(0.3)
        cancelled_at = time.monotonic()
        cancel.set()
        outcome.join(5)
        assert outcome.finished is not None and outcome.finished - cancelled_at < 1.0
        assert isinstance(outcome.error, GameDockError)


# --- follow-ups from the independent review of the fix ---------------------------------------


def test_redirect_bodies_are_not_read_into_memory(tmp_path, site_factory, stop):
    sent: list[int] = []
    finished = threading.Event()
    svc, site = indexed_service(tmp_path, site_factory, ["hop-free-download"])

    def huge_redirect(handler):
        handler.send_response(302)
        handler.send_header("Location", f"{site.base}/target/")
        handler.send_header("Content-Length", str(64 * 2**20))
        handler.end_headers()
        chunk = b"r" * 65536
        try:
            for _ in range(1024):  # at most 64 MiB: finite
                if stop.is_set():
                    break
                handler.wfile.write(chunk)
                sent.append(len(chunk))
        except OSError:
            pass  # the client closed the hop without reading it
        finally:
            finished.set()

    site.routes["/hop-free-download/"] = huge_redirect
    site.routes["/target/"] = ARTICLE
    entry = svc.details(svc.search("hop")["items"][0]["id"])
    assert entry["title"] == "Slow Fixture Free Download"
    assert finished.wait(10)
    assert sum(sent) <= 16 * 2**20  # socket buffers only, never the whole 64 MiB body


def test_connect_falls_through_to_the_next_validated_address(tmp_path, site_factory, monkeypatch):
    site = site_factory({"/two-free-download/": ARTICLE})
    site_port = site.server.server_address[1]
    real = catalog_http._resolve
    with full_backlog_listener() as dead_port:
        def two_addresses(host, port, budget):
            if host == "two.test":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", dead_port)),
                        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", site_port))]
            return real(host, port, budget)

        monkeypatch.setattr(catalog_http, "_resolve", two_addresses)
        monkeypatch.setattr(catalog_http, "METADATA_BUDGET", 5.0, raising=False)
        monkeypatch.setattr(catalog_http, "ADDRESS_CONNECT_LIMIT", 0.5, raising=False)
        svc = CatalogService(tmp_path / "data")
        svc.allowed_hosts = {"two.test"}
        entry_id = entry_for(svc, f"http://two.test:{site_port}/two-free-download/")
        started = time.monotonic()
        assert svc.details(entry_id)["title_verified"] is True
        assert time.monotonic() - started < 3.0


def test_idle_limit_counts_only_time_spent_waiting_for_the_host(tmp_path, site_factory, monkeypatch):
    monkeypatch.setattr(downloads, "IDLE_LIMIT", 0.3, raising=False)
    body = b"PK" + os.urandom(300_000)
    route = (200, {"Content-Type": "application/zip"}, body)
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/burst.zip", routes={"/burst.zip": route})
    paused: list[bool] = []

    def slow_consumer(event):  # the app, not the host, is slow for longer than the idle limit
        if event["phase"] == "download" and event["done"] and not paused:
            paused.append(True)
            time.sleep(0.8)

    job = svc.download(entry_id, f"{site.base}/burst.zip", progress=slow_consumer)
    assert paused and job["status"] == "downloaded" and Path(job["archive_path"]).read_bytes() == body


def test_cancel_interrupts_backpressured_request_headers():
    """A large GET/header write must observe cancel, not its whole metadata timeout."""
    left, peer = socket.socketpair()
    sender = catalog_http._GuardedSocket(fileno=left.detach())
    sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    cancel = threading.Event()
    sender.budget = catalog_http.Budget(3.0, cancel)
    began, done = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def write():
        began.set()
        try:
            sender.sendall(b"x" * 1_048_576)
        except BaseException as exc:
            errors.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=write)
    thread.start()
    try:
        assert began.wait(1.0)
        time.sleep(0.05)
        cancel.set()
        assert done.wait(0.8), "request headers ignored cancellation while backpressured"
        assert len(errors) == 1 and isinstance(errors[0], catalog_http.Cancelled)
    finally:
        peer.close()
        thread.join(4.0)
        sender.close()
        assert not thread.is_alive()

