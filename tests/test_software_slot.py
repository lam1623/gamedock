"""Base slots for #12 (game page) and #13 (Software): fixed shapes both children build on.

The Software entry stays out of the sidebar until its page says it has content; the game page mounts
GameSoftwareSection with this constructor and calls refresh(game). Offscreen, on the contract fakes.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

import inspect

from PySide6.QtWidgets import QPushButton
from test_redesign_ui import child, harness  # noqa: F401  (the fixture is re-exported on purpose)

from gamedock.ui import components_view


def _params(func) -> list[str]:
    return list(inspect.signature(func).parameters)


def test_slot_signatures_are_the_contract():
    assert _params(components_view.SoftwarePage.__init__) == ["self", "service", "language", "parent"]
    assert _params(components_view.SoftwarePage.refresh) == ["self"]
    assert _params(components_view.GameSoftwareSection.__init__) == [
        "self", "service", "game_id", "language", "parent"]
    assert _params(components_view.GameSoftwareSection.refresh) == ["self", "game"]


def test_software_entry_shows_now_that_the_page_has_content(harness, qtbot):
    h = harness(games=1)
    nav = child(h.window, QPushButton, "softwareNavButton")
    assert components_view.SoftwarePage.READY is True  # #13 filled the page
    assert not nav.isHidden()


def test_software_entry_is_hidden_while_the_page_is_not_ready(harness, qtbot, monkeypatch):
    monkeypatch.setattr(components_view.SoftwarePage, "READY", False)
    h = harness(games=1)
    assert child(h.window, QPushButton, "softwareNavButton").isHidden()


def test_software_entry_shows_and_opens_its_page_when_ready(harness, qtbot, monkeypatch):
    monkeypatch.setattr(components_view.SoftwarePage, "READY", True)
    calls = []
    monkeypatch.setattr(components_view.SoftwarePage, "refresh", lambda self: calls.append("refresh"))
    h = harness(games=1)
    nav = child(h.window, QPushButton, "softwareNavButton")
    assert not nav.isHidden()
    nav.click()
    assert h.window.views.currentWidget() is h.window.software_page
    assert h.window.view_title.text() == "Software"
    assert calls == ["refresh"]
    h.window.show_library()
    assert h.window.views.currentWidget() is h.window.pages and not nav.isChecked()


def test_the_game_section_starts_hidden_and_follows_the_record(qtbot):
    section = components_view.GameSoftwareSection(object(), "g1")
    qtbot.addWidget(section)
    assert section.isHidden() and section.game_id == "g1"
    section.refresh({"id": "g2"})
    assert section.game_id == "g2"
