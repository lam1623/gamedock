"""The source line and menu name each mirror by its host when the page's link text says nothing.

Every link on the source's pages reads "Download Here" (211 of 211 loaded links in the owner's catalog), so the
anchor text alone gave 26 identical rows on Satisfactory's page. Offscreen, on the contract fakes.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

from PySide6.QtWidgets import QLabel
from test_recommend_ui import open_game
from test_redesign_ui import child, harness  # noqa: F401  (the fixture is re-exported on purpose)

GENERIC = [
    {"url": "https://pixeldrain.com/u/a", "label": "Download Here", "kind": "auto", "host": "pixeldrain.com"},
    {"url": "https://www.mediafire.com/file/b", "label": "Download Here", "kind": "auto", "host": "www.mediafire.com"},
    {"url": "https://gofile.io/d/c", "label": "Download Here", "kind": "manual", "host": "gofile.io"},
]


def test_generic_link_text_shows_the_host_in_the_line_and_the_menu(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    newest = h.catalog._games["game1"]["_versions"][0]
    newest["links"] = list(GENERIC)
    newest["recommended_link"] = GENERIC[0]["url"]
    _panel, page = open_game(qtbot, h)
    line = child(page, QLabel, "catalogSourceLine")
    qtbot.waitUntil(lambda: line.text() == "pixeldrain.com, automática", timeout=3000)
    rows = [a.text() for a in page.source_menu.actions() if a.objectName() == "sourceLink"]
    assert rows == ["pixeldrain.com, automática", "mediafire.com, automática", "gofile.io, abre el navegador"]


def test_a_meaningful_link_text_is_kept(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    newest = h.catalog._games["game1"]["_versions"][0]
    newest["links"] = [{"url": "https://pixeldrain.com/u/p1", "label": "Parte 1", "kind": "auto",
                        "host": "pixeldrain.com"}]
    newest["recommended_link"] = newest["links"][0]["url"]
    _panel, page = open_game(qtbot, h)
    line = child(page, QLabel, "catalogSourceLine")
    qtbot.waitUntil(lambda: line.text() == "Parte 1, automática", timeout=3000)
