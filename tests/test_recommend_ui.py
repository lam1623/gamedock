"""#8 in the catalog game page: "Recomendada" sits only on a version that installs by itself.

Offscreen, on the contract fakes (FakeCatalog.recommend_version mirrors the real signature, pinned by
tests/test_catalog_recommend.py); nothing touches the network, a real game or a real window.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QLabel, QPushButton
from test_redesign_ui import (  # noqa: F401  (the fixture is re-exported on purpose)
    child,
    harness,
    open_catalog,
    settle,
)

MANUAL = [{"url": "https://gofile.io/d/x", "label": "Download Here", "kind": "manual", "host": "gofile.io"}]


def manual_newest(h, key: str = "game1", *, older_manual: int = 0) -> list[dict]:
    """The newest version only has a manual link (already read); ``older_manual`` older ones turn out
    manual when read."""
    versions = h.catalog._games[key]["_versions"]
    versions[0]["links"] = list(MANUAL)
    versions[0]["recommended_link"] = MANUAL[0]["url"]
    for version in versions[1:1 + older_manual]:
        version["links"] = list(MANUAL)
    return versions


def rows_of(page) -> list[QPushButton]:
    return page.findChildren(QPushButton, "versionRow")


def chip_shown(row) -> bool:
    chip = row.findChild(QLabel, "recommendedChip")
    return chip is not None and not chip.isHidden()


def open_game(qtbot, h, key: str = "game1"):
    panel = open_catalog(qtbot, h)
    panel.show_game(key)
    page = panel.game_page
    qtbot.waitUntil(lambda: len(rows_of(page)) == 3, timeout=3000)
    return panel, page


def test_newest_manual_only_preselects_the_newest_automatic_version(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.catalog.recommend_page_seconds = 0.4
    manual_newest(h)
    panel, page = open_game(qtbot, h)
    note = child(page, QLabel, "catalogRecommendNote")
    qtbot.waitUntil(note.isVisible, timeout=3000)
    assert note.text() == "Buscando una versión que se instale sola"
    rows = rows_of(page)
    assert not any(chip_shown(r) for r in rows)  # a manual-only version is never "Recomendada"
    qtbot.waitUntil(lambda: chip_shown(rows[1]), timeout=3000)
    assert ("recommend", "game1") in h.catalog.calls
    assert not chip_shown(rows[0]) and not chip_shown(rows[2])
    assert rows[1].isChecked() and not rows[0].isChecked()
    assert "Recomendada" in rows[1].accessibleName() and "Recomendada" not in rows[0].accessibleName()
    assert page.install.isVisible() and page.install.isEnabled() and not page.open_link.isVisible()
    assert child(page, QLabel, "catalogSourceLine").text() == "Pixeldrain, automática"
    assert not note.isVisible()
    # the newest manual-only version stays selectable with its note and "Abrir en el navegador"
    assert rows[0].isVisible() and rows[0].isEnabled()
    rows[0].click()
    source_note = child(page, QLabel, "catalogSourceNote")
    qtbot.waitUntil(source_note.isVisible, timeout=3000)
    assert source_note.text() == "Esta versión solo tiene enlaces manuales"
    assert page.open_link.isVisible() and not page.install.isVisible()
    assert chip_shown(rows[1]) and not chip_shown(rows[0])
    assert h.installs.list() == []  # nothing starts before the user's click


def test_a_version_the_user_already_picked_keeps_its_place_and_selection(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.catalog.recommend_page_seconds = 0.8
    manual_newest(h)
    panel, page = open_game(qtbot, h)
    note = child(page, QLabel, "catalogRecommendNote")
    qtbot.waitUntil(note.isVisible, timeout=3000)
    rows = rows_of(page)
    rows[2].click()  # the reader chooses while the check runs
    settle()
    before = [QRect(r.geometry()) for r in rows]
    qtbot.waitUntil(lambda: chip_shown(rows[1]), timeout=4000)
    settle()
    assert rows[2].isChecked() and not rows[1].isChecked()  # the late result only moves the chip
    assert [r.geometry() for r in rows] == before  # no row jumps under the pointer
    assert not note.isVisible()


def test_no_automatic_version_says_so_in_one_line_and_keeps_the_browser(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.catalog.recommend_page_seconds = 0.0
    manual_newest(h, older_manual=2)
    panel, page = open_game(qtbot, h)
    note = child(page, QLabel, "catalogRecommendNote")
    qtbot.waitUntil(lambda: note.isVisible() and "Ninguna" in note.text(), timeout=3000)
    assert note.text() == "Ninguna de las 3 versiones revisadas se instala sola"
    rows = rows_of(page)
    assert rows[0].isChecked() and not any(chip_shown(r) for r in rows)
    assert page.open_link.isVisible() and not page.install.isVisible()
    assert h.installs.list() == []


def test_english_parity(harness, qtbot):
    h = harness(games=0, catalog_count=3, language="en")
    h.catalog.recommend_page_seconds = 0.0
    manual_newest(h, older_manual=2)
    panel, page = open_game(qtbot, h)
    note = child(page, QLabel, "catalogRecommendNote")
    qtbot.waitUntil(lambda: note.isVisible() and "None" in note.text(), timeout=3000)
    assert note.text() == "None of the 3 versions checked installs by itself"


def test_an_automatic_newest_version_needs_no_check(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    panel, page = open_game(qtbot, h)
    qtbot.waitUntil(lambda: ("details", "game1", None) in h.catalog.calls, timeout=3000)
    rows = rows_of(page)
    qtbot.waitUntil(lambda: chip_shown(rows[0]), timeout=3000)
    settle()
    assert rows[0].isChecked() and not chip_shown(rows[1])
    assert ("recommend", "game1") not in h.catalog.calls
    assert not child(page, QLabel, "catalogRecommendNote").isVisible()


def test_leaving_the_page_cancels_the_check(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.catalog.recommend_page_seconds = 30.0
    manual_newest(h)
    panel, page = open_game(qtbot, h)
    note = child(page, QLabel, "catalogRecommendNote")
    qtbot.waitUntil(note.isVisible, timeout=3000)
    child(page, QPushButton, "catalogBackButton").click()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)  # the 30 s read stopped at once
    assert not h.catalog._games["game1"]["_versions"][1]["details_loaded"]
