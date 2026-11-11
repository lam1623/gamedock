# ruff: noqa: F811  (fixtures imported from sibling test modules are used as arguments)
"""Extraction retries on the new path: Descargas over the real InstallService (issue #9).

These replace the CAT-R3/R4 UI regressions that drove the old page-level ``CatalogPanel``. Each one
uses the real ``MainWindow`` (catalog workspace and Descargas), the real ``InstallService``,
``CatalogService`` and ``GameService`` over a local HTTP server on 127.0.0.1, and clicks the row's
own buttons. Preparation and shortcuts are the stubs of ``test_install_pipeline.Env``; the runner is
its fake. No Wine, Proton, installer or game process runs and every path lives under tmp_path.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QPushButton
from test_install_pipeline import EXE, env, make_zip  # noqa: F401  (env is a fixture)

from gamedock import archives, steam_store
from gamedock.catalog import CatalogService
from gamedock.install_pipeline import InstallService
from gamedock.ui.window import MainWindow

SRC = Path(__file__).resolve().parents[1] / "src"


class OfflineSteam:  # no public host in tests: Steam art is simply missing
    def __init__(self, **_kw):
        pass

    def search(self, *_a, **_k):
        raise steam_store.SteamUnavailable("offline")

    appdetails = image = image_at = search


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


@pytest.fixture
def app(isolated_home, env, monkeypatch):
    """The real services of ``env`` with nothing reaching a public host and no shortcut."""
    monkeypatch.setattr(steam_store, "SteamStore", OfflineSteam)
    env.catalog.steam = OfflineSteam()
    env.games.update_settings({"check_app_updates": False, "check_game_updates": False,
                               "auto_refresh_catalog": False, "auto_install": True,
                               "create_shortcut": False})
    return env


def reopened(env) -> tuple[CatalogService, InstallService]:
    """What a new GameDock process builds over the same data."""
    catalog = CatalogService(env.data)
    catalog.allowed_hosts = {"127.0.0.1"}
    catalog.steam = OfflineSteam()
    return catalog, InstallService(env.data, env.games, catalog, runner=env.runner)


def open_descargas(qtbot, env, catalog=None, installs=None):
    win = MainWindow(env.games)
    win.catalog_service_factory = lambda: catalog or env.catalog
    win.install_service_factory = lambda: installs or env.service
    qtbot.addWidget(win)
    win.resize(1440, 900)
    win.show()
    win.show_downloads()
    panel = win.catalog_panel
    assert panel is not None and panel.objectName() == "catalogWorkspace"
    return win, panel


def close_window(qtbot, win) -> None:
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=10000)


def row_for(panel, install_id: str | None = None):
    rows = [row for row in panel.downloads.rows() if row.isVisible()
            and (install_id is None or row.property("installId") == install_id)]
    return rows[0] if len(rows) == 1 else None


def button(row, key: str) -> QPushButton:
    found = row.findChild(QPushButton, f"install{key.capitalize()}Button")
    assert found is not None, key
    return found


def settled(qtbot, panel, install_id: str, stage: str, timeout: int = 20000):
    """Wait until the row of ``install_id`` shows ``stage`` and its pipeline call has returned."""
    qtbot.waitUntil(lambda: (row_for(panel, install_id) is not None
                             and row_for(panel, install_id).property("stage") == stage
                             and not panel.downloads.is_running(install_id)
                             and not panel.downloads.is_busy()), timeout=timeout)
    return row_for(panel, install_id)


def only_record(installs) -> dict:
    records = installs.list()
    assert len(records) == 1, records
    return records[0]


class FullDisk:
    """``shutil`` as the extractor sees it during a transient "disk full"; downloads are unaffected."""

    def __getattr__(self, name):
        return getattr(shutil, name)

    @staticmethod
    def disk_usage(_path):
        return SimpleNamespace(total=1, used=1, free=1)


def many_files_zip(count: int = 600) -> bytes:
    entries: dict = {f"Many Files/data/{index:05d}.bin": b"x" for index in range(count)}
    entries["Many Files/ManyFiles.exe"] = EXE
    return make_zip(entries)


# --- CAT-R3 on the new path: retry extraction from the retained archive ------------------------


def test_extraction_retry_after_a_real_cancel_and_after_reopening_the_app(app, qtbot, monkeypatch):
    entry = app.page("many-files-free-download", "Many Files Free Download", "many.zip", many_files_zip())
    hold, held = threading.Event(), threading.Event()
    real_extract = CatalogService.extract

    def paced(self, job_id, progress=None, cancel=None):
        """The real extraction, held after its first entry until it is cancelled or released."""
        def report(info):
            if progress is not None:
                progress(info)
            held.set()
            while not hold.is_set() and not (cancel is not None and cancel.is_set()):
                time.sleep(0.005)
        return real_extract(self, job_id, progress=report, cancel=cancel)

    monkeypatch.setattr(CatalogService, "extract", paced)
    win, panel = open_descargas(qtbot, app)
    try:
        assert panel.start_install("", entry, title="Many Files")
        assert held.wait(20), "the extraction never started"
        install_id = only_record(app.service)["id"]
        qtbot.waitUntil(lambda: row_for(panel, install_id) is not None
                        and button(row_for(panel, install_id), "cancel").isVisible(), timeout=5000)
        button(row_for(panel, install_id), "cancel").click()
        row = settled(qtbot, panel, install_id, "cancelled")
        record = app.service.get(install_id)
        assert record["next_stage"] == "extracting"
        job = app.catalog.get_job(record["job_id"])
        job_dir = Path(job["archive_path"]).parent
        assert job["status"] == "cancelled" and Path(job["archive_path"]).is_file()
        assert not (job_dir / "extracted").exists()
        assert button(row, "retry").isVisible() and not button(row, "cancel").isVisible()
    finally:
        close_window(qtbot, win)

    hold.set()
    catalog, installs = reopened(app)
    win, panel = open_descargas(qtbot, app, catalog, installs)
    try:
        qtbot.waitUntil(lambda: row_for(panel, install_id) is not None, timeout=5000)
        row = row_for(panel, install_id)
        assert row.property("stage") == "cancelled" and button(row, "retry").isVisible()
        button(row, "retry").click()
        row = settled(qtbot, panel, install_id, "ready")
        done = installs.get(install_id)
        assert app.site.count("/many.zip") == 1  # the retained archive was extracted, not fetched again
        assert catalog.get_job(done["job_id"])["status"] == "ready"
        game = app.games.get_game(done["game_id"])
        assert Path(game["exe"]).name == "ManyFiles.exe" and Path(game["exe"]).is_relative_to(job_dir)
        assert button(row, "play").isVisible() and not button(row, "retry").isVisible()
    finally:
        close_window(qtbot, win)


def test_extraction_retry_after_a_recoverable_failure(app, qtbot, monkeypatch):
    entry = app.page("tight-free-download", "Tight Free Download", "tight.zip", make_zip({"Tight/Tight.exe": EXE}))
    win, panel = open_descargas(qtbot, app)
    try:
        with monkeypatch.context() as patched:  # a transient "disk full" at the extraction preflight
            patched.setattr(archives, "shutil", FullDisk())
            assert panel.start_install("", entry, title="Tight")
            qtbot.waitUntil(lambda: bool(app.service.list()), timeout=5000)
            install_id = only_record(app.service)["id"]
            row = settled(qtbot, panel, install_id, "failed")
        record = app.service.get(install_id)
        job = app.catalog.get_job(record["job_id"])
        assert record["next_stage"] == "extracting" and "espacio" in record["error"]
        assert job["status"] == "failed" and Path(job["archive_path"]).is_file()
        assert button(row, "retry").isVisible()
        button(row, "retry").click()
        settled(qtbot, panel, install_id, "ready")
        assert app.site.count("/tight.zip") == 1
        assert app.catalog.get_job(record["job_id"])["status"] == "ready"
    finally:
        close_window(qtbot, win)


def test_a_failed_download_without_an_archive_is_never_extracted(app, qtbot, monkeypatch):
    entry = app.page("flaky-free-download", "Flaky Free Download", "flaky.zip",
                     (b"<html>busy</html>", "text/html"))  # the host answers a page, not the file
    extracted: list[dict] = []
    real_extract = CatalogService.extract

    def watched(self, job_id, progress=None, cancel=None):
        job = self.get_job(job_id)
        extracted.append({"job": job_id, "archive": job["archive_path"],
                          "exists": bool(job["archive_path"]) and Path(job["archive_path"]).is_file()})
        return real_extract(self, job_id, progress=progress, cancel=cancel)

    monkeypatch.setattr(CatalogService, "extract", watched)
    win, panel = open_descargas(qtbot, app)
    try:
        assert panel.start_install("", entry, title="Flaky")
        qtbot.waitUntil(lambda: bool(app.service.list()), timeout=5000)
        install_id = only_record(app.service)["id"]
        row = settled(qtbot, panel, install_id, "failed")
        record = app.service.get(install_id)
        assert record["next_stage"] == "downloading" and extracted == []
        assert [job["archive_path"] for job in app.catalog.list_jobs()] == [""]
        assert button(row, "retry").isVisible() and not button(row, "continue").isVisible()

        # Reintentar downloads again: it never hands the archive-less job to the extractor
        app.site.routes["/flaky.zip"] = (make_zip({"Flaky/Flaky.exe": EXE}), "application/zip")
        button(row, "retry").click()
        settled(qtbot, panel, install_id, "ready")
        assert app.site.count("/flaky.zip") == 2
        assert len(extracted) == 1 and extracted[0]["exists"]
        assert extracted[0]["job"] == app.service.get(install_id)["job_id"]
    finally:
        close_window(qtbot, win)


def test_a_failed_extraction_whose_archive_is_gone_downloads_again(app, qtbot, monkeypatch):
    entry = app.page("gone-free-download", "Gone Free Download", "gone.zip", make_zip({"Gone/Gone.exe": EXE}))
    win, panel = open_descargas(qtbot, app)
    try:
        with monkeypatch.context() as patched:
            patched.setattr(archives, "shutil", FullDisk())
            assert panel.start_install("", entry, title="Gone")
            qtbot.waitUntil(lambda: bool(app.service.list()), timeout=5000)
            install_id = only_record(app.service)["id"]
            row = settled(qtbot, panel, install_id, "failed")
        assert app.service.get(install_id)["next_stage"] == "extracting"
        first = app.service.get(install_id)["job_id"]
        Path(app.catalog.get_job(first)["archive_path"]).unlink()  # the user cleaned the download up
        calls: list[str] = []
        real_extract = CatalogService.extract
        monkeypatch.setattr(CatalogService, "extract",
                            lambda self, job_id, progress=None, cancel=None: calls.append(job_id)
                            or real_extract(self, job_id, progress=progress, cancel=cancel))
        button(row, "retry").click()
        settled(qtbot, panel, install_id, "ready")
        assert app.site.count("/gone.zip") == 2
        assert first not in calls and calls == [app.service.get(install_id)["job_id"]]
    finally:
        close_window(qtbot, win)


# --- CAT-R4 on the new path: a crash between publication and the durable ready state ------------


CRASH_CHILD = """
import os, sys
from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.install_pipeline import InstallService
from gamedock.service import GameService

