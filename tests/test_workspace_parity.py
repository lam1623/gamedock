# ruff: noqa: F811  (the harness fixture imported from test_redesign_ui is used as an argument)
"""Workspace and Descargas tests for the invariants the old page-level catalog panel pinned (#9).

Each test names the removed panel's test it replaces. Built on the contract fakes of
``tests/fakes_redesign.py`` through the ``harness`` of ``test_redesign_ui``: offscreen Qt, no
network, no real game, installer or user data.
"""

from __future__ import annotations

import threading
import time

import pytest
from fakes_redesign import FakeCatalog, FakeGameService
from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget, QPushButton, QWidget
from test_redesign_ui import (  # noqa: F401  (harness is a fixture)
    SIZES,
    assert_inside_and_apart,
    child,
    harness,
    install_rows,
    open_catalog,
    settle,
)

from gamedock.errors import GameDockError
from gamedock.ui import catalog_strings
from gamedock.ui.window import MainWindow


def gate_art(catalog, gate: threading.Event, cancelled: list | None = None) -> list[str]:
    """Hold every ``game_art`` call until ``gate`` is set or its cancel event is."""
    asked: list[str] = []
    original = catalog.game_art

    def game_art(key, *, hero=False, screenshots=False, cancel=None):
        asked.append(key)
        while not gate.is_set():
            if cancel is not None and cancel.is_set():
                if cancelled is not None:
                    cancelled.append(key)
                raise GameDockError("Cancelado")
            time.sleep(0.005)
        return original(key, hero=hero, screenshots=screenshots, cancel=cancel)

    catalog.game_art = game_art
    return asked


# --- strings and navigation ------------------------------------------------------------


def test_catalog_text_speaks_english_and_falls_back_to_spanish():
    # was test_catalog_ui::test_catalog_strings_are_complete_and_free_of_dashes_and_arrows (lookup half)
    assert catalog_strings.CatalogText("en")("nav.catalog") == "Catalog"
    assert catalog_strings.CatalogText("xx")("nav.catalog") == "Catálogo"


def test_library_opens_first_and_the_catalog_is_built_only_when_opened(qtbot, tmp_path):
    # was test_catalog_ui::test_library_stays_first_and_catalog_is_built_lazily and
    # test_visual_ui::test_no_artwork_before_catalog_opens
    built: list[FakeCatalog] = []

    def factory():
        built.append(FakeCatalog(tmp_path / "cat", count=4))
        return built[-1]

    win = MainWindow(FakeGameService(tmp_path / "lib", games=2))
    win.catalog_service_factory = factory
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(100)
    assert child(win, QPushButton, "libraryNavButton").isChecked()
    assert win.views.currentWidget() is win.pages and child(win, QListWidget, "gameList").isVisible()
    assert built == [] and win.catalog_panel is None  # no catalog service, no art, no network
    child(win, QPushButton, "catalogNavButton").click()
    assert len(built) == 1 and win.catalog_panel is not None
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=5000)


def test_catalog_hides_library_controls_and_the_workspace_is_built_once(harness, qtbot):
    # was test_catalog_ui::test_navigation_switches_views_and_hides_library_only_controls
    h = harness()
    win = h.window
    panel = open_catalog(qtbot, h)
    for name in ("searchInput", "libraryFilter", "addGameButton", "libraryCount", "gameList"):
        assert not child(win, QWidget, name).isVisible(), name
    visible_inputs = [w for w in win.findChildren(QLineEdit) if w.isVisible()]
    assert visible_inputs == [child(win, QLineEdit, "catalogSearchInput")]
    child(win, QPushButton, "libraryNavButton").click()
    assert child(win, QListWidget, "gameList").isVisible() and not panel.isVisible()
    child(win, QPushButton, "catalogNavButton").click()
    assert win.findChildren(QWidget, "catalogWorkspace") == [panel]


def test_accessible_navigation_reaches_descargas_and_back_without_a_click(harness, qtbot):
    # was test_visual_ui::test_downloads_destination_shows_the_same_catalog_panel
    h = harness()
    win = h.window
    child(win, QPushButton, "downloadsNavButton").setChecked(True)
    panel = win.catalog_panel
    assert panel is not None and panel.downloads_shown() and panel.downloads.isVisible()
    assert child(win, QLabel, "viewTitle").text() == "Descargas"
    child(win, QPushButton, "catalogNavButton").click()
    assert child(panel, QLineEdit, "catalogSearchInput").isVisible()
    assert win.findChildren(QWidget, "catalogWorkspace") == [panel]
    child(win, QPushButton, "libraryNavButton").setChecked(True)
    assert child(win, QListWidget, "gameList").isVisible()


