"""#11 one-click action cards and #12 the library game's own page, offscreen on the contract fakes.

Real Qt input only (QTest mouse clicks on the item's rect, key clicks): no signal is emitted by hand.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QListWidget, QPushButton, QWidget
from test_redesign_ui import (  # noqa: F401
    SIZES,
    assert_inside_and_apart,
    child,
    game_rows,
    harness,
    settle,
)

from gamedock.ui import covers
from gamedock.ui.dialogs import GameDialog


def action_row(grid: QListWidget, key: str) -> int:
    return next(r for r in range(grid.count()) if grid.item(r).data(covers.KEY_ROLE) == key)


def click_row(grid: QListWidget, row: int, *, double: bool = False) -> None:
    grid.scrollToItem(grid.item(row))
    center = grid.visualItemRect(grid.item(row)).center()
    # the cover sits in the top part of the cell: click inside it, not on the caption gap
    point = QPoint(center.x(), grid.visualItemRect(grid.item(row)).top() + 40)
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     point)
    if double:  # what a desktop delivers: a click, then the double-click press and its release
        QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                          point)
    settle()


def open_dialogs(win) -> list[GameDialog]:
    return [d for d in win.findChildren(GameDialog) if d.isVisible()]


def close_dialogs(win) -> None:
    for dialog in open_dialogs(win):
        dialog.reject()
    settle()


# --- #11: one click on the action cards ------------------------------------------------------


def test_one_click_on_anadir_juego_opens_the_add_dialog(harness, qtbot):
    h = harness(games=1)
    grid = child(h.window, QListWidget, "gameList")
    click_row(grid, action_row(grid, "action:add"))
    qtbot.waitUntil(lambda: len(open_dialogs(h.window)) == 1, timeout=2000)
    close_dialogs(h.window)


def test_one_click_on_explorar_catalogo_opens_the_catalog(harness, qtbot):
    h = harness(games=1)
    grid = child(h.window, QListWidget, "gameList")
    click_row(grid, action_row(grid, "action:browse"))
    qtbot.waitUntil(lambda: h.window.views.currentWidget() is h.window.catalog_page, timeout=2000)


def test_a_double_click_opens_one_add_dialog_only(harness, qtbot):
    h = harness(games=1)
    grid = child(h.window, QListWidget, "gameList")
    click_row(grid, action_row(grid, "action:add"), double=True)
    qtbot.waitUntil(lambda: len(open_dialogs(h.window)) >= 1, timeout=2000)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    settle()
    assert len(open_dialogs(h.window)) == 1
    close_dialogs(h.window)


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space])
def test_enter_and_space_trigger_the_action_cards(harness, qtbot, key):
    h = harness(games=1)
    grid = child(h.window, QListWidget, "gameList")
    grid.setFocus()
    grid.setCurrentRow(action_row(grid, "action:add"))
    QTest.keyClick(grid, key)
    qtbot.waitUntil(lambda: len(open_dialogs(h.window)) == 1, timeout=2000)
    close_dialogs(h.window)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    grid.setFocus()
    grid.setCurrentRow(action_row(grid, "action:browse"))
    QTest.keyClick(grid, key)
    qtbot.waitUntil(lambda: h.window.views.currentWidget() is h.window.catalog_page, timeout=2000)


def test_one_click_on_a_game_card_only_selects_it(harness, qtbot):
    h = harness(games=2)
    grid = child(h.window, QListWidget, "gameList")
    rows = game_rows(grid)
    click_row(grid, rows[1])
    assert h.window.selected_id() == grid.item(rows[1]).data(covers.KEY_ROLE)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    settle()
    assert not any(call[0] == "launch" for call in h.service.calls)
    assert not open_dialogs(h.window)
    assert h.window.views.currentWidget() is h.window.pages


# --- #12: Detalles opens the game's own page ---------------------------------------------------


def select_named(win, grid: QListWidget, name: str) -> str:
    row = next(r for r in game_rows(grid) if win._games[grid.item(r).data(covers.KEY_ROLE)]["name"] == name)
    grid.setCurrentRow(row)
    settle()
    return grid.item(row).data(covers.KEY_ROLE)


def open_page(qtbot, h, name: str | None = None):
    win = h.window
    grid = child(win, QListWidget, "gameList")
    if name is not None:
        select_named(win, grid, name)
    toggle = child(win, QPushButton, "detailsToggle")
    qtbot.mouseClick(toggle, Qt.MouseButton.LeftButton)
    settle()
    assert win.game_page_shown()
    return win.game_page


def test_detalles_opens_the_page_and_volver_or_escape_return(harness, qtbot):
    h = harness(games=3)
    win = h.window
    page = open_page(qtbot, h, "Cinder Valley")
    assert page.game_id() == win.selected_id()
    assert page.accessibleName() == "Página de Cinder Valley"
    assert not win.context_bar.isVisible()
    assert child(page, QLabel, "libraryGameStatus").text() == child(win, QLabel, "detailStatus").text()
    qtbot.waitUntil(lambda: page.hero.hero_source() == win.selected_game()["hero_path"], timeout=3000)
    qtbot.mouseClick(child(page, QPushButton, "libraryBackButton"), Qt.MouseButton.LeftButton)
    assert win.views.currentWidget() is win.pages
    assert child(win, QListWidget, "gameList").hasFocus()
    page = open_page(qtbot, h)
    QTest.keyClick(child(page, QPushButton, "libraryPlayButton"), Qt.Key.Key_Escape)
    assert win.views.currentWidget() is win.pages


def test_the_library_no_longer_unfolds_a_paths_panel(harness, qtbot):
    h = harness(games=1)
    win = h.window
    assert win.findChild(QFrame, "detailsFold") is None and win.findChild(QFrame, "detailsPanel") is None
    toggle = child(win, QPushButton, "detailsToggle")
    assert not toggle.isCheckable()
    assert win.library_page.findChild(QLabel, "detail_exe") is None


def test_the_page_names_the_runtime_never_automatico(harness, qtbot):
    h = harness(games=1)
    page = open_page(qtbot, h)
    runtime = child(page, QLabel, "detail_runtime")
    qtbot.waitUntil(lambda: runtime.text() == "Proton - Experimental", timeout=3000)
    for widget in page.findChildren(QLabel):
        assert "Automático" not in widget.text(), widget.objectName()
    win = h.window
    win._runtimes = []
    win._sync_game_page()
    assert runtime.text() == "Ningún Proton disponible"
    win._runtimes = [{"id": "native:GE-Proton9", "name": "GE-Proton9", "available": False}]
    game_id = win.selected_id()
    win._update_game(dict(win._games[game_id], runtime_id="native:GE-Proton9"))
    assert runtime.text() == "GE-Proton9, incompleto"
    win._update_game(dict(win._games[game_id], runtime_id="native:Gone"))
    assert runtime.text() == "Gone, no encontrado"
    assert child(page, QLabel, "detail_renderer").text() == "DirectX 12"
    assert child(page, QLabel, "detail_screen").text() == "Pantalla completa"


def test_a_matched_game_shows_description_screenshots_genres_and_date(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    page = open_page(qtbot, h)
    description = child(page, QLabel, "libraryGameDescription")
    qtbot.waitUntil(lambda: description.text().startswith("Construye"), timeout=3000)
    assert description.isVisible()
    shots = [b for b in page.shot_buttons if b.isVisible()]
    assert len(shots) == 3
    qtbot.waitUntil(lambda: all(b.property("shotSource") for b in shots), timeout=3000)
    facts = child(page, QLabel, "libraryGameFacts").text()
    assert "Simulación" in facts and "10 sept 2024" in facts  # the catalog's month names
    assert ("art", "game0", True, True) not in h.catalog.calls  # complete in the cache: no fetch


def test_an_unknown_game_shows_none_of_the_catalog_parts(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    win = h.window
    game_id = win.selected_id()
    h.service.update_game(game_id, {"source_key": "", "name": "Zzz Nowhere"})
    win.reload(select_id=game_id)
    page = open_page(qtbot, h)
    qtbot.waitUntil(lambda: not win._runner.any_busy("page:"), timeout=3000)
    settle()
    assert not child(page, QWidget, "libraryGameAbout").isVisible()
    assert not child(page, QLabel, "libraryShotsTitle").isVisible()
    assert "Simulación" not in child(page, QLabel, "libraryGameFacts").text()
    assert child(page, QLabel, "libraryGameTitle").text() == "Zzz Nowhere"
    assert child(page, QFrame, "libraryFilesCard").isVisible()


def test_a_game_matched_by_name_reads_the_catalog_and_fetches_missing_art_once(harness, qtbot):
    h = harness(games=4, catalog_count=5)
    win = h.window
    grid = child(win, QListWidget, "gameList")
    game_id = select_named(win, grid, "The Last Lighthouse")
    # imported locally: no source_key, a name with a suffix the parser drops; the real catalog keys a
    # game by its title (catalog_titles), the fake by its index: give the fake that real key too
    h.catalog._games["thelastlighthouse"] = dict(h.catalog._games["game3"], key="thelastlighthouse")
    h.service.update_game(game_id, {"source_key": "", "name": "The Last Lighthouse (local)"})
    win.reload(select_id=game_id)
    page = open_page(qtbot, h)
    fetch = ("art", "thelastlighthouse", True, True)
    qtbot.waitUntil(lambda: fetch in h.catalog.calls, timeout=3000)
    qtbot.waitUntil(lambda: not win._runner.any_busy("page:"), timeout=3000)
    assert child(page, QLabel, "libraryGameDescription").text().startswith("Construye")
    win.show_library()
    open_page(qtbot, h)
    settle()
    assert h.catalog.calls.count(fetch) == 1  # cached for the session


def test_files_card_opens_the_folder(harness, qtbot):
    h = harness(games=1)
    opened = []
    h.window.open_url = opened.append
    page = open_page(qtbot, h)
    game = h.window.selected_game()
    assert child(page, QLabel, "detail_prefix").text() == game["prefix_path"]
    assert child(page, QLabel, "detail_userdata").text() == game["userdata_path"]
    qtbot.mouseClick(child(page, QPushButton, "libraryOpenFolderButton"), Qt.MouseButton.LeftButton)
    assert len(opened) == 1 and opened[0].toLocalFile() == game["working_dir"]


def test_last_error_offers_reparar_when_the_record_asks_for_it(harness, qtbot):
    h = harness(games=3)
    win = h.window
    grid = child(win, QListWidget, "gameList")
    game_id = select_named(win, grid, "Orbital Freight Co.")
    page = open_page(qtbot, h)
    error = child(page, QFrame, "libraryErrorCard")
    assert error.isVisible()
    assert child(page, QLabel, "detail_error").text() == "Preparación fallida: portal"
    assert not child(page, QPushButton, "libraryErrorRepairButton").isVisible()
    win._update_game(dict(win._games[game_id], last_action="repair_sandbox"))
    repair = child(page, QPushButton, "libraryErrorRepairButton")
    assert repair.isVisible()
    qtbot.mouseClick(repair, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ("repair_sandbox",) in h.service.calls, timeout=3000)


def test_jugar_on_the_page_plays_that_game_and_the_status_follows(harness, qtbot):
    h = harness(games=3)
    win = h.window
    grid = child(win, QListWidget, "gameList")
    game_id = select_named(win, grid, "Northwind Foundry")
    page = open_page(qtbot, h)
    qtbot.mouseClick(child(page, QPushButton, "libraryPlayButton"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ("launch", game_id) in h.service.calls, timeout=3000)
    qtbot.waitUntil(lambda: child(page, QLabel, "libraryGameStatus").text() == "Jugando", timeout=3000)
    assert not child(page, QPushButton, "libraryPlayButton").isEnabled()
    assert child(page, QLabel, "libraryGameMessage").isVisible()


def test_the_software_section_is_mounted_and_follows_every_record_change(harness, qtbot, monkeypatch):
    from gamedock.ui import components_view

    seen = []
    monkeypatch.setattr(components_view.GameSoftwareSection, "refresh",
                        lambda self, game: seen.append((game["id"], game.get("status"))))
    h = harness(games=2)
    page = open_page(qtbot, h)
    assert isinstance(page.software, components_view.GameSoftwareSection)
    assert page.software.parent() is not None and page.isAncestorOf(page.software)
    game_id = h.window.selected_id()
    assert seen and seen[-1][0] == game_id
    count = len(seen)
    h.window._set_status(game_id, "running")
    assert len(seen) > count and seen[-1] == (game_id, "running")


def test_a_choice_in_the_software_section_updates_the_page_and_the_library_hero(harness, qtbot):
    """#13 request: the section's saved record reaches the window, so every facts line follows the choice."""
    h = harness(games=2)
    win = h.window
    unreal = next(g["name"] for g in win._games.values() if g["engine"] == "unreal")  # renderer shows for Unreal
    page = open_page(qtbot, h, unreal)
    game_id = win.selected_id()
    renderer = child(page, QLabel, "detail_renderer")
    assert "Vulkan" not in renderer.text()
    page.software.record_changed.emit(dict(win._games[game_id], renderer="vulkan"))
    settle()
    assert win._games[game_id]["renderer"] == "vulkan"
    assert renderer.text() == "Vulkan"
    win.show_library()
    settle()
    assert "Vulkan" in child(win, QLabel, "detailFacts").text()


