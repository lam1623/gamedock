"""#11 one-click action cards and #12 the library game's own page, offscreen on the contract fakes.

Real Qt input only (QTest mouse clicks on the item's rect, key clicks): no signal is emitted by hand.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget
from test_redesign_ui import child, game_rows, harness, settle  # noqa: F401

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