def test_library_reload_and_polling_keep_the_reader_in_the_catalog(harness, qtbot):
    # was test_catalog_ui::test_library_reload_and_polling_keep_the_reader_in_catalog
    h = harness()
    win = h.window
    panel = open_catalog(qtbot, h)
    win.reload()
    win.poll_status_now()
    qtbot.wait(50)
    assert win.views.currentWidget() is win.catalog_page and panel.isVisible()
    assert child(win, QPushButton, "catalogNavButton").isChecked()
    panel.show_game("game1")
    win.reload()
    win.poll_status_now()
    qtbot.wait(50)
    assert panel.game_page_shown() and panel.game_page.key() == "game1"


def test_catalog_unavailable_is_reported_in_place(qtbot, tmp_path):
    # was test_catalog_ui::test_catalog_unavailable_is_reported_in_place (window-level, unchanged)
    win = MainWindow(FakeGameService(tmp_path / "lib", games=1))

    def broken():
        raise GameDockError("catálogo no instalado")

    win.catalog_service_factory = broken
    qtbot.addWidget(win)
    win.show()
    child(win, QPushButton, "catalogNavButton").click()
    error = child(win, QLabel, "catalogUnavailableLabel")
    assert error.isVisible() and "catálogo no instalado" in error.text()
    assert win.catalog_panel is None
    child(win, QPushButton, "libraryNavButton").click()
    assert child(win, QListWidget, "gameList").isVisible()
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=5000)


def test_a_catalog_without_the_grouped_api_is_reported_in_place(qtbot, tmp_path):
    # replaces test_redesign_ui::test_legacy_catalog_service_keeps_the_page_level_panel: the
    # page-level fallback is gone, so a catalog without search_games is not supported
    class PageCatalog:  # the pre-redesign surface only
        def stats(self):
            return {"indexed": 0, "last_sync": "", "complete": False}

        def search(self, query="", limit=80, offset=0):
            return {"items": [], "matched": 0, "indexed": 0, "next_offset": None}

    win = MainWindow(FakeGameService(tmp_path / "lib", games=1))
    win.catalog_service_factory = PageCatalog
    qtbot.addWidget(win)
    win.show()
    child(win, QPushButton, "catalogNavButton").click()
    error = child(win, QLabel, "catalogUnavailableLabel")
    assert error.isVisible() and "search_games" in error.text()
    assert win.catalog_panel is None
    child(win, QPushButton, "downloadsNavButton").click()  # Descargas lives in the workspace
    assert error.isVisible() and win.catalog_panel is None
    child(win, QPushButton, "libraryNavButton").click()
    assert child(win, QListWidget, "gameList").isVisible()
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=5000)


# --- grid, game page and refresh -------------------------------------------------------