def test_removing_the_game_from_its_page_returns_to_the_library(harness, qtbot):
    h = harness(games=2)
    win = h.window
    page = open_page(qtbot, h)
    game_id = page.game_id()
    h.service.remove_game(game_id)
    win.reload()
    assert win.views.currentWidget() is win.pages


def test_english_parity_on_the_page(harness, qtbot):
    h = harness(games=1, language="en")
    page = open_page(qtbot, h)
    assert child(page, QPushButton, "libraryBackButton").text() == "Back"
    assert child(page, QPushButton, "libraryPlayButton").text() == "Play"
    assert child(page, QPushButton, "libraryOpenFolderButton").text() == "Open folder"
    assert page.accessibleName().endswith("page")


# --- geometry and keyboard ---------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_the_page_fits_each_size_without_sideways_scrolling_or_clipping(harness, qtbot, size):
    h = harness(games=3, catalog_count=3, size=size)
    win = h.window
    grid = child(win, QListWidget, "gameList")
    game_id = select_named(win, grid, "Orbital Freight Co.")  # failed: error card, Preparar
    long_path = "/home/lino/AI/personal/games/" + "very-long-folder-name-without-spaces/" * 4 + "Game.exe"
    win._update_game(dict(win._games[game_id], exe=long_path, last_action="repair_sandbox",
                          last_error="Preparación fallida: " + "el portal de documentos no responde. " * 6))
    page = open_page(qtbot, h)
    qtbot.waitUntil(lambda: child(page, QLabel, "libraryGameDescription").text() != "", timeout=3000)
    settle()
    assert page.horizontalScrollBar().maximum() == 0
    assert page.widget().width() <= page.viewport().width()
    hero = [child(page, QPushButton, n) for n in (
        "libraryBackButton", "libraryPlayButton", "libraryPrepareButton", "libraryRepairButton",
        "libraryMoreButton")]
    assert_inside_and_apart(win, hero)
    assert_inside_and_apart(win, [child(page, QLabel, "libraryGameStatus"), hero[1]])
    for name in ("librarySetupCard", "libraryFilesCard", "libraryErrorCard"):
        card = child(page, QFrame, name)
        page.ensureWidgetVisible(card)
        settle()
        right = card.mapTo(page.viewport(), card.rect().topRight()).x()
        assert card.isVisible() and right <= page.viewport().width(), (name, right)
    for label in page.findChildren(QLabel):
        if label.isVisible() and label.objectName().startswith("detail_"):
            assert label.mapTo(page.widget(), label.rect().topRight()).x() <= page.widget().width()
            if label.wordWrap() and label.text():
                assert label.height() >= label.heightForWidth(label.width()) - 1, label.objectName()
    for button in page.findChildren(QPushButton):
        if button.isVisible() and button.text():
            assert button.width() >= button.sizeHint().width() - 2, button.objectName()


