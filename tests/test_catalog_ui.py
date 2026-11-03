"""Offscreen Qt tests for the catalog workspace, driven by in-memory fakes.

FakeCatalog follows the frozen CatalogService shapes in docs/catalog-contract.md. Nothing here
touches the network, the real catalog database, the user's library or app state.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QWidget,
)

from gamedock.ui import catalog as catalog_module
from gamedock.ui import catalog_strings, create_window
from gamedock.ui.catalog import CatalogPanel

SOURCE = "https://repack-games.com/"


class FakeError(Exception):
    """Stands in for GameDockError."""


def make_entry(slug: str, *, title: str = "", verified: bool = False) -> dict:
    return {
        "id": slug,
        "url": f"{SOURCE}{slug}/",
        "title": title or slug.replace("-", " ").title(),
        "title_verified": verified,
        "lastmod": "2026-10-30",
        "details_loaded": False,
        "links": [],
    }


def make_job(entry: dict, mirror: str, **extra) -> dict:
    job = {
        "id": str(uuid.uuid4()),
        "entry_id": entry["id"],
        "title": entry["title"],
        "source_url": entry["url"],
        "mirror_url": mirror,
        "status": "downloading",
        "bytes_done": 0,
        "bytes_total": None,
        "archive_path": "",
        "extracted_dir": "",
        "executables": [],
        "game_id": "",
        "sha256": "",
        "error": "",
    }
    job.update(extra)
    return job


class FakeCatalog:
    def __init__(self, entries: list[dict], indexed: int | None = None) -> None:
        self.entries = {e["id"]: e for e in entries}
        self.order = [e["id"] for e in entries]
        self.indexed = len(entries) if indexed is None else indexed
        self.complete = True
        self.jobs: list[dict] = []
        self.calls: list[tuple] = []
        self.details_gates: dict[str, threading.Event] = {}
        self.details_result: dict[str, list[dict]] = {}
        self.details_error: str | None = None
        self.scan_gate: threading.Event | None = None
        self.scan_cancelled = False
        self.download_gate: threading.Event | None = None
        self.download_error: str | None = None
        self.extract_result: list[str] | None = None

    def _call(self, *args) -> None:
        self.calls.append((*args, threading.current_thread() is threading.main_thread()))

    def release_all(self) -> None:
        for gate in (*self.details_gates.values(), self.scan_gate, self.download_gate):
            if gate is not None:
                gate.set()

    def stats(self) -> dict:
        self._call("stats")
        return {"indexed": self.indexed, "last_sync": "2026-11-02T10:00:00",
                "complete": self.complete}

    def sync_index(self, progress=None, cancel=None) -> dict:
        self._call("sync_index")
        total = 7
        for done in range(1, 4):
            if progress:
                progress({"phase": "index", "done": done, "total": total, "message": "sitemap"})
        if self.scan_gate is not None:
            while not self.scan_gate.is_set() and not (cancel and cancel.is_set()):
                time.sleep(0.01)
        if cancel is not None and cancel.is_set():
            self.scan_cancelled = True
            self.complete = False
            return {"indexed": self.indexed, "sitemaps_done": 3, "sitemaps_total": total,
                    "complete": False, "errors": []}
        return {"indexed": self.indexed, "sitemaps_done": total, "sitemaps_total": total,
                "complete": True, "errors": ["post-sitemap5.xml: 503"]}

    def search(self, query: str = "", limit: int = 80, offset: int = 0) -> dict:
        self._call("search", query, limit, offset)
        needle = query.casefold()
        matched = [self.entries[i] for i in self.order
                   if needle in self.entries[i]["title"].casefold()
                   or needle in self.entries[i]["url"].casefold()]
        page = matched[offset:offset + limit]
        following = offset + limit if offset + limit < len(matched) else None
        return {"items": [dict(e) for e in page], "matched": len(matched),
                "indexed": self.indexed, "next_offset": following}

    def get_entry(self, entry_id: str) -> dict:
        self._call("get_entry", entry_id)
        return dict(self.entries[entry_id])

    def details(self, entry_id: str, cancel=None) -> dict:
        self._call("details", entry_id)
        gate = self.details_gates.get(entry_id)
        if gate is not None:
            gate.wait(5)
        if self.details_error:
            raise FakeError(self.details_error)
        entry = dict(self.entries[entry_id])
        entry["title"] = entry["title"].replace(" Free Download Vi1", "").replace(
            " Free Download", "")
        entry["title_verified"] = True
        entry["details_loaded"] = True
        entry["links"] = self.details_result.get(entry_id, [
            {"url": "https://pixeldrain.com/u/abc123", "label": "Pixeldrain",
             "host": "pixeldrain.com", "automatic": True},
            {"url": "https://gofile.io/d/xyz", "label": "Gofile", "host": "gofile.io",
             "automatic": False},
        ])
        self.entries[entry_id] = entry
        return dict(entry)

    def download(self, entry_id: str, link_url: str, progress=None, cancel=None) -> dict:
        self._call("download", entry_id, link_url)
        entry = self.entries[entry_id]
        job = make_job(entry, link_url, bytes_total=2048)
        self.jobs.insert(0, job)
        if progress:
            progress({"phase": "download", "done": 512, "total": 2048, "message": "pixeldrain"})
        if self.download_gate is not None:
            while not self.download_gate.is_set() and not (cancel and cancel.is_set()):
                time.sleep(0.01)
        if cancel is not None and cancel.is_set():
            job.update(status="cancelled", bytes_done=512)
            return dict(job)
        if self.download_error:
            job.update(status="failed", error=self.download_error)
            raise FakeError(self.download_error)
        job.update(status="downloaded", bytes_done=2048, archive_path="/owned/jobs/a/game.zip",
                   sha256="ab" * 32)
        return dict(job)

    def list_jobs(self) -> list[dict]:
        self._call("list_jobs")
        return [dict(j) for j in self.jobs]

    def get_job(self, job_id: str) -> dict:
        self._call("get_job", job_id)
        return dict(next(j for j in self.jobs if j["id"] == job_id))

    def extract(self, job_id: str, progress=None, cancel=None) -> dict:
        self._call("extract", job_id)
        job = next(j for j in self.jobs if j["id"] == job_id)
        if progress:
            progress({"phase": "extract", "done": 3, "total": 3, "message": "entries"})
        exes = self.extract_result or ["/owned/jobs/a/out/Game/Pentacore.exe",
                                       "/owned/jobs/a/out/setup.exe"]
        job.update(status="ready", extracted_dir="/owned/jobs/a/out", executables=exes)
        return dict(job)

    def register(self, job_id: str, exe: str, library) -> dict:
        self._call("register", job_id, exe)
        job = next(j for j in self.jobs if j["id"] == job_id)
        game = library.add_game({"name": job["title"], "exe": exe})
        job.update(status="registered", game_id=game["id"])
        return game


class FakeLibrary:
    def __init__(self, data_dir: Path, games: list[dict] | None = None) -> None:
        self.data_dir = data_dir
        self.games = {g["id"]: g for g in games or []}

    def _game(self, name: str, exe: str) -> dict:
        return {"id": str(uuid.uuid4()), "name": name, "exe": exe,
                "platform": "windows" if exe.endswith(".exe") else "linux",
                "working_dir": str(Path(exe).parent), "args": [], "engine": "generic",
                "fullscreen": False, "renderer": "auto", "runtime_id": "auto", "app_id": "",
                "prefix_path": "/p", "userdata_path": "/u", "writable_game_dir": False,
                "cover_path": "", "status": "new", "last_error": ""}

    def list_games(self) -> list[dict]:
        return [dict(g) for g in self.games.values()]

    def get_game(self, game_id: str) -> dict:
        return dict(self.games[game_id])

    def add_game(self, values: dict) -> dict:
        game = self._game(values["name"], values["exe"])
        self.games[game["id"]] = game
        return dict(game)

    def list_runtimes(self) -> list[dict]:
        return []

    def game_status(self, game_id: str) -> dict:
        return {"game_id": game_id, "status": self.games[game_id]["status"], "pid": None,
                "exit_code": None, "log_path": "", "message": ""}


ENTRIES = [
    make_entry("pentacore-free-download-vi1"),
    make_entry("azure-striker-gunvolt-free-download-vi1"),
    make_entry("children-of-the-sun-rune-free-download"),
    make_entry("red-dead-redemption-2-download-vi512"),
    make_entry("resident-evil-4-remake-free-download-vi512"),
    make_entry("100-percent-orange-juice-free-download"),
]


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog([dict(e) for e in ENTRIES], indexed=81234)


@pytest.fixture
def library(tmp_path: Path) -> FakeLibrary:
    lib = FakeLibrary(tmp_path)
    lib.add_game({"name": "Satisfactory", "exe": "/games/Satisfactory/Factory.exe"})
    return lib


def _settle(qtbot, panel: CatalogPanel, catalog: FakeCatalog) -> None:
    catalog.release_all()
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)


def own(qtbot, widget, catalog: FakeCatalog) -> None:
    """Register for cleanup; settle owned threads first even when the test failed."""

    def settle(target) -> None:
        found = (target if isinstance(target, CatalogPanel)
                 else target.findChild(QWidget, "catalogPanel"))
        if found is not None:
            _settle(qtbot, found, catalog)

    qtbot.addWidget(widget, before_close_func=settle)


@pytest.fixture
def panel(qtbot, catalog, library):
    widget = CatalogPanel(catalog, library)
    own(qtbot, widget, catalog)
    widget.resize(1100, 700)
    widget.show()
    qtbot.waitUntil(lambda: result_list(widget).count() > 0, timeout=3000)
    return widget


@pytest.fixture
def window(qtbot, library, catalog):
    win = create_window(library)
    win.catalog_service_factory = lambda: catalog
    own(qtbot, win, catalog)
    win.show()
    qtbot.waitExposed(win)
    return win


def child(parent, cls, name):
    widget = parent.findChild(cls, name)
    assert widget is not None, f"missing {cls.__name__} {name}"
    return widget


def result_list(parent) -> QListWidget:
    return child(parent, QListWidget, "catalogResultList")


def click(qtbot, widget) -> None:
    assert widget.isEnabled(), f"{widget.objectName()} disabled"
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))


def select_row(listing: QListWidget, prefix: str) -> None:
    for row in range(listing.count()):
        if listing.item(row).text().startswith(prefix):
            listing.setCurrentRow(row)
            return
    raise AssertionError(f"{prefix} not listed: {[listing.item(r).text() for r in range(listing.count())]}")


def status_text(parent) -> str:
    return child(parent, QLabel, "catalogStatusLabel").text()


def open_catalog(qtbot, win) -> CatalogPanel:
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    qtbot.waitUntil(lambda: win.findChild(QWidget, "catalogPanel") is not None, timeout=3000)
    found = win.findChild(QWidget, "catalogPanel")
    qtbot.waitUntil(lambda: result_list(found).count() > 0, timeout=3000)
    return found


# --- strings ---------------------------------------------------------------------------


def test_catalog_strings_are_complete_and_free_of_dashes_and_arrows():
    tables = catalog_strings.STRINGS
    assert set(tables) == {"es", "en"}
    assert set(tables["es"]) == set(tables["en"])
    for table in tables.values():
        for key, text in table.items():
            assert text.strip(), key
            assert "—" not in text and "–" not in text, key
            assert not re.search(r"[←-⇿▶◀]|->|<-", text), key
    assert catalog_strings.CatalogText("en")("nav.catalog") == "Catalog"
    assert catalog_strings.CatalogText("xx")("nav.catalog") == "Catálogo"


# --- navigation ------------------------------------------------------------------------


def test_library_stays_first_and_catalog_is_built_lazily(qtbot, library):
    built = []
    win = create_window(library)
    win.catalog_service_factory = lambda: built.append(1) or FakeCatalog([])
    qtbot.addWidget(win)
    win.show()
    assert child(win, QPushButton, "libraryNavButton").isChecked()
    assert child(win, QListWidget, "gameList").isVisible()
    assert win.findChild(QWidget, "catalogPanel") is None
    assert built == []  # no catalog service and no network at startup
    win.close()


def test_navigation_switches_views_and_hides_library_only_controls(qtbot, window, catalog):
    panel = open_catalog(qtbot, window)
    assert panel.isVisible()
    assert child(window, QPushButton, "catalogNavButton").isChecked()
    for name in ("searchInput", "platformFilter", "addGameButton", "libraryCount"):
        assert not window.findChild(QWidget, name).isVisible(), name
    assert not child(window, QListWidget, "gameList").isVisible()
    visible_inputs = [w for w in window.findChildren(QLineEdit) if w.isVisible()]
    assert visible_inputs == [child(window, QLineEdit, "catalogSearchInput")]

    click(qtbot, child(window, QPushButton, "libraryNavButton"))
    assert child(window, QListWidget, "gameList").isVisible()
    assert child(window, QLineEdit, "searchInput").isVisible()
    assert not panel.isVisible()
    click(qtbot, child(window, QPushButton, "catalogNavButton"))
    assert window.findChildren(QWidget, "catalogPanel") == [panel]  # built once


def test_library_reload_and_polling_keep_the_reader_in_catalog(qtbot, window):
    panel = open_catalog(qtbot, window)
    window.reload()
    window.poll_status_now()
    qtbot.wait(50)
    assert panel.isVisible()
    assert child(window, QPushButton, "catalogNavButton").isChecked()


def test_catalog_unavailable_is_reported_in_place(qtbot, library):
    win = create_window(library)

    def broken():
        raise FakeError("catálogo no instalado")

    win.catalog_service_factory = broken
    qtbot.addWidget(win)
    win.show()
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    error = child(win, QLabel, "catalogUnavailableLabel")
    assert error.isVisible() and "catálogo no instalado" in error.text()
    click(qtbot, child(win, QPushButton, "libraryNavButton"))
    assert child(win, QListWidget, "gameList").isVisible()
    win.close()


# --- list and details ------------------------------------------------------------------


def test_status_line_uses_returned_counts_and_source_host(panel, catalog):
    text = status_text(panel)
    assert "repack-games.com" in text
    assert "81.234" in text
    assert "96" not in text
    listing = result_list(panel)
    assert listing.count() == 6
    first = listing.item(0)
    assert first.text().startswith("Pentacore Free Download Vi1")
    assert "Solo índice" in first.text()
    assert all(not call[-1] for call in catalog.calls)  # every backend call off the GUI thread


def test_search_is_cached_server_side_and_paginates(qtbot, catalog, library):
    entries = [make_entry(f"game-{n:03d}-free-download") for n in range(85)]
    big = FakeCatalog(entries, indexed=85)
    widget = CatalogPanel(big, library)
    own(qtbot, widget, big)
    widget.show()
    listing = result_list(widget)
    qtbot.waitUntil(lambda: listing.count() == 80, timeout=3000)
    more = child(widget, QPushButton, "catalogMoreButton")
    assert more.isVisible() and more.isEnabled()
    click(qtbot, more)
    qtbot.waitUntil(lambda: listing.count() == 85, timeout=3000)
    assert not more.isVisible()
    assert ("search", "", 80, 80, False) in big.calls

    search = child(widget, QLineEdit, "catalogSearchInput")
    search.setText("game-04")
    qtbot.waitUntil(lambda: listing.count() == 10, timeout=3000)
    assert "10" in status_text(widget)
    search.setText("zzz")
    qtbot.waitUntil(lambda: listing.count() == 0, timeout=3000)
    assert child(widget, QLabel, "catalogEmptyLabel").isVisible()
    _settle(qtbot, widget, big)


def test_selecting_loads_details_and_offers_download_or_manual_link(qtbot, panel, catalog):
    listing = result_list(panel)
    download = child(panel, QPushButton, "catalogDownloadButton")
    open_link = child(panel, QPushButton, "catalogOpenLinkButton")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    assert not download.isEnabled() and not open_link.isEnabled()
    select_row(listing, "Pentacore")
    title = child(panel, QLabel, "catalogTitleLabel")
    qtbot.waitUntil(lambda: title.text() == "Pentacore", timeout=3000)
    assert ("details", "pentacore-free-download-vi1", False) in catalog.calls
    assert mirrors.count() == 2
    assert "Pixeldrain" in mirrors.itemText(0)
    assert listing.currentItem().text().startswith("Pentacore\n")
    mirrors.setCurrentIndex(0)
    assert download.isEnabled() and not open_link.isEnabled()
    mirrors.setCurrentIndex(1)
    assert not download.isEnabled() and open_link.isEnabled()


def test_open_link_happens_only_on_explicit_click(qtbot, panel, monkeypatch):
    opened = []
    monkeypatch.setattr(catalog_module.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()) or True)
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    assert opened == []
    mirrors.setCurrentIndex(1)
    click(qtbot, child(panel, QPushButton, "catalogOpenLinkButton"))
    assert opened == ["https://gofile.io/d/xyz"]


def test_stale_details_never_replace_the_current_selection(qtbot, panel, catalog):
    slow = threading.Event()
    catalog.details_gates["pentacore-free-download-vi1"] = slow
    listing = result_list(panel)
    select_row(listing, "Pentacore")
    select_row(listing, "Azure")
    title = child(panel, QLabel, "catalogTitleLabel")
    qtbot.waitUntil(lambda: title.text() == "Azure Striker Gunvolt", timeout=3000)
    slow.set()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert title.text() == "Azure Striker Gunvolt"
    assert child(panel, QComboBox, "catalogMirrorCombo").count() == 2


def test_details_error_is_visible_and_retry_works(qtbot, panel, catalog):
    catalog.details_error = "404 en la fuente"
    select_row(result_list(panel), "Pentacore")
    message = child(panel, QLabel, "catalogMessage")
    qtbot.waitUntil(lambda: "404 en la fuente" in message.text(), timeout=3000)
    assert message.property("tone") == "error"
    catalog.details_error = None
    click(qtbot, child(panel, QPushButton, "catalogRetryButton"))
    qtbot.waitUntil(lambda: child(panel, QComboBox, "catalogMirrorCombo").count() == 2,
                    timeout=3000)


# --- scan ------------------------------------------------------------------------------


def test_scan_reports_progress_and_cancels(qtbot, panel, catalog):
    catalog.scan_gate = threading.Event()
    scan = child(panel, QPushButton, "catalogScanButton")
    bar = child(panel, QProgressBar, "catalogProgressBar")
    click(qtbot, scan)
    qtbot.waitUntil(lambda: bar.isVisible() and bar.value() == 3 and bar.maximum() == 7,
                    timeout=3000)
    assert "3 de 7" in status_text(panel)
    assert panel.is_busy()
    click(qtbot, scan)  # the same control stops the scan
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert catalog.scan_cancelled
    assert "parcial" in status_text(panel).lower()
    assert scan.text() == "Escanear" and scan.isEnabled()


def test_completed_scan_shows_source_errors_and_refreshes(qtbot, panel, catalog):
    click(qtbot, child(panel, QPushButton, "catalogScanButton"))
    message = child(panel, QLabel, "catalogMessage")
    qtbot.waitUntil(lambda: "post-sitemap5.xml" in message.text(), timeout=3000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert sum(1 for c in catalog.calls if c[0] == "stats") >= 2


# --- downloads -------------------------------------------------------------------------


def _ready_details(qtbot, panel) -> None:
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    mirrors.setCurrentIndex(0)


def test_download_shows_real_bytes_and_cancel_works_while_busy(qtbot, panel, catalog):
    catalog.download_gate = threading.Event()
    _ready_details(qtbot, panel)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 1 and "512 B" in jobs.item(0).text(), timeout=3000)
    assert "2,0 KB" in jobs.item(0).text()
    assert not child(panel, QPushButton, "catalogDownloadButton").isEnabled()  # no duplicate
    # Another selection is busy loading too; Cancel still acts.
    catalog.details_gates["azure-striker-gunvolt-free-download-vi1"] = threading.Event()
    select_row(result_list(panel), "Azure")
    # The live transfer is announced in the catalog; its controls live in Descargas.
    click(qtbot, child(panel, QPushButton, "catalogShowDownloadsButton"))
    jobs.setCurrentRow(0)
    cancel = child(panel, QPushButton, "downloadCancelButton")
    click(qtbot, cancel)
    qtbot.waitUntil(lambda: jobs.count() == 1 and "Cancelado" in jobs.item(0).text(),
                    timeout=3000)
    assert not cancel.isEnabled()
    assert not child(panel, QPushButton, "downloadExtractButton").isEnabled()


def test_download_failure_is_shown_and_controls_recover(qtbot, panel, catalog):
    catalog.download_error = "El host devolvió HTML, no un archivo"
    _ready_details(qtbot, panel)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    message = child(panel, QLabel, "catalogMessage")
    qtbot.waitUntil(lambda: "devolvió HTML" in message.text(), timeout=3000)
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 1 and "Error" in jobs.item(0).text(), timeout=3000)
    qtbot.waitUntil(lambda: child(panel, QPushButton, "catalogDownloadButton").isEnabled(),
                    timeout=3000)


def test_download_extract_and_installer_notice(qtbot, panel, catalog):
    _ready_details(qtbot, panel)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 1 and "Descargado" in jobs.item(0).text(),
                    timeout=3000)
    panel.show_downloads()
    jobs.setCurrentRow(0)
    extract = child(panel, QPushButton, "downloadExtractButton")
    register = child(panel, QPushButton, "downloadRegisterButton")
    assert not register.isEnabled()
    click(qtbot, extract)
    exes = child(panel, QComboBox, "downloadExeCombo")
    qtbot.waitUntil(lambda: exes.count() == 2, timeout=3000)
    assert "Listo" in jobs.item(0).text()
    assert exes.itemData(0) == "/owned/jobs/a/out/Game/Pentacore.exe"
    notice = child(panel, QLabel, "downloadInstallerNotice")
    exes.setCurrentIndex(0)
    assert not notice.isVisible()
    assert register.isEnabled()
    exes.setCurrentIndex(1)
    assert notice.isVisible() and "instalador" in notice.text().lower()
    assert "compatible" not in notice.text().lower()
    assert ("extract", catalog.jobs[0]["id"], False) in catalog.calls


def test_persisted_jobs_load_with_truthful_states(qtbot, catalog, library):
    entry = catalog.entries["pentacore-free-download-vi1"]
    catalog.jobs = [
        make_job(entry, "https://pixeldrain.com/u/a", status="failed", error="404"),
        make_job(entry, "https://pixeldrain.com/u/b", status="registered", game_id="g1",
                 executables=["/owned/x/Game.exe"], bytes_done=10, bytes_total=10),
    ]
    widget = CatalogPanel(catalog, library)
    own(qtbot, widget, catalog)
    widget.show()
    jobs = child(widget, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 2, timeout=3000)
    assert "Error" in jobs.item(0).text()
    assert "En biblioteca" in jobs.item(1).text()
    jobs.setCurrentRow(0)
    assert not child(widget, QPushButton, "downloadCancelButton").isEnabled()
    assert not child(widget, QPushButton, "downloadExtractButton").isEnabled()
    _settle(qtbot, widget, catalog)


def test_register_emits_game_added_and_library_selects_it(qtbot, window, catalog, library):
    entry = catalog.entries["pentacore-free-download-vi1"]
    catalog.jobs = [make_job(entry, "https://pixeldrain.com/u/a", status="ready",
                             extracted_dir="/owned/out", bytes_done=9, bytes_total=9,
                             executables=["/owned/out/Pentacore.exe"])]
    panel = open_catalog(qtbot, window)
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 1, timeout=3000)
    click(qtbot, child(window, QPushButton, "downloadsNavButton"))
    assert jobs.isVisible()
    jobs.setCurrentRow(0)
    added = []
    panel.game_added.connect(added.append)
    click(qtbot, child(panel, QPushButton, "downloadRegisterButton"))
    qtbot.waitUntil(lambda: len(added) == 1, timeout=3000)
    assert added[0] in library.games
    game_list = child(window, QListWidget, "gameList")
    qtbot.waitUntil(lambda: game_list.isVisible(), timeout=3000)
    assert game_list.currentItem().text().startswith("Pentacore Free Download Vi1")
    assert child(window, QPushButton, "libraryNavButton").isChecked()
    assert ("register", catalog.jobs[0]["id"], "/owned/out/Pentacore.exe", False) in catalog.calls
    assert library.games[added[0]]["status"] == "new"  # nothing was prepared or run


# --- shutdown --------------------------------------------------------------------------


def test_window_close_cancels_catalog_work_and_waits_for_threads(qtbot, library, catalog):
    win = create_window(library)
    win.catalog_service_factory = lambda: catalog
    own(qtbot, win, catalog)
    win.show()
    panel = open_catalog(qtbot, win)
    catalog.scan_gate = threading.Event()  # never released: only cancel ends it
    click(qtbot, child(panel, QPushButton, "catalogScanButton"))
    qtbot.waitUntil(panel.is_busy, timeout=3000)
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=5000)
    assert catalog.scan_cancelled
    assert not panel.is_busy()


def test_cancel_all_sets_every_owned_operation(qtbot, panel, catalog):
    catalog.scan_gate = threading.Event()
    catalog.download_gate = threading.Event()
    _ready_details(qtbot, panel)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    click(qtbot, child(panel, QPushButton, "catalogScanButton"))
    qtbot.waitUntil(lambda: bool(catalog.jobs) and panel.is_busy(), timeout=3000)
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert catalog.scan_cancelled
    assert catalog.jobs[0]["status"] == "cancelled"
