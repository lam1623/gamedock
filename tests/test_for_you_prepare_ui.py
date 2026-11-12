# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)
"""#20 in the UI: "Para ti" is prepared in the background, so opening it shows the list at once.

The catalog panel asks for the ranking in a worker after the catalog's first screen, after a mark changes, after
the library changes and after a classification ends; the catalog keeps it (tests/test_for_you_whole_catalog.py).
Offscreen, on the contract fakes; nothing touches the network or a real game.
"""
from __future__ import annotations

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton
from test_redesign_ui import (  # noqa: F401  (fixture re-exported)
    child,
    harness,
    open_catalog,
    settle,
)

from gamedock.errors import GameDockError
from gamedock.ui import catalog_games


@pytest.fixture(autouse=True)
def quick_preparation(monkeypatch):
    monkeypatch.setattr(catalog_games, "FOR_YOU_PREPARE_MS", 50, raising=False)


def prepared(h) -> int:
    return h.catalog.calls.count(("recommend_games",))


def test_para_ti_is_prepared_in_the_background_once_the_catalog_opens(harness, qtbot):
    h = harness(games=0, catalog_count=6)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: prepared(h) == 1, timeout=3000)  # nobody clicked "Para ti"
    assert not panel.for_you_shown()
    assert ("enrich",) not in h.catalog.calls  # Steam is asked only when "Para ti" is opened, as before
    settle()
    qtbot.wait(200)
    assert prepared(h) == 1  # once: browsing on does not prepare it again


def test_nothing_is_prepared_while_nothing_is_marked(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    open_catalog(qtbot, h)
    qtbot.wait(300)
    assert prepared(h) == 0


def test_a_new_mark_prepares_para_ti_again(harness, qtbot):
    h = harness(games=0, catalog_count=5)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: prepared(h) == 1, timeout=3000)
    panel.show_game("game2")
    page = panel.game_page
    qtbot.waitUntil(lambda: bool(page.findChildren(QPushButton, "versionRow")), timeout=3000)
    qtbot.mouseClick(child(page, QPushButton, "catalogLikeButton"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks().get("game2") == "like", timeout=3000)
    qtbot.waitUntil(lambda: prepared(h) == 2, timeout=3000)  # while the page is still open
    assert not panel.for_you_shown()


def test_a_library_change_prepares_para_ti_again(harness, qtbot):
    h = harness(games=0, catalog_count=5)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: prepared(h) == 1, timeout=3000)
    panel.set_library([{"id": "x", "name": "Game 3", "source_key": "game3"}])  # an install finished
    qtbot.waitUntil(lambda: prepared(h) == 2, timeout=3000)


def test_a_finished_classification_prepares_para_ti_again(harness, qtbot):
    h = harness(games=0, catalog_count=5)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: prepared(h) == 1, timeout=3000)
    h.catalog.classify = lambda progress=None, cancel=None: {"described": 3, "errors": []}
    assert panel.classify()
    qtbot.waitUntil(lambda: prepared(h) == 2, timeout=3000)


def test_what_steam_answers_after_para_ti_was_left_is_prepared_too(harness, qtbot):
    """Found in the live check on the installed build: Steam's answer to "Para ti" (descriptions, look-alikes) lands
    after the reader left it, and the next opening ranked again (0.5 s on his catalog)."""
    h = harness(games=0, catalog_count=5)
    h.catalog.set_mark("game0", "love")
    h.catalog.enrich_seconds = 0.6
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: prepared(h) == 1, timeout=3000)
    button = child(panel, QPushButton, "catalogForYouButton")
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)  # shown at once; Steam is asked for the marks
    qtbot.waitUntil(lambda: ("enrich",) in h.catalog.calls and prepared(h) == 2, timeout=3000)
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)  # left before Steam answers
    assert not panel.for_you_shown()
    qtbot.waitUntil(lambda: prepared(h) == 3, timeout=3000)  # Steam answered: ranked again in the background
    assert not panel.for_you_shown()


def test_closing_while_para_ti_is_ranked_stops_at_once(harness, qtbot):
    h = harness(games=0, catalog_count=3)
    h.catalog.set_mark("game0", "love")
    started = []

    def slow(*, limit=30, cancel=None):  # a ranking that takes long, as on a large catalog
        started.append(1)
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")
            time.sleep(0.01)
        return {"items": [], "marked": 1, "pending": 0, "scored": 0}

    h.catalog.recommend_games = slow
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: bool(started), timeout=3000)
    start = time.monotonic()
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
    assert time.monotonic() - start < 1.5


def test_the_app_lets_the_ui_thread_in_often(monkeypatch):
    """#20 live check on a copy of his catalog: while "Para ti" was ranked in a worker, the UI thread's longest gap
    went from 6.6 ms to 26-32 ms at Python's default 5 ms thread switch interval, and to 15-16 ms at 1 ms; right after
    a mark on a game page, up to 113 ms at 1 ms and 80 ms at 0.5 ms (cli.UI_SWITCH_INTERVAL)."""
    import sys
    from types import SimpleNamespace

    from PySide6 import QtWidgets

    import gamedock.ui
    from gamedock import cli

    class FakeApplication:  # the real QApplication of the test session is left as it is
        @staticmethod
        def instance():
            return FakeApplication()

        def __getattr__(self, name):
            return lambda *args, **kwargs: 0

    monkeypatch.setattr(QtWidgets, "QApplication", FakeApplication)
    monkeypatch.setattr(gamedock.ui, "create_window", lambda service, language="es": SimpleNamespace(show=lambda: None))
    monkeypatch.setattr(cli, "window_icon", lambda: None)
    monkeypatch.setattr(cli, "_install_theme_icon", lambda: None)
    before = sys.getswitchinterval()
    try:
        sys.setswitchinterval(0.005)
        assert cli.open_gui(SimpleNamespace()) == 0
        assert sys.getswitchinterval() == pytest.approx(0.0005)
    finally:
        sys.setswitchinterval(before)
