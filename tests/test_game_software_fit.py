"""#13's software section inside #12's game page: everything it shows fits its column at every window size.

On the contract fakes, whose runner, layer and dependency texts are as long as the owner's real ones
("Proton - Experimental", "experimental-11.0-20261014", the VC++ 2015-2022 redistributable name).
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QComboBox, QLabel, QListWidget, QStyle, QStyleOptionComboBox
from test_game_page import open_page, select_named
from test_redesign_ui import SIZES, child, harness, settle  # noqa: F401

from gamedock.ui.components_view import GameSoftwareSection


def _open_unreal_page(qtbot, h, size):
    win = h.window
    win.resize(*size)
    settle()
    grid = child(win, QListWidget, "gameList")
    unreal = next(g["name"] for g in win._games.values() if g["engine"] == "unreal")
    select_named(win, grid, unreal)
    page = open_page(qtbot, h)
    section = page.software
    qtbot.waitUntil(lambda: section.info is not None and section.isVisible(), timeout=5000)
    settle(8)
    return page, section


def _field_width(combo: QComboBox) -> int:
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    return combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                        QStyle.SubControl.SC_ComboBoxEditField, combo).width()


@pytest.mark.parametrize("size", SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
def test_the_software_section_fits_its_column(harness, qtbot, size):
    h = harness(games=2)
    _page, section = _open_unreal_page(qtbot, h, size)
    assert isinstance(section, GameSoftwareSection)
    problems = []
    for combo in (section.runner_combo, section.renderer_combo):
        if combo.isVisible():
            need = combo.fontMetrics().horizontalAdvance(combo.currentText())
            if need > _field_width(combo):
                problems.append(f"{combo.objectName()} cuts '{combo.currentText()}' ({need} > {_field_width(combo)})")
    for label in section.findChildren(QLabel):
        if not label.isVisible() or not label.text():
            continue
        if label.wordWrap():
            need = label.heightForWidth(label.width())
            if need > label.height() + 1:
                problems.append(f"{label.objectName() or label.text()[:24]} clipped: {need} > {label.height()} high")
        elif label.fontMetrics().horizontalAdvance(label.text()) > label.width() + 1:
            problems.append(f"{label.objectName() or label.text()[:24]} cut: '{label.text()}' wider than {label.width()}")
    combo, layers = section.runner_combo, section.layers_label
    if layers.isVisible():
        combo_bottom = combo.mapTo(section, combo.rect().bottomLeft()).y()
        if layers.mapTo(section, layers.rect().topLeft()).y() <= combo_bottom:
            problems.append("the versions line overlaps the runner choice")
    assert not problems, problems


def test_the_runner_choice_names_what_auto_resolves_to_below_it(harness, qtbot):
    h = harness(games=2)
    _page, section = _open_unreal_page(qtbot, h, (1100, 740))
    combo = section.runner_combo
    assert combo.currentData() == "auto"
    assert combo.currentText() == "Por defecto"
    assert section.layers_label.text().startswith("Proton - Experimental · Wine ")
    runner = combo.findData("flatpak:Proton - Experimental")
    assert combo.itemText(runner) == "Proton - Experimental"
    assert "experimental-11.0-20261014" in str(combo.itemData(runner, 3))  # the version, on hover (ToolTipRole)