real = catalog_http._is_public
catalog_http._is_public = lambda ip: ip == "127.0.0.1" or real(ip)


class CrashAfterPublication(CatalogService):
    def _update_job(self, job_id, **fields):
        if fields.get("status") == "ready":
            os._exit(23)  # the tree is published; the ready row never lands
        return super()._update_job(job_id, **fields)


catalog = CrashAfterPublication(sys.argv[1])
catalog.allowed_hosts = {"127.0.0.1"}
InstallService(sys.argv[1], GameService(sys.argv[1]), catalog).start("", sys.argv[2], mode="auto", shortcut=False)
"""


def test_a_crash_after_publication_is_recovered_by_reintentar_without_downloading(app, qtbot):
    entry = app.page("phoenix-free-download", "Phoenix Free Download", "phoenix.zip",
                     make_zip({"Phoenix/Phoenix.exe": EXE, "Phoenix/data/pak0.bin": b"p" * 4096}))
    child_env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-c", CRASH_CHILD, str(app.data), entry],
                          env=child_env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 23, done.stderr
    assert app.site.count("/phoenix.zip") == 1

    catalog, installs = reopened(app)
    record = only_record(installs)
    assert record["stage"] == "failed" and record["next_stage"] == "extracting"
    assert "interrumpido" in record["error"].casefold()
    job = catalog.get_job(record["job_id"])
    job_dir = Path(job["archive_path"]).parent
    exe = job_dir / "extracted" / "Phoenix" / "Phoenix.exe"
    assert job["status"] == "failed" and job["extracted_dir"] == "" and exe.is_file()
    inode = exe.stat().st_ino

    win, panel = open_descargas(qtbot, app, catalog, installs)
    try:
        qtbot.waitUntil(lambda: row_for(panel, record["id"]) is not None, timeout=5000)
        row = row_for(panel, record["id"])
        assert row.property("stage") == "failed" and button(row, "retry").isVisible()
        button(row, "retry").click()
        row = settled(qtbot, panel, record["id"], "ready")
        finished = installs.get(record["id"])
        job = catalog.get_job(record["job_id"])
        assert job["status"] == "ready" and job["extracted_dir"] == str(job_dir / "extracted")
        assert exe.stat().st_ino == inode  # the owned published tree was adopted, not re-extracted
        assert Path(job["archive_path"]).is_file() and job["sha256"]
        assert app.site.count("/phoenix.zip") == 1  # nothing downloaded again
        assert app.games.get_game(finished["game_id"])["exe"] == str(exe)
        assert button(row, "play").isVisible()
    finally:
        close_window(qtbot, win)