def test_keyboard_detalles_tab_through_the_page_and_escape_back(harness, qtbot):
    h = harness(games=3, catalog_count=3)
    win = h.window
    grid = child(win, QListWidget, "gameList")
    select_named(win, grid, "Orbital Freight Co.")
    toggle = child(win, QPushButton, "detailsToggle")
    toggle.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(toggle, Qt.Key.Key_Space)
    settle()
    page = win.game_page
    assert win.game_page_shown()
    assert child(page, QPushButton, "libraryPlayButton").hasFocus()
    order = []
    for _ in range(30):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        widget = QApplication.focusWidget()
        if not page.isAncestorOf(widget) or widget.objectName() in order:
            break
        order.append(widget.objectName())
    for first, second in (("libraryPrepareButton", "libraryMoreButton"),
                          ("libraryMoreButton", "libraryShot0"),
                          ("libraryShot2", "libraryOpenFolderButton")):
        assert order.index(first) < order.index(second), order
    # the software section (#13) is reached by Tab too, after the page's own controls
    assert order.index("libraryOpenFolderButton") < order.index("gameRunnerCombo"), order
    last = child(page, QWidget, order[-1])  # the last stop may be a section combo, not a button
    last.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(last, Qt.Key.Key_Escape)
    assert win.views.currentWidget() is win.pages and grid.hasFocus()


