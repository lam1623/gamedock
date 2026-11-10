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
from PySide6.QtCore import QRect, Qt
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
    for item in made:
        item.window.close()
        qtbot.waitUntil(lambda w=item.window: not w.isVisible(), timeout=5000)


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


def test_contract_stubs_are_detected_without_calling_them():
    from gamedock.catalog import CatalogService
    from gamedock.install_pipeline import InstallService
    from gamedock.service import GameService

    assert not supports(CatalogService, "search_games")
    assert not supports(InstallService, "start")
    assert supports(GameService, "check_updates")  # delegates; may raise at run time
    assert supports(FakeCatalog, "search_games") and not supports(object(), "search_games")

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
    assert "Portal reparado" in child(win, QLabel, "operationMessage").text()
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
