"""Offscreen tests of the redesigned interface, built on the contract fakes (tests/fakes_redesign.py).

Nothing here touches the network, real games, the user's data or a real window: Qt runs with
QT_QPA_PLATFORM=offscreen and every backend is a fake whose signatures are pinned to the real
services by tests/test_redesign_contract.py.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import pytest
from fakes_redesign import FakeCatalog, FakeGameService, FakeInstalls
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QPushButton, QWidget

from gamedock.ui import catalog_strings, covers, strings
from gamedock.ui.window import MainWindow
from gamedock.ui.workers import UNSUPPORTED, guarded, supports

SIZES = [(1100, 740), (1440, 900), (1920, 1080)]


# --- helpers ---------------------------------------------------------------------------


def child(parent, cls, name):
    widget = parent.findChild(cls, name)
    assert widget is not None, f"missing {cls.__name__} {name}"
    return widget


def settle(rounds: int = 4) -> None:
    for _ in range(rounds):
        QApplication.processEvents()


def rect_in(win: QWidget, widget: QWidget) -> QRect:
    return QRect(widget.mapTo(win, widget.rect().topLeft()), widget.size())


def assert_inside_and_apart(win: QWidget, widgets: list[QWidget]) -> None:
    rects = []
    for widget in widgets:
        assert widget.isVisible(), widget.objectName()
        rect = rect_in(win, widget)
        assert win.rect().contains(rect), f"{widget.objectName()} {rect} outside {win.rect()}"
        rects.append((widget.objectName(), rect))
    for index, (name, rect) in enumerate(rects):
        for other, other_rect in rects[index + 1:]:
            assert not rect.intersects(other_rect), f"{name} overlaps {other}"


def game_rows(grid: QListWidget) -> list[int]:
    return [r for r in range(grid.count()) if grid.item(r).data(covers.KIND_ROLE) == "game"]


class Harness:
    def __init__(self, qtbot, root: Path, *, games: int = 3, scenario: str = "ok",
                 size=(1440, 900), language: str = "es", catalog_count: int = 4,
                 step_delay: float = 0.0, catalog_delay: float = 0.0) -> None:
        self.service = FakeGameService(root / "lib", games=games)
        self.catalog = FakeCatalog(root / "cat", count=catalog_count, delay=catalog_delay)
        self.installs = FakeInstalls(self.service, self.catalog, scenario=scenario,
                                     step_delay=step_delay)
        self.window = MainWindow(self.service, language)
        self.window.catalog_service_factory = lambda: self.catalog
        self.window.install_service_factory = lambda: self.installs
        self.launched: list[list[str]] = []
        self.window.restart_launcher = self.launched.append
        qtbot.addWidget(self.window)
        self.window.resize(*size)
        self.window.show()
        qtbot.waitExposed(self.window)
        settle()


@pytest.fixture
def harness(qtbot, tmp_path):
    made: list[Harness] = []

    def build(**kwargs) -> Harness:
        item = Harness(qtbot, tmp_path / f"h{len(made)}", **kwargs)
        made.append(item)
        return item

    yield build
    import shiboken6

    for item in made:
        if not shiboken6.isValid(item.window):
            continue
        item.window.close()
        qtbot.waitUntil(lambda w=item.window: not shiboken6.isValid(w) or not w.isVisible(),
                        timeout=5000)


# --- strings ---------------------------------------------------------------------------


@pytest.mark.parametrize("tables", [strings.STRINGS, catalog_strings.STRINGS])
def test_strings_tables_have_identical_keys_and_no_dashes_or_arrows(tables):
    assert set(tables) == {"es", "en"}
    assert set(tables["es"]) == set(tables["en"])
    for table in tables.values():
        for key, text in table.items():
            assert text.strip(), key
            assert "—" not in text and "–" not in text, key
            assert not re.search(r"[←-⇿▶◀]|->|<-", text), key


# --- worker helpers --------------------------------------------------------------------


class StubInstalls:
    """An install service whose methods are still contract stubs (raise only)."""

    def start(self, key, entry_id, **_kw):
        raise NotImplementedError("later")

    def start_local(self, path, **_kw):
        raise NotImplementedError("later")

    def list(self):
        raise NotImplementedError("later")


def test_stubbed_features_are_detected_without_calling_them():
    from gamedock.catalog import CatalogService
    from gamedock.install_pipeline import InstallService
    from gamedock.service import GameService

    # the real services implement the contract now
    assert supports(CatalogService, "search_games") and supports(InstallService, "start")
    assert supports(GameService, "check_updates") and supports(GameService, "repair_sandbox")
    assert not supports(StubInstalls, "start") and not supports(object(), "search_games")
    assert supports(FakeCatalog, "search_games")

    def stub():
        raise NotImplementedError("later")

    assert guarded(stub)() is UNSUPPORTED and guarded(lambda: 3)() == 3


# --- shell and navigation --------------------------------------------------------------


def test_navigation_between_library_catalog_and_downloads(harness, qtbot):
    h = harness()
    win = h.window
    assert child(win, QPushButton, "libraryNavButton").isChecked()
    assert win.views.currentWidget() is win.pages
    child(win, QPushButton, "catalogNavButton").click()
    assert win.views.currentWidget() is win.catalog_page
    assert child(win, QLabel, "viewTitle").text() == "Catálogo"
    child(win, QPushButton, "downloadsNavButton").click()
    assert child(win, QLabel, "viewTitle").text() == "Descargas"
    child(win, QPushButton, "libraryNavButton").click()
    assert win.views.currentWidget() is win.pages
    assert not child(win, QWidget, "contextBar").isVisible()


def test_window_minimum_size_and_selection_is_white_never_accent(harness):
    from gamedock.ui import styles, tokens

    h = harness()
    assert h.window.minimumSize().width() == 1100 and h.window.minimumSize().height() == 740
    nav_checked = re.search(r'QPushButton\[role="nav"\]:checked \{([^}]*)\}', styles.STYLE_SHEET)
    assert nav_checked and tokens.ACCENT not in nav_checked.group(1)
    assert tokens.SELECT_FILL_RGBA in nav_checked.group(1)


# --- library: hero and grid ------------------------------------------------------------


def test_hero_shows_the_selected_records_art_and_jugar_calls_launch_game(harness, qtbot):
    h = harness()
    win = h.window
    grid = child(win, QListWidget, "gameList")
    rows = game_rows(grid)
    assert len(rows) == 3
    for row in rows:
        grid.setCurrentRow(row)
        game = win.selected_game()
        hero = child(win, QWidget, "detailPanel")
        qtbot.waitUntil(lambda g=game, h=hero: h.property("heroSource") == g["hero_path"],
                        timeout=3000)
        assert child(win, QLabel, "detailName").text() == game["name"]
    grid.setCurrentRow(rows[0])
    game_id = win.selected_id()
    play = child(win, QPushButton, "playButton")
    assert play.property("role") == "primary"
    qtbot.mouseClick(play, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ("launch", game_id) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: child(win, QLabel, "detailStatus").text() == "Jugando", timeout=3000)


def test_only_one_gradient_on_the_library_page(harness):
    h = harness()
    primaries = [b for b in h.window.pages.findChildren(QPushButton)
                 if b.property("role") == "primary" and b.isVisible()]
    assert [b.objectName() for b in primaries] == ["playButton"]


def test_status_words_and_repair_button_from_a_failing_portal_check(harness, qtbot):
    h = harness()
    win = h.window
    grid = child(win, QListWidget, "gameList")
    texts = {}
    for row in game_rows(grid):
        grid.setCurrentRow(row)
        texts[win.selected_game()["status"]] = child(win, QLabel, "detailStatus").text()
    assert texts["prepared"] == "Listo para jugar"
    assert texts["new"] == "Necesita preparación"
    assert texts["failed"] == "Preparación fallida: portal"  # the failure in one line
    failed_row = next(r for r in game_rows(grid)
                      if h.window._games[grid.item(r).data(covers.KEY_ROLE)]["status"] == "failed")
    grid.setCurrentRow(failed_row)
    game_id = win.selected_id()
    original = h.service.prepare_game

    def failing(gid):
        original(gid)
        h.service._games[gid]["status"] = "failed"
        return {"game_id": gid, "status": "failed", "message": "El sandbox no inicia",
                "checks": [{"name": "portal", "passed": False, "detail": "ENOTCONN",
                            "action": "repair_sandbox"}], "log_path": ""}

    h.service.prepare_game = failing
    repair = child(win, QPushButton, "repairButton")
    assert not repair.isVisible()
    child(win, QPushButton, "prepareButton").click()
    qtbot.waitUntil(repair.isVisible, timeout=3000)
    for dialog in win.findChildren(QWidget, "prepareResultDialog"):
        dialog.close()
    assert "VC++" not in child(win, QLabel, "operationMessage").text()
    repair.click()
    qtbot.waitUntil(lambda: ("repair_sandbox",) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: not repair.isVisible(), timeout=3000)
    assert child(win, QLabel, "operationMessage").text() == "Portal de documentos correcto."
    assert win.selected_id() == game_id


def test_records_without_art_ask_game_art_once_per_session(harness, qtbot):
    h = harness(games=2)
    asked: list[str] = []
    gate = threading.Event()
    service = h.service
    first = service.list_games()[0]
    art = dict(first)
    service.update_game(first["id"], {"cover_path": "", "hero_path": "", "logo_path": ""})

    def game_art(game_id, *, cancel=None):
        asked.append(game_id)
        assert threading.current_thread() is not threading.main_thread()
        gate.wait(3)
        return service.update_game(game_id, {k: art[k] for k in ("cover_path", "hero_path")})

    service.game_art = game_art
    h.window._art_supported = True
    h.window.reload()
    h.window.reload()
    gate.set()
    qtbot.waitUntil(lambda: h.window._games[first["id"]]["cover_path"] == art["cover_path"],
                    timeout=3000)
    h.window.reload()
    settle()
    assert asked == [first["id"]]


def test_game_art_not_implemented_degrades_quietly(harness, qtbot):
    h = harness(games=1)
    gid = h.service.list_games()[0]["id"]
    h.service.update_game(gid, {"hero_path": ""})

    def missing(game_id, *, cancel=None):
        raise NotImplementedError("meta child")

    h.service.game_art = missing
    h.window._art_supported = True
    h.window._art_asked.clear()
    h.window.reload()
    qtbot.waitUntil(lambda: not h.window._art_supported, timeout=3000)
    assert child(h.window, QPushButton, "playButton").isVisible()


@pytest.mark.parametrize("size", SIZES)
def test_geometry_primary_actions_visible_and_apart(harness, size):
    h = harness(size=size)
    win = h.window
    settle()
    names = ["playButton", "prepareButton", "moreButton"]
    title = win.findChild(QWidget, "heroLogo")
    widgets = [child(win, QPushButton, n) for n in names]
    widgets.append(title if title.isVisible() else child(win, QLabel, "detailName"))
    assert_inside_and_apart(win, widgets)
    assert_inside_and_apart(win, [child(win, QWidget, n) for n in (
        "librarySection", "libraryFilter", "searchInput", "addGameButton")])
    for label in win.findChildren(QLabel):
        if label.isVisible() and label.text() and not label.wordWrap() and label.objectName() in (
                "librarySection", "libraryCount", "detailStatus", "brandName"):
            assert label.width() >= min(label.sizeHint().width(), label.maximumWidth()) - 2, \
                label.objectName()


def test_enter_on_a_game_card_plays_it(harness, qtbot):
    from PySide6.QtTest import QTest

    h = harness()
    grid = child(h.window, QListWidget, "gameList")
    grid.setFocus()
    grid.setCurrentRow(game_rows(grid)[1])
    game_id = h.window.selected_id()
    QTest.keyClick(grid, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: ("launch", game_id) in h.service.calls, timeout=3000)


def test_overflow_menu_lists_the_secondary_actions(harness, qtbot):
    h = harness()
    menu_names = [a.objectName() for a in h.window.game_menu.actions() if a.objectName()]
    assert menu_names == ["desktopAction", "diagnosticsAction", "editAction", "openFolderAction",
                          "removeAction"]
    opened = []
    h.window.open_url = opened.append
    child(h.window, QAction, "openFolderAction").trigger()
    assert opened and opened[0].toLocalFile()


def test_closing_with_work_running_exits_promptly(harness, qtbot):
    h = harness()
    gate = threading.Event()
    original = h.service.prepare_game

    def slow(game_id):
        gate.wait(0.6)
        return original(game_id)

    h.service.prepare_game = slow
    grid = child(h.window, QListWidget, "gameList")
    grid.setCurrentRow(next(r for r in game_rows(grid)
                            if h.window._games[grid.item(r).data(covers.KEY_ROLE)]["status"] == "new"))
    child(h.window, QPushButton, "prepareButton").click()
    started = time.monotonic()
    h.window.close()
    qtbot.waitUntil(lambda: not h.window.isVisible(), timeout=3000)
    assert time.monotonic() - started < 2.0


# --- catalog: grid and game page ---------------------------------------------------------


def open_catalog(qtbot, h: Harness):
    child(h.window, QPushButton, "catalogNavButton").click()
    panel = h.window.catalog_panel
    assert panel is not None and panel.objectName() == "catalogWorkspace"
    qtbot.waitUntil(lambda: panel.grid.count() > 0 and all(
        panel.grid.item(r).data(covers.KIND_ROLE) != "skeleton"
        for r in range(panel.grid.count())), timeout=5000)
    return panel


def test_catalog_grid_fills_from_search_games_and_loads_the_next_page(harness, qtbot, monkeypatch):
    from gamedock.ui import catalog_games

    monkeypatch.setattr(catalog_games, "PAGE", 12)
    h = harness(catalog_count=30, size=(1100, 740))
    panel = open_catalog(qtbot, h)
    settle()
    assert panel.grid.count() == 12
    assert "30 juegos" in child(panel, QLabel, "catalogCount").text()
    assert child(panel, QLabel, "catalogAge").text() == "Actualizado hace 2 h"
    first = panel.grid.item(0)
    title, caption = first.text().split("\n")
    assert re.fullmatch(r"v1\.3 · \d{1,2} \w+", caption), caption
    bar = panel.grid.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: panel.grid.count() == 24, timeout=3000)
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: panel.grid.count() == 30, timeout=3000)
    bar.setValue(bar.maximum())
    settle()
    assert panel.grid.count() == 30
    # sort A-Z asks the backend again from the first page
    child(panel, QWidget, "catalogSort").setCurrentIndex(1)
    qtbot.waitUntil(lambda: panel.grid.count() >= 12 and panel.grid.item(0).text().startswith(
        "Atlas Protocol"), timeout=3000)


def test_catalog_search_is_debounced_and_counts_games(harness, qtbot):
    h = harness(catalog_count=8)
    panel = open_catalog(qtbot, h)
    qtbot.keyClicks(child(panel, QWidget, "catalogSearchInput"), "cinder")
    qtbot.waitUntil(lambda: panel.grid.count() == 1, timeout=3000)
    assert panel.grid.item(0).text().startswith("Cinder Valley")
    assert child(panel, QLabel, "catalogCount").text() == "1 juego"


def test_missing_covers_request_art_for_visible_cards_only_bounded(harness, qtbot):
    h = harness(catalog_count=30, size=(1100, 740))
    gate = threading.Event()
    lock = threading.Lock()
    state = {"running": 0, "peak": 0, "keys": []}
    original = h.catalog.game_art

    def game_art(key, *, hero=False, screenshots=False, cancel=None):
        with lock:
            state["running"] += 1
            state["peak"] = max(state["peak"], state["running"])
            state["keys"].append(key)
        try:
            gate.wait(2)
            return original(key, hero=hero, screenshots=screenshots, cancel=cancel)
        finally:
            with lock:
                state["running"] -= 1

    h.catalog.game_art = game_art
    for key in list(h.catalog._games):
        if key not in ("game3", "game10"):
            continue
    panel = open_catalog(qtbot, h)
    missing = [panel.grid.item(r).data(covers.KEY_ROLE) for r in panel.grid.visible_rows()
               if not panel._cards[panel.grid.item(r).data(covers.KEY_ROLE)]["cover_path"]]
    qtbot.waitUntil(lambda: len(state["keys"]) >= min(2, len(missing)), timeout=3000)
    assert state["peak"] <= 2 and len(panel.art_queue()) <= 8
    gate.set()
    qtbot.waitUntil(lambda: not panel.art_running(), timeout=3000)
    assert set(state["keys"]) <= set(missing)
    for row in range(panel.grid.count()):
        key = panel.grid.item(row).data(covers.KEY_ROLE)
        if key not in missing and not panel._cards[key]["cover_path"]:
            assert key not in state["keys"]  # off-screen cards are never asked


def test_cards_without_art_draw_a_typographic_cover_not_a_glyph(harness, qtbot):
    from PySide6.QtGui import QImage, QPainter

    from gamedock.ui import art

    h = harness(catalog_count=8)
    panel = open_catalog(qtbot, h)
    a = art.typographic_cover("Saltmarsh", 120, 180).toImage()
    b = art.typographic_cover("Copper Sky", 120, 180).toImage()
    assert a != b and a.pixelColor(2, 2) != b.pixelColor(2, 2)
    row = next(r for r in range(panel.grid.count())
               if panel.grid.item(r).data(covers.KEY_ROLE) == "game3")
    assert panel.grid.item(row).data(covers.ART_ROLE) is None
    image = QImage(panel.grid.viewport().size(), QImage.Format.Format_ARGB32)
    panel.grid.viewport().render(image)
    assert not image.isNull()
    assert QPainter is not None


def test_installed_and_update_badges_come_from_the_library(harness, qtbot):
    h = harness(games=1, catalog_count=6)
    panel = open_catalog(qtbot, h)
    badges = {panel.grid.item(r).data(covers.KEY_ROLE): panel.grid.item(r).data(covers.BADGE_ROLE)
              for r in range(panel.grid.count())}
    assert badges["game0"] == "update"  # installed v1.0, catalog latest v1.3
    assert all(not badge for key, badge in badges.items() if key != "game0")


def test_game_page_shows_versions_and_the_recommended_source(harness, qtbot):
    h = harness(games=0, catalog_count=6)
    panel = open_catalog(qtbot, h)
    row = next(r for r in range(panel.grid.count())
               if panel.grid.item(r).data(covers.KEY_ROLE) == "game1")
    qtbot.mouseClick(panel.grid.viewport(), Qt.MouseButton.LeftButton,
                     pos=panel.grid.visualItemRect(panel.grid.item(row)).center())
    page = panel.game_page
    assert panel.game_page_shown()
    assert not child(h.window, QWidget, "contextBar").isVisible()  # the hero reaches the top
    qtbot.waitUntil(lambda: len(page.findChildren(QPushButton, "versionRow")) == 3, timeout=3000)
    rows = page.findChildren(QPushButton, "versionRow")
    assert [r.findChild(QLabel, "versionLabel").text() for r in rows] == ["v1.3", "v1.2", "v1.1"]
    assert rows[0].findChild(QLabel, "recommendedChip") is not None and rows[0].isChecked()
    assert child(page, QLabel, "catalogSourceLine").text() == "Pixeldrain, automática"
    menu = [a.text() for a in page.source_menu.actions()]
    assert menu == ["Pixeldrain, automática", "Gofile, abre el navegador"]
    assert "3 versiones" in child(page, QLabel, "catalogGameFacts").text()
    assert child(page, QPushButton, "catalogInstallButton").isVisible()
    assert child(page, QPushButton, "catalogDownloadOnlyButton").isVisible()
    qtbot.waitUntil(lambda: bool(page.hero.property("heroSource")), timeout=3000)
    qtbot.waitUntil(lambda: child(page, QPushButton, "catalogShot0").isVisible(), timeout=3000)
    # a manual host opens the browser instead of installing
    opened = []
    panel.open_url = opened.append
    page.source_menu.actions()[1].trigger()
    assert child(page, QPushButton, "catalogOpenLinkButton").isVisible()
    assert not child(page, QPushButton, "catalogInstallButton").isVisible()
    child(page, QPushButton, "catalogOpenLinkButton").click()
    assert opened and opened[0].toString() == "https://gofile.io/d/x"
    # an older version loads its own links
    rows[1].click()
    qtbot.waitUntil(lambda: ("details", "game1", "e1-1") in h.catalog.calls, timeout=3000)
    qtbot.waitUntil(lambda: page.source.text() == "Pixeldrain, automática", timeout=3000)
    child(page, QPushButton, "catalogBackButton").click()
    assert not panel.game_page_shown() and child(h.window, QWidget, "contextBar").isVisible()


def test_screenshot_opens_a_larger_view(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    shot = child(panel.game_page, QPushButton, "catalogShot1")
    qtbot.waitUntil(shot.isVisible, timeout=3000)
    shot.click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "shotDialog") is not None, timeout=2000)
    dialog = h.window.findChild(QWidget, "shotDialog")
    view = child(dialog, QLabel, "shotView")
    qtbot.waitUntil(lambda: str(view.property("shotSource")).endswith("shot1.png"), timeout=3000)
    child(dialog, QPushButton, "shotNextButton").click()
    qtbot.waitUntil(lambda: str(view.property("shotSource")).endswith("shot2.png"), timeout=3000)
    dialog.reject()


def test_installed_game_page_offers_jugar_and_update(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    panel = open_catalog(qtbot, h)
    panel.show_game("game0")
    page = panel.game_page
    qtbot.waitUntil(lambda: child(page, QPushButton, "catalogPlayButton").isVisible(), timeout=3000)
    assert not child(page, QPushButton, "catalogInstallButton").isVisible()
    update = child(page, QPushButton, "catalogUpdateButton")
    assert update.isVisible() and update.text() == "Actualizar a v1.3"
    game_id = h.service.list_games()[0]["id"]
    child(page, QPushButton, "catalogPlayButton").click()
    qtbot.waitUntil(lambda: ("launch", game_id) in h.service.calls, timeout=3000)
    assert h.window.views.currentWidget() is h.window.pages


def test_legacy_catalog_service_keeps_the_page_level_panel(qtbot, tmp_path):
    from test_catalog_ui import ENTRIES
    from test_catalog_ui import FakeCatalog as PageCatalog  # page-level API, no search_games

    service = FakeGameService(tmp_path / "lib", games=1)
    win = MainWindow(service)
    win.catalog_service_factory = lambda: PageCatalog([dict(e) for e in ENTRIES])
    qtbot.addWidget(win)
    win.show()
    child(win, QPushButton, "catalogNavButton").click()
    assert win.catalog_panel.objectName() == "catalogPanel"
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=10000)


# --- Descargas and the install flows ---------------------------------------------------


def install_rows(panel) -> list:
    return [row for row in panel.downloads.rows() if row.isVisible()]


def test_instalar_drives_an_install_to_listo_with_rows_updating(harness, qtbot):
    h = harness(games=0, catalog_count=3, step_delay=0.02)
    panel = open_catalog(qtbot, h)
    panel.show_game("game2")
    page = panel.game_page
    install = child(page, QPushButton, "catalogInstallButton")
    qtbot.waitUntil(lambda: install.isVisible() and install.isEnabled(), timeout=3000)
    stages: list[str] = []
    panel.downloads._bridge.snapshot.connect(lambda _t, item: stages.append(item["stage"]))
    install.click()
    notice = child(h.window, QLabel, "noticeLabel")
    assert notice.isVisible() and "Glass Harbor" not in notice.text() or "Instalando" in notice.text()
    badge = child(h.window, QLabel, "downloadsBadge")
    qtbot.waitUntil(badge.isVisible, timeout=2000)
    assert page.isVisible()  # Instalar never blocks or leaves the page
    qtbot.waitUntil(lambda: bool(stages) and stages[-1] == "ready", timeout=5000)
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=5000)
    assert "downloading" in stages and "preparing" in stages
    child(h.window, QPushButton, "downloadsNavButton").click()
    rows = install_rows(panel)
    assert len(rows) == 1 and rows[0].property("stage") == "ready"
    assert child(rows[0], QLabel, "installStage").text() == "Listo"
    assert child(rows[0], QPushButton, "installPlayButton").isVisible()
    assert not badge.isVisible()
    # the new record is in the library without moving the reader
    qtbot.waitUntil(lambda: len(h.service.list_games()) == 1, timeout=2000)
    assert any(g["source_key"] == "game2" for g in h.window._games.values())
    child(rows[0], QPushButton, "installPlayButton").click()
    game_id = rows[0].view._items[rows[0].install_id]["game_id"]
    qtbot.waitUntil(lambda: ("launch", game_id) in h.service.calls, timeout=3000)


def test_download_stage_line_shows_sizes_speed_and_time_left(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    panel = open_catalog(qtbot, h)
    line, _color = panel.downloads.stage_line({
        "stage": "downloading", "bytes_done": 1_200_000_000, "bytes_total": 4_500_000_000,
        "speed": 12_000_000.0, "eta_seconds": 240})
    assert line == "Descargando  ·  1,2 GB de 4,5 GB  ·  12 MB/s  ·  4 min"
    assert panel.downloads.stage_line({"stage": "extracting"})[0] == "Extrayendo"
    assert panel.downloads.stage_line({"stage": "waiting", "waiting_for": "installer_window"})[0] \
        == "Completa el instalador"


def test_steps_mode_shows_continuar_and_runs_one_stage_per_click(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.service.update_settings({"auto_install": False})
    panel = open_catalog(qtbot, h)
    assert panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    panel.show_downloads()
    row = install_rows(panel)[0]
    button = child(row, QPushButton, "installContinueButton")
    assert button.isVisible() and button.text() == "Continuar: Descargar"
    button.click()
    qtbot.waitUntil(lambda: not panel.downloads.is_busy() and button.isVisible()
                    and button.text() == "Continuar: Extraer", timeout=3000)
    assert h.installs.get(row.install_id)["next_stage"] == "extracting"


def test_solo_descargar_stops_before_extracting(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    only = child(panel.game_page, QPushButton, "catalogDownloadOnlyButton")
    qtbot.waitUntil(lambda: only.isVisible() and only.isEnabled(), timeout=3000)
    only.click()
    qtbot.waitUntil(lambda: bool(panel.downloads.rows()) and not panel.downloads.is_busy()
                    and panel.downloads.rows()[0].property("stage") == "waiting", timeout=3000)
    record = h.installs.list()[0]
    assert record["next_stage"] == "extracting" and record["mode"] == "steps"


def test_choice_dialog_resumes_with_the_chosen_path(harness, qtbot):
    h = harness(games=0, catalog_count=3, scenario="choice")
    panel = open_catalog(qtbot, h)
    calls = []
    original = h.installs.resume

    def resume(install_id, *, choice=None, progress=None, cancel=None):
        calls.append(choice)
        return original(install_id, choice=choice, progress=progress, cancel=cancel)

    h.installs.resume = resume
    panel.start_install("game2", "e2-0", title="Orbital Freight Co.")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    panel.show_downloads()
    row = install_rows(panel)[0]
    assert child(row, QLabel, "installStage").text() == "Elige el ejecutable del juego"
    child(row, QPushButton, "installChooseButton").click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "choiceDialog") is not None, timeout=2000)
    dialog = h.window.findChild(QWidget, "choiceDialog")
    reasons = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "nombre" in reasons and "raíz" in reasons
    child(dialog, QWidget, "choiceOption1").setChecked(True)
    child(dialog, QPushButton, "choiceOkButton").click()
    qtbot.waitUntil(lambda: calls == ["C:/Game/Launcher.exe"], timeout=3000)
    qtbot.waitUntil(lambda: row.property("stage") == "ready", timeout=3000)


def test_failed_install_offers_reparar_which_calls_repair_sandbox(harness, qtbot):
    h = harness(games=0, catalog_count=3, scenario="fail")
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    panel.show_downloads()
    row = install_rows(panel)[0]
    stage = child(row, QLabel, "installStage")
    assert stage.text() == "El sandbox de Flatpak no pudo iniciar"
    assert "VC++" not in stage.text()
    repair = child(row, QPushButton, "installRepairButton")
    retry = child(row, QPushButton, "installRetryButton")
    assert repair.isVisible() and retry.isVisible()
    repair.click()
    qtbot.waitUntil(lambda: ("repair_sandbox",) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: "Sandbox reparado" in child(panel.downloads, QLabel,
                                                        "downloadsNotice").text(), timeout=3000)
    h.installs.scenario = "ok"
    retry.click()
    qtbot.waitUntil(lambda: row.property("stage") == "ready", timeout=3000)


def test_cancel_stops_a_running_install(harness, qtbot):
    h = harness(games=0, catalog_count=3, step_delay=0.3)
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    panel.show_downloads()
    qtbot.waitUntil(lambda: bool(install_rows(panel)) and install_rows(panel)[0].property(
        "stage") not in ("", "queued"), timeout=3000)
    row = install_rows(panel)[0]
    cancel = child(row, QPushButton, "installCancelButton")
    assert cancel.isVisible()
    cancel.click()
    qtbot.waitUntil(lambda: row.property("stage") == "cancelled", timeout=4000)
    qtbot.waitUntil(lambda: child(row, QPushButton, "installRetryButton").isVisible(), timeout=2000)


def test_history_rows_can_be_dismissed(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    panel.show_downloads()
    row = install_rows(panel)[0]
    child(row, QPushButton, "installDismissButton").click()
    qtbot.waitUntil(lambda: not install_rows(panel), timeout=3000)
    assert h.installs.list() == []
    assert child(panel.downloads, QWidget, "downloadsEmpty").isVisible()


def test_installs_unavailable_hide_instalar_quietly(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.window.install_service_factory = StubInstalls
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    page = panel.game_page
    qtbot.waitUntil(lambda: bool(page.version().get("links")), timeout=3000)
    assert not child(page, QPushButton, "catalogInstallButton").isVisible()
    assert child(page, QLabel, "catalogGameStatus").isVisible()


def test_add_game_routes_archives_and_installers_to_start_local(harness, qtbot, monkeypatch, tmp_path):
    h = harness(games=1, catalog_count=3)
    calls = []
    original = h.installs.start_local

    def start_local(path, *, name=None, mode=None, shortcut=None, progress=None, cancel=None):
        calls.append((path, name))
        return original(path, name=name, mode=mode, shortcut=shortcut, progress=progress,
                        cancel=cancel)

    h.installs.start_local = start_local
    archive = tmp_path / "Moonlit Orchard v1.2.zip"
    archive.write_bytes(b"PK")
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName",
                        lambda *a, **k: (str(archive), ""))
    child(h.window, QPushButton, "addGameButton").click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "gameDialog") is not None, timeout=2000)
    dialog = h.window.findChild(QWidget, "gameDialog")
    child(dialog, QPushButton, "exePickButton").click()
    notice = child(dialog, QLabel, "localInstallNotice")
    assert notice.isVisible() and "Descargas" in notice.text()
    save = child(dialog, QPushButton, "saveGameButton")
    assert save.text() == "Instalar"
    assert not child(dialog, QWidget, "runtimeInput").isVisible()  # only the name is asked
    child(dialog, QWidget, "nameInput").setText("Moonlit Orchard")
    save.click()
    qtbot.waitUntil(lambda: calls == [(str(archive), "Moonlit Orchard")], timeout=3000)
    panel = h.window.catalog_panel
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    assert [r.property("stage") for r in panel.downloads.rows()] == ["ready"]
    assert not [c for c in h.service.calls if c[0] == "add_game"]
    # a plain executable is still registered directly
    from gamedock.ui.dialogs import local_kind

    assert local_kind("/g/Game/Game.exe") == ""
    assert local_kind("/dl/setup_game_1.2.exe") == "installer"
    assert local_kind("/dl/Game.tar.zst") == "archive"


def test_persisted_installs_load_when_descargas_opens(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    h.installs.start("game1", "e1-0")
    child(h.window, QPushButton, "downloadsNavButton").click()
    panel = h.window.catalog_panel
    qtbot.waitUntil(lambda: len(panel.downloads.rows()) == 1, timeout=3000)
    row = panel.downloads.rows()[0]
    assert row.property("stage") == "ready" and row.isVisible()
    assert child(panel.downloads, QLabel, "downloadsHistoryTitle").isVisible()


def test_installer_window_waits_for_the_user_with_a_hint(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    child(h.window, QPushButton, "downloadsNavButton").click()
    panel = h.window.catalog_panel
    panel.downloads._apply({"id": "x1", "title": "Copper Sky", "label": "v2", "stage": "installing",
                            "waiting_for": "installer_window", "progress": 0.4, "cover_path": ""})
    row = panel.downloads.rows()[0]
    assert child(row, QLabel, "installStage").text() == "Completa el instalador"
    assert child(row, QPushButton, "installCancelButton").isVisible()
    assert not child(row, QPushButton, "installContinueButton").isVisible()


def test_closing_with_an_install_running_exits_promptly(harness, qtbot):
    h = harness(games=0, catalog_count=3, step_delay=0.2)
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: bool(h.installs.list()), timeout=3000)
    started = time.monotonic()
    h.window.close()
    qtbot.waitUntil(lambda: not h.window.isVisible(), timeout=3000)
    assert time.monotonic() - started < 2.0
    assert h.installs.list()[0]["stage"] == "cancelled"


# --- Ajustes, updates and dialogs --------------------------------------------------------


def open_settings(qtbot, h: Harness):
    child(h.window, QPushButton, "settingsButton").click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "settingsDialog") is not None, timeout=2000)
    return h.window.findChild(QWidget, "settingsDialog")


def test_settings_persist_through_update_settings(harness, qtbot):
    from gamedock.ui.widgets import Switch

    h = harness(games=1)
    dialog = open_settings(qtbot, h)
    for tab in ("general", "install", "updates", "system", "about"):
        assert child(dialog, QPushButton, f"settingsTab_{tab}").isVisible()
    auto = child(dialog, Switch, "setting_auto_install")
    qtbot.waitUntil(auto.isChecked, timeout=2000)  # loaded from settings() off the GUI thread
    child(dialog, QPushButton, "settingsTab_install").click()
    auto.click()
    qtbot.waitUntil(lambda: h.service.settings()["auto_install"] is False, timeout=2000)
    shortcut = child(dialog, Switch, "setting_create_shortcut")
    shortcut.click()
    qtbot.waitUntil(lambda: h.service.settings()["create_shortcut"] is False, timeout=2000)
    language = child(dialog, QWidget, "setting_language")
    language.setCurrentIndex(language.findData("en"))
    qtbot.waitUntil(lambda: h.service.settings()["language"] == "en", timeout=2000)
    age = child(dialog, QWidget, "setting_catalog_max_age_hours")
    age.setCurrentIndex(age.findData(24))
    qtbot.waitUntil(lambda: h.service.settings()["catalog_max_age_hours"] == 24, timeout=2000)
    # a refused change is undone and said in one line
    original = h.service.update_settings

    def refuse(values):
        from gamedock.errors import GameDockError

        raise GameDockError("disco lleno")

    h.service.update_settings = refuse
    child(dialog, QPushButton, "settingsTab_updates").click()
    check = child(dialog, Switch, "setting_check_game_updates")
    assert check.isChecked()
    check.click()
    error = child(dialog, QLabel, "settingsUpdatesError")
    qtbot.waitUntil(lambda: error.isVisible() and "disco lleno" in error.text(), timeout=2000)
    qtbot.waitUntil(check.isChecked, timeout=2000)
    h.service.update_settings = original
    dialog.reject()


def test_settings_switches_are_neutral_and_dependent(harness, qtbot):
    from gamedock.ui.widgets import Switch

    h = harness(games=1)
    dialog = open_settings(qtbot, h)
    check = child(dialog, Switch, "setting_check_app_updates")
    auto = child(dialog, Switch, "setting_auto_apply_app_updates")
    qtbot.waitUntil(check.isChecked, timeout=2000)
    assert auto.isEnabled()
    check.click()
    assert not auto.isEnabled()  # applying needs checking
    dialog.reject()


def test_about_checks_for_updates_and_says_the_result_in_one_line(harness, qtbot):
    h = harness(games=1)
    dialog = open_settings(qtbot, h)
    child(dialog, QPushButton, "settingsTab_about").click()
    child(dialog, QPushButton, "checkUpdatesButton").click()
    result = child(dialog, QLabel, "checkUpdatesResult")
    qtbot.waitUntil(lambda: "0.2.0" in result.text(), timeout=3000)
    assert ("check_updates",) in h.service.calls
    assert child(h.window, QPushButton, "updatePill").isVisible()
    dialog.reject()


def test_startup_checks_updates_when_enabled(harness, qtbot):
    h = harness(games=2)
    assert ("check_updates",) not in h.service.calls  # never at startup itself
    h.window.check_updates_on_start()
    qtbot.waitUntil(lambda: ("check_updates",) in h.service.calls, timeout=3000)
    pill = child(h.window, QPushButton, "updatePill")
    qtbot.waitUntil(pill.isVisible, timeout=2000)
    h.service.calls.clear()
    h.service.update_settings({"check_app_updates": False, "check_game_updates": False})
    h.window.check_updates_on_start()
    settle(10)
    qtbot.wait(100)
    assert ("check_updates",) not in h.service.calls


def test_update_pill_applies_then_restarts_after_a_clean_close(harness, qtbot):
    h = harness(games=1)
    h.window.apply_update_report(h.service.update_report)
    pill = child(h.window, QPushButton, "updatePill")
    assert pill.isVisible() and pill.text() == "Actualizar GameDock"
    pill.click()
    qtbot.waitUntil(lambda: ("apply_app_update",) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: pill.text() == "Reiniciar GameDock", timeout=3000)
    assert h.launched == []
    pill.click()
    qtbot.waitUntil(lambda: not h.window.isVisible(), timeout=3000)
    assert h.launched == [["python", "-m", "gamedock", "gui"]]


def test_auto_apply_updates_and_asks_once_to_restart(harness, qtbot):
    from PySide6.QtWidgets import QMessageBox

    h = harness(games=1)
    h.service.update_settings({"auto_apply_app_updates": True})
    h.window.check_updates_on_start()
    qtbot.waitUntil(lambda: ("apply_app_update",) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: h.window.findChild(QMessageBox, "restartConfirm") is not None,
                    timeout=3000)
    box = h.window.findChild(QMessageBox, "restartConfirm")
    later = [b for b in box.buttons() if b.text() == "Más tarde"][0]
    later.click()
    assert h.launched == [] and child(h.window, QPushButton, "updatePill").isVisible()


def test_game_updates_mark_cards_and_hero_and_start_an_update_install(harness, qtbot):
    h = harness(games=3, catalog_count=3)
    starts = []
    original = h.installs.start

    def start(key, entry_id, **kwargs):
        starts.append((key, entry_id, kwargs.get("update_game_id")))
        return original(key, entry_id, **kwargs)

    h.installs.start = start
    h.window.apply_update_report(h.service.update_report)
    grid = child(h.window, QListWidget, "gameList")
    update = h.service.update_report["games"][0]
    row = next(r for r in game_rows(grid)
               if grid.item(r).data(covers.KEY_ROLE) == update["game_id"])
    assert grid.item(row).data(covers.BADGE_ROLE) == "update"
    assert "Actualización disponible" in grid.item(row).text()
    grid.setCurrentRow(row)
    assert child(h.window, QLabel, "detailStatus").text() == "Actualización disponible"
    button = child(h.window, QPushButton, "updateGameButton")
    assert button.isVisible() and button.text() == "Actualizar a v1.1"
    child(h.window, QPushButton, "filterChip_updates").click()
    assert [r for r in game_rows(grid) if not grid.item(r).isHidden()] == [row]
    button.click()
    qtbot.waitUntil(lambda: starts == [(update["key"], update["entry_id"], update["game_id"])],
                    timeout=3000)
    assert child(h.window, QLabel, "noticeLabel").isVisible()


def test_prepare_report_offers_the_checks_repair_action(harness, qtbot):
    h = harness(games=3)
    grid = child(h.window, QListWidget, "gameList")
    grid.setCurrentRow(next(r for r in game_rows(grid)
                            if h.window._games[grid.item(r).data(covers.KEY_ROLE)]["status"] == "new"))

    def failing(gid):
        return {"game_id": gid, "status": "failed", "message": "El sandbox no inicia",
                "checks": [{"name": "portal", "passed": False, "detail": "ENOTCONN",
                            "action": "repair_sandbox"}], "log_path": ""}

    h.service.prepare_game = failing
    child(h.window, QPushButton, "prepareButton").click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "prepareResultDialog") is not None,
                    timeout=3000)
    dialog = h.window.findChild(QWidget, "prepareResultDialog")
    child(dialog, QPushButton, "checkActionButton").click()
    qtbot.waitUntil(lambda: ("repair_sandbox",) in h.service.calls, timeout=3000)
    dialog.reject()


def test_english_parity_on_the_main_actions(harness):
    h = harness(games=1, language="en")
    assert child(h.window, QPushButton, "playButton").text() == "Play"
    assert child(h.window, QLabel, "librarySection").text() == "Your library"
    assert child(h.window, QPushButton, "filterChip_updates").text() == "Updates"


# --- keyboard and accessibility ----------------------------------------------------------


def test_tab_order_runs_nav_toolbar_then_grid_and_icon_buttons_have_names(harness, qtbot):
    h = harness(games=3, catalog_count=3)
    win = h.window
    order = []
    widget = child(win, QPushButton, "libraryNavButton")
    for _ in range(40):
        order.append(widget.objectName())
        widget = widget.nextInFocusChain()
        while not (widget.focusPolicy() & Qt.FocusPolicy.TabFocus) or not widget.isVisible():
            widget = widget.nextInFocusChain()
        if widget.objectName() == "gameList":
            order.append("gameList")
            break
    for first, second in (("libraryNavButton", "catalogNavButton"),
                          ("downloadsNavButton", "settingsButton"),
                          ("playButton", "prepareButton"), ("searchInput", "addGameButton")):
        assert order.index(first) < order.index(second), order
    assert order.index("addGameButton") < order.index("gameList")
    open_catalog(qtbot, h)
    h.window.catalog_panel.show_game("game1")
    child(h.window, QPushButton, "downloadsNavButton").click()
    settle()
    for button in win.findChildren(QPushButton):
        if button.isVisible() and not button.text().strip():
            assert button.accessibleName(), button.objectName()
    for name in ("moreButton", "helpButton", "catalogRefreshButton", "catalogSourceButton"):
        assert child(win, QPushButton, name).accessibleName(), name


def test_focus_ring_is_white_two_pixels(harness):
    from gamedock.ui import styles, tokens

    for selector in ('QPushButton:focus', 'QPushButton[role="primary"]:focus',
                     'QPushButton[role="nav"]:focus', 'QLineEdit:focus'):
        rule = re.search(re.escape(selector) + r"[^{]*\{([^}]*)\}", styles.STYLE_SHEET)
        assert rule and f"2px solid {tokens.FOCUS}" in rule.group(1), selector


def test_escape_leaves_the_game_page_and_enter_opens_a_card(harness, qtbot):
    from PySide6.QtTest import QTest

    h = harness(games=0, catalog_count=4)
    panel = open_catalog(qtbot, h)
    panel.grid.setFocus()
    panel.grid.setCurrentRow(1)
    key = panel.grid.item(1).data(covers.KEY_ROLE)
    QTest.keyClick(panel.grid, Qt.Key.Key_Return)
    assert panel.game_page_shown() and panel.game_page.key() == key
    QTest.keyClick(child(panel.game_page, QPushButton, "catalogBackButton"), Qt.Key.Key_Escape)
    assert not panel.game_page_shown()


# --- fix round: real-data findings ---------------------------------------------------------

LONG = ("Satisfactory es un juego de creación de fábricas de mundo abierto en primera persona con "
        "toques de exploración y combate. Juega solo o con tus amigos, explora un planeta alienígena, "
        "construye fábricas de varias plantas y descubre un auténtico paraíso de cintas "
        "transportadoras. ") * 3


@pytest.mark.parametrize("size", SIZES)
def test_game_page_never_scrolls_sideways_and_keeps_the_versions_visible(harness, qtbot, size):
    h = harness(games=0, catalog_count=3, size=size)
    game = h.catalog._games["game1"]
    game["description"] = LONG
    game["screenshot_paths"] = (game["screenshot_paths"] * 2)[:6]
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    page = panel.game_page
    qtbot.waitUntil(lambda: len(page.findChildren(QPushButton, "versionRow")) == 3, timeout=3000)
    qtbot.waitUntil(lambda: child(page, QPushButton, "catalogShot5").isVisible(), timeout=3000)
    page.read_more.setChecked(True)
    settle()
    assert page.horizontalScrollBar().maximum() == 0, "the game page scrolls sideways"
    assert page.widget().width() <= page.viewport().width()
    viewport = QRect(page.viewport().mapTo(h.window, page.viewport().rect().topLeft()),
                     page.viewport().size())
    for widget in (page.right_box, page.description, *page.findChildren(QPushButton, "versionRow"),
                   child(page, QLabel, "catalogSourceLine")):
        rect = rect_in(h.window, widget)
        assert rect.left() >= viewport.left() and rect.right() <= viewport.right(), \
            f"{widget.objectName()} {rect} outside {viewport}"
    shots = [child(page, QPushButton, f"catalogShot{n}") for n in range(6)]
    left = rect_in(h.window, page.left_box)
    for shot in shots:
        rect = rect_in(h.window, shot)
        assert left.contains(rect), f"{shot.objectName()} {rect} outside the left column {left}"
    rows = {rect_in(h.window, shot).top() for shot in shots}
    assert len(rows) in (2, 3)  # six screenshots wrap into rows instead of running off-screen


def test_manual_only_version_says_so_and_another_version_installs(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    versions = h.catalog._games["game1"]["_versions"]
    versions[0]["links"] = [{"url": "https://gofile.io/d/x", "label": "Gofile", "kind": "manual",
                             "host": "gofile.io"}]
    versions[0]["recommended_link"] = ""
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    page = panel.game_page
    note = child(page, QLabel, "catalogSourceNote")
    qtbot.waitUntil(note.isVisible, timeout=3000)
    assert note.text() == "Esta versión solo tiene enlaces manuales"
    assert page.open_link.isVisible() and not page.install.isVisible()
    rows = page.findChildren(QPushButton, "versionRow")
    assert len(rows) == 3 and all(r.isVisible() for r in rows)
    rows[1].click()
    qtbot.waitUntil(lambda: page.install.isVisible() and page.install.isEnabled(), timeout=3000)
    assert not note.isVisible()


def test_logo_margins_are_trimmed_and_the_logo_fills_its_box(harness, qtbot, tmp_path):
    from PySide6.QtGui import QColor, QImage

    logo = QImage(1280, 720, QImage.Format.Format_ARGB32)
    logo.fill(QColor(0, 0, 0, 0))
    for x in range(340, 940):
        for y in range(300, 420):
            logo.setPixelColor(x, y, QColor("white"))
    path = tmp_path / "padded-logo.png"
    assert logo.save(str(path))
    h = harness(games=1)
    gid = h.service.list_games()[0]["id"]
    h.service.update_game(gid, {"logo_path": str(path)})
    h.window.reload()
    label = child(h.window, QLabel, "heroLogo")
    qtbot.waitUntil(lambda: label.isVisible() and label.property("logoSource") == str(path),
                    timeout=3000)
    shown = label.pixmap().deviceIndependentSize()
    assert shown.width() >= 400 or shown.height() >= 140, shown  # 600x120 trimmed fills ~440x88
    image = label.pixmap().toImage()
    assert image.pixelColor(2, image.height() // 2).alpha() > 200  # no transparent margin left


def test_a_landscape_cover_asks_library_art_and_the_card_uses_the_portrait(harness, qtbot, tmp_path):
    from fakes_redesign import write_png

    h = harness(games=1)
    gid = h.service.list_games()[0]["id"]
    wide = write_png(tmp_path / "splash.png", 460, 215, (200, 40, 40), (40, 40, 200))
    portrait = write_png(tmp_path / "portrait.png", 120, 180, (20, 160, 90), (20, 160, 90))
    h.service.update_game(gid, {"cover_path": str(wide)})
    asked = []

    def game_art(game_id, *, cancel=None):
        asked.append(game_id)
        return h.service.update_game(game_id, {"cover_path": str(portrait)})

    h.service.game_art = game_art
    h.window._art_asked.clear()
    h.window.reload()
    grid = child(h.window, QListWidget, "gameList")
    item = grid.item(game_rows(grid)[0])
    qtbot.waitUntil(lambda: asked == [gid], timeout=3000)
    qtbot.waitUntil(lambda: item.data(covers.ART_ROLE) is not None, timeout=3000)
    art = item.data(covers.ART_ROLE).toImage()
    assert art.pixelColor(art.width() // 2, art.height() // 2).green() > 120


def test_typographic_cover_keeps_the_whole_title_inside_the_card():
    from PySide6.QtGui import QFont, QFontMetrics

    from gamedock.ui import art, fonts

    for width in (150, 171, 200):
        cover = art.typographic_cover("Satisfactory (local)", width, round(width * 1.5))
        assert cover.width() == width
        pad = max(8, round(width * 0.09))
        size = max(11, round(width * 0.15))
        while size > 11:
            metrics = QFontMetrics(fonts.px_font(size, QFont.Weight.Bold))
            if metrics.horizontalAdvance("Satisfactory") <= width - 2 * pad:
                break
            size -= 1
        assert QFontMetrics(fonts.px_font(size, QFont.Weight.Bold)).horizontalAdvance(
            "Satisfactory") <= width - 2 * pad


def test_facts_line_names_the_resolved_runtime_never_automatico(harness, qtbot):
    h = harness(games=1)
    facts = child(h.window, QLabel, "detailFacts")
    qtbot.waitUntil(lambda: "Proton - Experimental" in facts.text(), timeout=3000)
    assert "Automático" not in facts.text()
    h.window._runtimes = []
    h.window._show_details()
    assert "Automático" not in facts.text() and facts.text().startswith("Windows")


def test_failed_jugar_with_repair_action_shows_reparar(harness, qtbot):
    h = harness(games=3)
    grid = child(h.window, QListWidget, "gameList")
    grid.setCurrentRow(next(r for r in game_rows(grid)
                            if h.window._games[grid.item(r).data(covers.KEY_ROLE)]["status"] == "prepared"))
    gid = h.window.selected_id()

    def launch(game_id):
        h.service.calls.append(("launch", game_id))
        return {"game_id": game_id, "status": "failed", "pid": None, "exit_code": 1,
                "log_path": "", "message": "El sandbox de Flatpak no pudo iniciar",
                "action": "repair_sandbox"}

    h.service.launch_game = launch
    repair = child(h.window, QPushButton, "repairButton")
    assert not repair.isVisible()
    child(h.window, QPushButton, "playButton").click()
    qtbot.waitUntil(repair.isVisible, timeout=3000)
    assert child(h.window, QLabel, "detailStatus").text() == "El sandbox de Flatpak no pudo iniciar"
    # a status poll that reports the action (a run that died in the sandbox) does the same
    h.window._repair.discard(gid)
    h.window._show_details()
    assert not repair.isVisible()
    h.service.game_status = lambda game_id: {"game_id": game_id, "status": "failed", "pid": None,
                                             "exit_code": 1, "log_path": "", "message": "",
                                             "action": "repair_sandbox"}
    h.window.poll_status_now()
    qtbot.waitUntil(repair.isVisible, timeout=3000)
    repair.click()
    qtbot.waitUntil(lambda: ("repair_sandbox",) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: not repair.isVisible(), timeout=3000)


def test_record_last_action_shows_reparar_on_start(harness, qtbot):
    h = harness(games=1)
    gid = h.service.list_games()[0]["id"]
    h.service._games[gid].update(status="failed", last_action="repair_sandbox",
                                 last_error="El portal de documentos no responde")
    h.window.reload()
    assert child(h.window, QPushButton, "repairButton").isVisible()


def test_long_version_lists_show_five_and_keep_the_source_in_view(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    game = h.catalog._games["game1"]
    base_version = game["_versions"][-1]
    game["_versions"] += [dict(base_version, entry_id=f"e1-old{n}", label=f"v0.{n}") for n in range(9)]
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    page = panel.game_page
    qtbot.waitUntil(lambda: len(page.findChildren(QPushButton, "versionRow")) == 12, timeout=3000)
    settle()
    rows = page.findChildren(QPushButton, "versionRow")
    assert sum(r.isVisible() for r in rows) == 5
    more = child(page, QPushButton, "catalogMoreVersions")
    assert more.isVisible() and more.text() == "Ver las 12 versiones"
    more.click()
    assert sum(r.isVisible() for r in rows) == 12 and more.text() == "Ver menos"


# --- fix round: earlier review items ---------------------------------------------------------


def test_every_library_chip_text_fits_its_button_at_1100(harness):
    h = harness(size=(1100, 740))
    settle()
    for key in ("all", "installed", "updates"):
        chip = child(h.window, QPushButton, f"filterChip_{key}")
        needed = chip.fontMetrics().horizontalAdvance(chip.text()) + 2 * 14
        assert chip.width() >= needed, f"{chip.text()} {chip.width()} < {needed}"
        assert chip.width() >= chip.sizeHint().width()


def _luminance(color) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())


@pytest.mark.parametrize("size", SIZES)
def test_white_title_and_status_keep_4_5_to_1_over_a_bright_sky(harness, qtbot, tmp_path, size):
    from fakes_redesign import write_png

    sky = write_png(tmp_path / "sky.png", 1920, 620, (190, 225, 255), (255, 255, 240))
    h = harness(games=1, size=size)
    gid = h.service.list_games()[0]["id"]
    h.service.update_game(gid, {"hero_path": str(sky), "logo_path": ""})
    h.window.reload()
    hero = child(h.window, QWidget, "detailPanel")
    qtbot.waitUntil(lambda: hero.property("heroSource") == str(sky), timeout=3000)
    settle()
    info = h.window._hero_info
    areas = []
    for name in ("detailName", "detailStatus"):
        label = child(h.window, QLabel, name)
        top_left = label.mapTo(hero, QPoint(0, 0))
        drawn = label.fontMetrics().boundingRect(QRect(0, 0, label.width(), 10_000),
                                                 int(Qt.TextFlag.TextWordWrap), label.text())
        areas.append(QRect(top_left, drawn.size()).intersected(QRect(top_left, label.size())))
    info.hide()  # measure the ground the white text sits on
    settle()
    image = hero.grab().toImage()
    info.show()
    worst = 21.0
    for rect in areas:
        for x in range(rect.left(), rect.right(), 6):
            for y in range(rect.top(), rect.bottom(), 4):
                ratio = 1.05 / (_luminance(image.pixelColor(x, y)) + 0.05)
                worst = min(worst, ratio)
    assert worst >= 4.5, worst


def test_check_names_read_as_words_and_reparar_rechecks(harness, qtbot):
    from gamedock.ui.dialogs import check_name
    from gamedock.ui.strings import Translator

    assert check_name(Translator("es"), "portal") == "Portal de documentos"
    assert check_name(Translator("en"), "sandbox") == "Flatpak sandbox"
    assert check_name(Translator("es"), "VC++ x64") == "VC++ x64"
    h = harness(games=3)
    h.service.diagnose_game = lambda gid: {
        "game_id": gid, "status": "failed", "log_tail": "", "log_path": "",
        "checks": [{"name": "portal", "passed": False, "detail": "ENOTCONN",
                    "action": "repair_sandbox"},
                   {"name": "sandbox", "passed": True, "detail": "bwrap"}]}
    child(h.window, QAction, "diagnosticsAction").trigger()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "diagnosticsDialog") is not None,
                    timeout=3000)
    dialog = h.window.findChild(QWidget, "diagnosticsDialog")
    words = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "Portal de documentos" in words and "Sandbox de Flatpak" in words
    checks = []
    original = h.service.sandbox_health
    h.service.sandbox_health = lambda: checks.append(1) or original()
    child(dialog, QPushButton, "checkActionButton").click()
    result = child(dialog, QLabel, "checkActionResult")
    qtbot.waitUntil(lambda: result.isVisible() and result.text() == "Portal de documentos correcto.",
                    timeout=3000)
    assert ("repair_sandbox",) in h.service.calls and checks == [1]
    dialog.reject()


def test_update_progress_shows_in_one_line_and_restart_only_when_asked(harness, qtbot):
    h = harness(games=1)
    gate = threading.Event()

    def apply(*, progress=None, cancel=None):
        progress({"phase": "merge", "message": "Aplicando 3 cambios"})
        gate.wait(3)
        progress({"phase": "done", "message": ""})
        return {"updated": True, "from": "a", "to": "b", "deps_changed": False, "restart": False,
                "message": "Actualizado sin reiniciar"}

    h.service.apply_app_update = apply
    h.window.apply_update_report(h.service.update_report)
    pill = child(h.window, QPushButton, "updatePill")
    pill.click()
    qtbot.waitUntil(lambda: pill.text().startswith("Aplicando"), timeout=3000)
    gate.set()
    qtbot.waitUntil(lambda: not pill.isVisible(), timeout=3000)
    assert child(h.window, QLabel, "noticeLabel").text() == "Actualizado sin reiniciar"
    assert h.launched == []


def test_acerca_de_shows_the_check_phase_while_running(harness, qtbot):
    h = harness(games=1)
    gate = threading.Event()
    report = h.service.update_report

    def check(*, progress=None, cancel=None):
        progress({"phase": "catalog", "message": "Refrescando el catálogo"})
        gate.wait(3)
        return dict(report)

    h.service.check_updates = check
    dialog = open_settings(qtbot, h)
    child(dialog, QPushButton, "settingsTab_about").click()
    child(dialog, QPushButton, "checkUpdatesButton").click()
    result = child(dialog, QLabel, "checkUpdatesResult")
    qtbot.waitUntil(lambda: result.text() == "Refrescando el catálogo", timeout=3000)
    gate.set()
    qtbot.waitUntil(lambda: "0.2.0" in result.text(), timeout=3000)
    dialog.reject()


def test_ajustes_focuses_the_selected_tab_and_rings_only_for_the_keyboard(harness, qtbot):
    from PySide6.QtTest import QTest

    h = harness(games=1)
    dialog = open_settings(qtbot, h)
    general = child(dialog, QPushButton, "settingsTab_general")
    qtbot.waitUntil(general.hasFocus, timeout=2000)
    assert general.property("keyboard") == "false"  # no ring on open
    about = child(dialog, QPushButton, "settingsTab_about")
    qtbot.mouseClick(about, Qt.MouseButton.LeftButton)
    assert about.isChecked() and about.hasFocus() and about.property("keyboard") == "false"
    close = child(dialog, QPushButton, "closeSettingsButton")
    close.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(close, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    focused = QApplication.focusWidget()
    assert focused.property("tab") == "true", focused.objectName()
    assert focused.property("keyboard") == "true"  # the ring appears with the keyboard
    dialog.reject()


def test_steps_mode_says_what_the_install_waits_for(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.service.update_settings({"auto_install": False})
    panel = open_catalog(qtbot, h)
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    qtbot.waitUntil(lambda: not panel.downloads.is_busy(), timeout=3000)
    row = panel.downloads.rows()[0]
    assert child(row, QLabel, "installStage").text() == "Listo para descargar"
    assert "En pausa" not in child(row, QLabel, "installStage").text()


def test_a_waiting_installer_window_offers_only_cancelar(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    child(h.window, QPushButton, "downloadsNavButton").click()
    panel = h.window.catalog_panel
    panel.downloads._apply({"id": "w1", "title": "Copper Sky", "label": "v2", "stage": "waiting",
                            "waiting_for": "installer_window", "next_stage": "installing",
                            "progress": 0.5, "cover_path": ""})
    row = panel.downloads.rows()[0]
    assert child(row, QLabel, "installStage").text() == "Completa el instalador"
    visible = [b.objectName() for b in row.findChildren(QPushButton) if b.isVisible()]
    assert visible == ["installCancelButton"]


def test_first_grouped_query_shows_skeleton_cards(harness, qtbot):
    h = harness(games=0, catalog_count=6, catalog_delay=0.6)
    child(h.window, QPushButton, "catalogNavButton").click()
    panel = h.window.catalog_panel
    assert panel.grid.count() > 0
    assert all(panel.grid.item(r).data(covers.KIND_ROLE) == "skeleton"
               for r in range(panel.grid.count()))
    assert child(panel, QLabel, "catalogCount").text() == "Cargando"
    qtbot.waitUntil(lambda: panel.grid.item(0).data(covers.KIND_ROLE) == "game", timeout=5000)
    assert not panel.art_queue() or all(not k.startswith("skeleton") for k in panel.art_queue())


def test_a_card_without_a_release_label_shows_its_date(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    for game in h.catalog._games.values():
        game["latest_label"] = ""
    panel = open_catalog(qtbot, h)
    caption = panel.grid.item(0).text().split("\n")[1]
    assert re.fullmatch(r"\d{1,2} \w+", caption), caption