def test_a_mouse_click_on_detalles_leaves_no_ring_on_a_button(harness, qtbot):
    h = harness(games=1)
    page = open_page(qtbot, h)
    focused = QApplication.focusWidget()
    assert focused is page or not isinstance(focused, QPushButton), focused
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert h.window.views.currentWidget() is h.window.pages


def test_a_screenshot_opens_the_larger_view(harness, qtbot):
    from gamedock.ui.catalog_games import ShotDialog

    h = harness(games=1, catalog_count=3)
    page = open_page(qtbot, h)
    shot = child(page, QPushButton, "libraryShot1")
    qtbot.waitUntil(shot.isVisible, timeout=3000)
    page.ensureWidgetVisible(shot)
    qtbot.mouseClick(shot, Qt.MouseButton.LeftButton)
    dialogs = [d for d in page.findChildren(ShotDialog) if d.isVisible()]
    assert len(dialogs) == 1 and dialogs[0].caption.text() == "2 / 3"
    dialogs[0].reject()


def test_the_library_shot_view_asks_for_the_full_size_picture(harness, qtbot):
    """#15 on #12's page: the larger view shows the thumbnail, then the catalog's full-size file."""
    from gamedock.ui.catalog_games import ShotDialog

    h = harness(games=1, catalog_count=3)
    page = open_page(qtbot, h)
    key = page.info().get("key")
    assert key
    shot = child(page, QPushButton, "libraryShot1")
    qtbot.waitUntil(shot.isVisible, timeout=3000)
    page.ensureWidgetVisible(shot)
    qtbot.mouseClick(shot, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ("shot", key, 1) in h.catalog.calls, timeout=3000)
    dialogs = [d for d in page.findChildren(ShotDialog) if d.isVisible()]
    assert len(dialogs) == 1
    dialogs[0].reject()


