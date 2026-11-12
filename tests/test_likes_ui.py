"""#14 in the UI: "Me gusta" / "Me encanta" on both game pages, and "Para ti" in the catalog.

Offscreen, on the contract fakes (FakeCatalog.set_mark / marks / recommend_games / enrich_recommendations
keep the real signatures, pinned by tests/test_likes.py); nothing touches the network or a real game.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QListWidget, QPushButton
from test_redesign_ui import (  # noqa: F401  (the fixture is re-exported on purpose)
    assert_inside_and_apart,
    child,
    harness,
    open_catalog,
    settle,
)

from gamedock.ui import covers


def open_game(qtbot, h, key: str = "game1"):
    panel = open_catalog(qtbot, h)
    panel.show_game(key)
    page = panel.game_page
    qtbot.waitUntil(lambda: bool(page.findChildren(QPushButton, "versionRow")), timeout=3000)
    return panel, page


def marks_of(page, prefix: str) -> tuple[QPushButton, QPushButton]:
    return child(page, QPushButton, f"{prefix}LikeButton"), child(page, QPushButton, f"{prefix}LoveButton")


# --- the catalog game page -------------------------------------------------------------------------


def test_one_click_sets_a_mark_and_one_more_clears_it_on_the_catalog_page(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    _panel, page = open_game(qtbot, h)
    like, love = marks_of(page, "catalog")
    assert like.isVisible() and love.isVisible()
    assert not like.isChecked() and not love.isChecked()
    assert like.accessibleName() == "Me gusta" and love.accessibleName() == "Me encanta"
    qtbot.mouseClick(love, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks() == {"game1": "love"}, timeout=3000)
    assert love.isChecked() and not like.isChecked()
    qtbot.mouseClick(like, Qt.MouseButton.LeftButton)  # one mark per game: Me gusta replaces Me encanta
    qtbot.waitUntil(lambda: h.catalog.marks() == {"game1": "like"}, timeout=3000)
    assert like.isChecked() and not love.isChecked()
    qtbot.mouseClick(like, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks() == {}, timeout=3000)
    assert not like.isChecked() and not love.isChecked()


def test_the_catalog_page_shows_the_stored_mark_when_it_opens(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    h.catalog.set_mark("game2", "love")
    panel, page = open_game(qtbot, h, "game2")
    like, love = marks_of(page, "catalog")
    qtbot.waitUntil(love.isChecked, timeout=3000)
    assert not like.isChecked()
    page.back_requested.emit()
    panel.show_game("game3")
    qtbot.waitUntil(lambda: page.key() == "game3" and not love.isChecked(), timeout=3000)


def test_mark_glyphs_are_thumbs_and_heart_in_muted_ink():
    from gamedock.ui import icons
    from gamedock.ui import tokens as t

    assert icons.FILES["like"] == "thumbs-up" and icons.FILES["love"] == "heart"
    assert "sparkle" not in " ".join(icons.FILES.values())
    for name in ("like", "love"):
        assert b"currentColor" not in icons.svg(name, t.TEXT_2)


# --- the library game page ---------------------------------------------------------------------


def open_library_page(qtbot, h):
    win = h.window
    qtbot.mouseClick(child(win, QPushButton, "detailsToggle"), Qt.MouseButton.LeftButton)
    settle()
    assert win.game_page_shown()
    return win.game_page


def test_the_library_page_marks_its_catalog_game(harness, qtbot):
    h = harness(games=1, catalog_count=3)  # the library game's source_key is game0
    page = open_library_page(qtbot, h)
    like, love = marks_of(page, "library")
    qtbot.waitUntil(love.isVisible, timeout=3000)
    qtbot.mouseClick(love, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks() == {"game0": "love"}, timeout=3000)
    assert love.isChecked()
    qtbot.mouseClick(love, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks() == {}, timeout=3000)
    assert not love.isChecked() and like.isVisible()


def test_the_library_page_shows_a_mark_set_in_the_catalog(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    h.catalog.set_mark("game0", "like")
    page = open_library_page(qtbot, h)
    like, love = marks_of(page, "library")
    qtbot.waitUntil(like.isChecked, timeout=3000)
    assert not love.isChecked()


def test_a_library_game_without_a_catalog_match_shows_no_marks(harness, qtbot):
    h = harness(games=1, catalog_count=3)
    win = h.window
    game_id = win.selected_id()
    h.service.update_game(game_id, {"source_key": "", "name": "Zzz Nowhere"})
    win.reload(select_id=game_id)
    page = open_library_page(qtbot, h)
    settle(10)
    like, love = marks_of(page, "library")
    assert not like.isVisible() and not love.isVisible()


# --- Para ti in the catalog ---------------------------------------------------------------------


def captions(panel) -> dict[str, str]:
    grid: QListWidget = panel.grid
    out = {}
    for row in range(grid.count()):
        item = grid.item(row)
        if item.data(covers.KIND_ROLE) == "game":
            out[item.data(covers.KEY_ROLE)] = item.text().split("\n", 1)[-1]
    return out


def reasons(panel) -> dict[str, str]:
    """key -> the full reason of each card (its accessible text, and its tooltip, after the title)."""
    grid: QListWidget = panel.grid
    out = {}
    for row in range(grid.count()):
        item = grid.item(row)
        if item.data(covers.KIND_ROLE) == "game":
            title = item.data(covers.TITLE_ROLE)
            accessible = item.data(Qt.ItemDataRole.AccessibleTextRole)
            assert item.toolTip() == f"{title}\n{accessible.removeprefix(title + ', ')}"
            out[item.data(covers.KEY_ROLE)] = accessible.removeprefix(f"{title}, ")
    return out


def wait_reasons(qtbot, panel, prefix: str) -> dict[str, str]:
    """Every card captioned with its reason, whole when it fits the card, else «Como X» / «Similar to X»."""
    short = {"Porque": "Como ", "Because": "Similar to "}[prefix]
    qtbot.waitUntil(lambda: bool(captions(panel)) and all(
        c.startswith((prefix, short)) for c in captions(panel).values()), timeout=3000)
    return reasons(panel)


def test_para_ti_lists_recommendations_with_their_reason(harness, qtbot):
    h = harness(games=0, catalog_count=6)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    button = child(panel, QPushButton, "catalogForYouButton")
    assert button.text() == "Para ti"
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    shown = wait_reasons(qtbot, panel, "Porque")
    assert "game0" not in shown
    title = h.catalog.get_game("game0")["title"]
    assert set(shown.values()) == {f"Porque te encanta {title}"}
    # "Northwind Foundry" is too long for the whole reason on a 1440 px card: the caption keeps the name
    assert set(captions(panel).values()) == {f"Como {title}"}
    assert ("enrich",) in h.catalog.calls  # Steam data for the marks is fetched in a worker
    # one click back to every game
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: "game0" in captions(panel), timeout=3000)


def test_para_ti_says_what_to_do_when_nothing_is_marked(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    empty = child(panel, QLabel, "catalogEmptyLabel")
    qtbot.waitUntil(empty.isVisible, timeout=3000)
    assert empty.text() == "Marca juegos con Me gusta o Me encanta para ver aquí otros parecidos"
    assert "\n" not in empty.text()


def test_para_ti_leaves_out_installed_and_marked_games(harness, qtbot):
    h = harness(games=1, catalog_count=5)  # game0 is installed
    h.catalog.set_mark("game1", "like")
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    shown = wait_reasons(qtbot, panel, "Porque")
    assert "game0" not in shown and "game1" not in shown
    title = h.catalog.get_game("game1")["title"]
    assert set(shown.values()) == {f"Porque te gusta {title}"}


def test_para_ti_in_english(harness, qtbot):
    h = harness(games=0, catalog_count=4, language="en")
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    button = child(panel, QPushButton, "catalogForYouButton")
    assert button.text() == "For you"
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    title = h.catalog.get_game("game0")["title"]
    assert set(wait_reasons(qtbot, panel, "Because").values()) == {f"Because you love {title}"}
    panel.show_game("game1")
    like, love = marks_of(panel.game_page, "catalog")
    assert like.accessibleName() == "Like" and love.accessibleName() == "Love"


@pytest.mark.parametrize("size", [(1100, 740), (1440, 900), (1920, 1080)])
def test_the_toolbar_and_marks_fit_without_sideways_scroll(harness, qtbot, size):
    h = harness(games=0, catalog_count=4, size=size)
    panel = open_catalog(qtbot, h)
    button = child(panel, QPushButton, "catalogForYouButton")
    toolbar_widgets = [child(panel, type(panel.search_input), "catalogSearchInput"), panel.sort, button,
                       panel.refresh_button]
    assert_inside_and_apart(h.window, toolbar_widgets)
    panel.show_game("game1")
    page = panel.game_page
    qtbot.waitUntil(lambda: bool(page.findChildren(QPushButton, "versionRow")), timeout=3000)
    settle()
    like, love = marks_of(page, "catalog")
    assert_inside_and_apart(h.window, [like, love, page.install])
    assert page.horizontalScrollBar().maximum() == 0


def test_para_ti_says_it_is_looking_while_steam_answers(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    h.catalog.set_mark("game0", "love")
    h.catalog.enrich_seconds = 0.6
    enriched = []
    real_enrich = h.catalog.enrich_recommendations

    def enrich(*, progress=None, cancel=None):
        result = real_enrich(progress=progress, cancel=cancel)
        enriched.append(True)
        return result

    def nothing_yet(*, limit=30, cancel=None):
        return {"items": [], "marked": 1, "pending": 0 if enriched else 1, "scored": 0}

    h.catalog.enrich_recommendations = enrich
    h.catalog.recommend_games = nothing_yet
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    empty = child(panel, QLabel, "catalogEmptyLabel")
    qtbot.waitUntil(lambda: empty.isVisible() and empty.text() == "Buscando juegos parecidos a los que marcaste",
                    timeout=3000)
    qtbot.waitUntil(lambda: empty.text() == "Aún no hay juegos parecidos en el catálogo", timeout=3000)
    assert len(enriched) == 1  # the reload after Steam answered does not ask Steam again


def test_a_mark_set_on_a_page_refreshes_para_ti_on_the_way_back(harness, qtbot):
    h = harness(games=0, catalog_count=5)
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    shown = wait_reasons(qtbot, panel, "Porque")
    assert "game2" in shown
    panel.show_game("game2")
    page = panel.game_page
    qtbot.waitUntil(lambda: bool(page.findChildren(QPushButton, "versionRow")), timeout=3000)
    qtbot.mouseClick(marks_of(page, "catalog")[0], Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.marks().get("game2") == "like", timeout=3000)
    qtbot.mouseClick(child(page, QPushButton, "catalogBackButton"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: "game2" not in captions(panel) and bool(captions(panel)), timeout=3000)
    assert panel.for_you_shown() and child(panel, QPushButton, "catalogForYouButton").isChecked()
    assert h.catalog.calls.count(("enrich",)) == 2  # the new mark is looked up on Steam too


def test_closing_stops_the_steam_lookup_at_once(harness, qtbot):
    import time

    h = harness(games=0, catalog_count=3)
    h.catalog.set_mark("game0", "love")
    h.catalog.enrich_seconds = 30
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ("enrich",) in h.catalog.calls, timeout=3000)
    start = time.monotonic()
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
    assert time.monotonic() - start < 3


def test_a_reason_that_fits_the_card_is_shown_whole(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    h.catalog._games["game0"]["title"] = "Granite"
    h.catalog.set_mark("game0", "love")
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    wait_reasons(qtbot, panel, "Porque")
    assert set(captions(panel).values()) == {"Porque te encanta Granite"}


def test_the_window_gives_the_library_page_its_catalog(harness):
    h = harness(games=1, catalog_count=3)
    assert h.window.game_page.catalog_provider == h.window.catalog_service