def test_workspace_backend_calls_run_off_the_gui_thread(harness, qtbot):
    # was test_catalog_ui::test_status_line_uses_returned_counts_and_source_host (thread half)
    h = harness(catalog_count=30)
    calls: list[tuple[str, bool]] = []
    for name in ("search_games", "get_game", "game_details", "game_art", "index_age"):
        original = getattr(h.catalog, name)

        def wrapped(*args, _name=name, _original=original, **kwargs):
            calls.append((_name, threading.current_thread() is threading.main_thread()))
            return _original(*args, **kwargs)

        setattr(h.catalog, name, wrapped)
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    qtbot.waitUntil(lambda: {"search_games", "get_game", "game_details", "game_art"}
                    <= {name for name, _ in calls}, timeout=3000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert calls and not [name for name, on_gui in calls if on_gui]


def test_a_late_game_page_never_replaces_the_one_the_reader_opened(harness, qtbot):
    # was test_catalog_ui::test_stale_details_never_replace_the_current_selection and
    # test_visual_ui::test_stale_gallery_never_replaces_the_current_selection
    h = harness(catalog_count=6)
    slow = threading.Event()
    details, art = h.catalog.game_details, h.catalog.game_art

    def game_details(key, entry_id=None, *, cancel=None):
        if key == "game1":
            slow.wait(5)
        return details(key, entry_id, cancel=cancel)

    def game_art(key, *, hero=False, screenshots=False, cancel=None):
        if key == "game1":
            slow.wait(5)
        return art(key, hero=hero, screenshots=screenshots, cancel=cancel)

    h.catalog.game_details, h.catalog.game_art = game_details, game_art
    panel = open_catalog(qtbot, h)
    page = panel.game_page
    panel.show_game("game1")
    qtbot.waitUntil(lambda: ("details", "game1", None) in h.catalog.calls or panel._runner.any_busy("details:game1"),
                    timeout=3000)
    panel.show_game("game2")
    second = h.catalog.get_game("game2")
    qtbot.waitUntil(lambda: page.title.text() == second["title"] and page.hero.property("heroSource")
                    == second["hero_path"] and bool(page.version().get("links")), timeout=3000)
    slow.set()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
    settle()
    assert page.key() == "game2" and page.title.text() == second["title"]
    assert page.hero.property("heroSource") == second["hero_path"]
    assert [r.findChild(QLabel, "versionLabel").text() for r in page.findChildren(QPushButton, "versionRow")] \
        == [v["label"] for v in second["versions"]]


def test_a_game_page_error_is_shown_on_the_page(harness, qtbot):
    # was test_catalog_ui::test_details_error_is_visible_and_retry_works (the error half)
    h = harness(catalog_count=6)

    def broken(key, entry_id=None, *, cancel=None):
        raise GameDockError("404 en la fuente")

    h.catalog.game_details = broken
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    status = child(panel.game_page, QLabel, "catalogGameStatus")
    qtbot.waitUntil(lambda: status.isVisible() and "404 en la fuente" in status.text(), timeout=3000)


def test_a_page_art_failure_keeps_the_source_and_instalar(harness, qtbot):
    # was test_visual_ui::test_selected_image_failure_keeps_mirrors_and_download
    h = harness(games=0, catalog_count=6)

    def broken(key, *, hero=False, screenshots=False, cancel=None):
        raise GameDockError("imagen rota")

    h.catalog.game_art = broken
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    page = panel.game_page
    install = child(page, QPushButton, "catalogInstallButton")
    qtbot.waitUntil(lambda: bool(page.version().get("links")) and install.isVisible(), timeout=3000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert install.isEnabled() and child(page, QLabel, "catalogSourceLine").text() == "Pixeldrain, automática"
    status = child(page, QLabel, "catalogGameStatus")
    assert "imagen rota" not in status.text()


def test_a_new_search_drops_late_card_art(harness, qtbot):
    # was test_visual_ui::test_new_search_drops_stale_card_art
    h = harness(catalog_count=30, size=(1100, 740))
    gate = threading.Event()
    asked = gate_art(h.catalog, gate)
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: bool(panel.art_running()), timeout=3000)
    pending = set(panel.art_running())
    cinder = h.catalog.get_game("game1")
    qtbot.keyClicks(child(panel, QWidget, "catalogSearchInput"), "cinder")
    qtbot.waitUntil(lambda: panel.grid.count() == 1, timeout=3000)
    gate.set()
    qtbot.waitUntil(lambda: not panel.art_running() and not panel.is_busy(), timeout=5000)
    settle()
    from gamedock.ui import covers

    assert pending and pending <= set(asked) and "game1" not in pending
    assert [panel.grid.item(r).data(covers.KEY_ROLE) for r in range(panel.grid.count())] == ["game1"]
    assert panel._cards["game1"]["cover_path"] == cinder["cover_path"]


def gated_refresh(h, gate: threading.Event) -> list[str]:
    """A refresh that reports 3 of 7 sitemaps, waits for ``gate``, then ends with one source error."""
    searches: list[str] = []
    search_games = h.catalog.search_games

    def counted(query="", **kwargs):
        searches.append(query)
        return search_games(query, **kwargs)

    def sync_index(progress=None, cancel=None, *, incremental=False):
        h.catalog.calls.append(("sync", incremental))
        progress({"phase": "index", "done": 3, "total": 7, "message": "sitemap"})
        while not gate.is_set() and not (cancel is not None and cancel.is_set()):
            time.sleep(0.005)
        return {"indexed": 6, "sitemaps_done": 7, "sitemaps_total": 7, "complete": True,
                "errors": ["post-sitemap5.xml: 503"], "changed_sitemaps": 1}

    h.catalog.search_games, h.catalog.sync_index = counted, sync_index
    return searches


def test_refresh_shows_progress_then_searches_again(harness, qtbot):
    # was test_catalog_ui::test_scan_reports_progress_and_cancels (progress half) and
    # test_completed_scan_shows_source_errors_and_refreshes (refresh half)
    h = harness(catalog_count=6)
    gate = threading.Event()
    searches = gated_refresh(h, gate)
    panel = open_catalog(qtbot, h)
    before = len(searches)
    refresh = child(panel, QPushButton, "catalogRefreshButton")
    bar = child(panel, QWidget, "catalogSyncBar")
    refresh.click()
    qtbot.waitUntil(lambda: bar.isVisible() and bar.value() == 3 and bar.maximum() == 7, timeout=3000)
    assert not refresh.isEnabled() and ("sync", True) in h.catalog.calls
    gate.set()
    qtbot.waitUntil(lambda: len(searches) > before and not panel.is_busy(), timeout=3000)
    assert not bar.isVisible() and refresh.isEnabled()


@pytest.mark.xfail(strict=True, reason=(
    "#9 finding: the search a refresh starts hides the source-error message at once "
    "(CatalogWorkspace._on_results calls message.hide()); the fix is in ui/catalog_games.py, "
    "outside this child's files: requested in docs/redesign-legacy-handoff.md"))
def test_refresh_source_errors_stay_visible_after_the_new_search(harness, qtbot):
    # was test_catalog_ui::test_completed_scan_shows_source_errors_and_refreshes (errors half)
    h = harness(catalog_count=6)
    gate = threading.Event()
    gate.set()
    searches = gated_refresh(h, gate)
    panel = open_catalog(qtbot, h)
    before = len(searches)
    child(panel, QPushButton, "catalogRefreshButton").click()
    qtbot.waitUntil(lambda: ("sync", True) in h.catalog.calls and len(searches) > before
                    and not panel.is_busy(), timeout=3000)
    settle()
    message = child(panel, QWidget, "catalogMessage")
    assert message.isVisible() and "post-sitemap5.xml" in message.text()


# --- Descargas -------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_descargas_controls_fit_at_target_sizes(harness, qtbot, size):
    # was test_visual_ui::test_downloads_controls_fit_at_target_sizes
    h = harness(games=0, catalog_count=3, scenario="fail", size=size)
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    h.window.show_downloads()
    settle()
    row = install_rows(panel)[0]
    assert row.property("stage") == "failed"
    assert_inside_and_apart(h.window, [
        child(row, QWidget, "installTitle"), child(row, QWidget, "installStage"),
        child(row, QPushButton, "installRetryButton"), child(row, QPushButton, "installRepairButton"),
        child(row, QPushButton, "installDismissButton")])


def test_pending_art_never_blocks_cancel_or_reintentar(harness, qtbot):
    # was test_visual_ui::test_photo_work_never_blocks_cancel_or_extraction_retry
    h = harness(games=0, catalog_count=30, size=(1100, 740), step_delay=0.15)
    gate = threading.Event()  # art only ends when it is cancelled
    gate_art(h.catalog, gate)
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: bool(panel.art_running()), timeout=3000)
    def row():  # looked up each time: the provisional row is re-keyed by the first snapshot
        rows = install_rows(panel)
        return rows[0] if len(rows) == 1 else None

    try:
        h.window.show_downloads()
        qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)  # persisted installs read
        panel.start_install("game1", "e1-0", title="Cinder Valley")
        qtbot.waitUntil(lambda: row() is not None and row().property("stage") not in ("", "queued")
                        and child(row(), QPushButton, "installCancelButton").isVisible(), timeout=3000)
        child(row(), QPushButton, "installCancelButton").click()
        qtbot.waitUntil(lambda: row() is not None and row().property("stage") == "cancelled"
                        and child(row(), QPushButton, "installRetryButton").isVisible(), timeout=3000)
        assert panel.art_running()  # the photos are still pending; the transfer already settled
        child(row(), QPushButton, "installRetryButton").click()
        qtbot.waitUntil(lambda: row() is not None and row().property("stage") == "ready", timeout=5000)
        assert panel.art_running()
    finally:
        gate.set()


def test_close_is_prompt_while_art_is_in_flight(harness, qtbot):
    # was test_visual_ui::test_close_is_prompt_while_artwork_is_in_flight
    h = harness(catalog_count=30, size=(1100, 740))
    gate, cancelled = threading.Event(), []
    gate_art(h.catalog, gate, cancelled)  # never released: only cancellation ends image work
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: bool(panel.art_running()), timeout=3000)
    started = time.monotonic()
    h.window.close()
    qtbot.waitUntil(lambda: not h.window.isVisible(), timeout=3000)
    assert time.monotonic() - started < 2.0
    assert cancelled and not panel.is_busy()