def test_details_that_did_not_arrive_are_asked_again_on_the_next_open(harness, qtbot, monkeypatch):
    """A Steam answer that came back empty (seen on a real copy) must not leave the page bare all session."""
    from gamedock import artwork

    real = artwork.library_details
    fetches = []

    def flaky(catalog, game, *, fetch=False, cancel=None):
        info = real(catalog, game, fetch=False, cancel=cancel)
        if not fetch:
            return dict(info, description="", screenshot_paths=[])  # the cache had nothing yet
        fetches.append(game["id"])
        if len(fetches) == 1:  # the first Steam answer is empty
            return dict(info, description="", screenshot_paths=[])
        return info

    monkeypatch.setattr(artwork, "library_details", flaky)
    h = harness(games=1, catalog_count=3)
    win = h.window
    page = open_page(qtbot, h)
    qtbot.waitUntil(lambda: len(fetches) == 1 and not win._runner.any_busy("page:"), timeout=3000)
    assert not child(page, QLabel, "libraryGameDescription").isVisible()
    win.show_library()
    page = open_page(qtbot, h)
    qtbot.waitUntil(lambda: len(fetches) == 2 and not win._runner.any_busy("page:"), timeout=3000)
    settle()
    assert child(page, QLabel, "libraryGameDescription").text()
    win.show_library()
    open_page(qtbot, h)
    settle()
    assert len(fetches) == 2  # complete now: not asked again this session

