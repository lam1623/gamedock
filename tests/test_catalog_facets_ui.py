"""#19 in the UI: «Género», «Año» and «Etiquetas» beside the sort, the release, rating and developer sorts with each
card's value, the game page's genres, year and developer, and the classification's progress line.

Offscreen, on the contract fakes extended here with the real facet surface (search_games' genre/decade/tags,
facets(), classify()); nothing touches the network or a real game.
"""
# ruff: noqa: F811  (the harness fixture re-exported from test_redesign_ui is used as an argument)

from __future__ import annotations

import threading

import pytest
from fakes_redesign import FakeCatalog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QTreeWidget
from test_redesign_ui import (  # noqa: F401  (the fixture is re-exported on purpose)
    assert_inside_and_apart,
    child,
    harness,
    settle,
)

from gamedock.ui import catalog_games, covers
from gamedock.ui.workers import supports

NAMES = {"19": ("Acción", "Action"), "599": ("Simulación", "Simulation"), "21": ("Aventura", "Adventure"),
         "1662": ("Supervivencia", "Survival"), "7332": ("Construcción de bases", "Base Building"),
         "1667": ("Terror", "Horror")}
GENRE_IDS = ("19", "599", "21", "1667")


class FacetCatalog(FakeCatalog):
    """The fake catalog with #19's facets: per game tags, first-release year, rating and developer."""

    def __init__(self, root, *, count: int = 8) -> None:
        super().__init__(root, count=count)
        self.facet_calls: list[dict] = []
        self.classify_calls = 0
        self.status: dict | None = None  # a classification another service runs (classify_status)
        self.classify_gate: threading.Event | None = None
        plan = [(["599", "7332", "1662"], 2019, 9, 97, 237502, "Coffee Stain Studios"),
                (["19", "21"], 2023, 8, 88, 1234, "Remedy Entertainment"),
                (["599", "21"], 2016, 9, 98, 600000, "ConcernedApe"),
                (["19", "1667", "1662"], 2014, 7, 75, 5000, "Bloober Team"),
                ([], 0, 0, 0, 0, ""),
                (["599"], 2008, 6, 70, 300, "Arc System Works")]
        for index, game in enumerate(self._games.values()):
            tags, year, score, percent, reviews, developer = plan[index % len(plan)]
            game.update(_tags=tags, _year=year, _rating={"score": score, "percent": percent, "reviews": reviews}
                        if reviews else None, _developer=developer)

    def _keep(self, game, genre, decade, tags) -> bool:
        genres = [t for t in game["_tags"] if t in GENRE_IDS]
        if genre == "none" and genres or genre and genre != "none" and genre not in game["_tags"]:
            return False
        if decade == "none" and game["_year"] or decade and decade != "none" and (
                not game["_year"] or str(game["_year"] // 10 * 10) != decade):
            return False
        return set(tags) <= set(game["_tags"])

    def search_games(self, query: str = "", *, sort: str = "recent", offset: int = 0,
                     limit: int = 60, filter: str = "all", genre: str = "", decade: str = "",
                     tags=()) -> dict:
        games = [g for g in self._games.values() if query.casefold() in g["title"].casefold()
                 and self._keep(g, genre, decade, tags)]
        if sort in ("newest", "oldest"):
            games.sort(key=lambda g: (not g["_year"], -g["_year"] if sort == "newest" else g["_year"]))
        elif sort == "rating":
            games.sort(key=lambda g: (g["_rating"] is None, -((g["_rating"] or {}).get("score", 0)),
                                      -((g["_rating"] or {}).get("reviews", 0))))
        elif sort == "developer":
            games.sort(key=lambda g: (not g["_developer"], g["_developer"].casefold()))
        elif sort == "az":
            games.sort(key=lambda g: g["title"].casefold())
        cards = []
        for game in games[offset:offset + limit]:
            card = self._card(game)
            if sort in catalog_games.FACET_SORTS:
                card.update(year=game["_year"], rating=game["_rating"], developer=game["_developer"])
            cards.append(card)
        return {"total": len(games), "items": cards}

    def facets(self, query: str = "", *, filter: str = "all", genre: str = "", decade: str = "", tags=()) -> dict:
        self.facet_calls.append({"query": query, "genre": genre, "decade": decade, "tags": list(tags)})
        games = [g for g in self._games.values() if query.casefold() in g["title"].casefold()]
        out = {"genres": {}, "decades": {}, "tags": {}, "unclassified": {"genre": 0, "decade": 0},
               "any": {"genre": 0, "decade": 0}, "total": 0}
        for game in games:
            if self._keep(game, "", decade, tags):
                out["any"]["genre"] += 1
                genres = [t for t in game["_tags"] if t in GENRE_IDS]
                for g in genres:
                    out["genres"][g] = out["genres"].get(g, 0) + 1
                out["unclassified"]["genre"] += not genres
            if self._keep(game, genre, "", tags):
                out["any"]["decade"] += 1
                if game["_year"]:
                    d = str(game["_year"] // 10 * 10)
                    out["decades"][d] = out["decades"].get(d, 0) + 1
                else:
                    out["unclassified"]["decade"] += 1
            if self._keep(game, genre, decade, tags):
                out["total"] += 1
                for t in game["_tags"]:
                    out["tags"][t] = out["tags"].get(t, 0) + 1

        def entry(tag, count):
            return {"id": tag, "es": NAMES[tag][0], "en": NAMES[tag][1], "count": count}

        out["genres"] = sorted((entry(g, n) for g, n in out["genres"].items()), key=lambda e: -e["count"])
        out["decades"] = [{"id": d, "count": n} for d, n in sorted(out["decades"].items(), reverse=True)]
        out["tags"] = sorted((entry(t, n) for t, n in out["tags"].items()), key=lambda e: -e["count"])
        return out

    def get_game(self, key: str) -> dict:
        page = super().get_game(key)
        game = self._games[key]
        page.update(year=game["_year"], developers=[game["_developer"]] if game["_developer"] else [],
                    rating=game["_rating"], genre_tags=[{"id": t, "es": NAMES[t][0], "en": NAMES[t][1]}
                                                        for t in game["_tags"] if t in GENRE_IDS])
        return page

    def classify_status(self) -> dict | None:
        return dict(self.status) if self.status else None

    def classify(self, progress=None, cancel=None) -> dict:
        self.classify_calls += 1
        if progress is not None:
            progress({"phase": "facets", "step": "store", "done": 5000, "total": 137415, "message": ""})
        if self.classify_gate is not None:
            while not self.classify_gate.wait(0.01):
                if cancel is not None and cancel.is_set():
                    from gamedock.errors import GameDockError
                    raise GameDockError("Cancelado")
        if progress is not None:
            progress({"phase": "facets", "step": "done", "done": 1, "total": 1, "message": ""})
        return {"pages": 1, "apps": 5000, "matched": 3, "described": 3, "requests": 2, "complete": True,
                "busy": False, "errors": []}


def facet_harness(harness, *, count: int = 8, language: str = "es", size=(1440, 900), auto: bool = False):
    h = harness(games=0, catalog_count=1, language=language, size=size)
    h.catalog = FacetCatalog(h.catalog.root.parent / "facets", count=count)
    h.window.catalog_service_factory = lambda: h.catalog
    h.service._settings["auto_refresh_catalog"] = auto
    return h


def open_catalog(qtbot, h):
    child(h.window, QPushButton, "catalogNavButton").click()
    panel = h.window.catalog_panel
    qtbot.waitUntil(lambda: panel.grid.count() > 0 and all(
        panel.grid.item(r).data(covers.KIND_ROLE) != "skeleton" for r in range(panel.grid.count())), timeout=5000)
    qtbot.waitUntil(lambda: bool(h.catalog.facet_calls), timeout=3000)
    settle()
    return panel


def titles(panel) -> list[str]:
    return [panel.grid.item(r).text().split("\n")[0] for r in range(panel.grid.count())]


def captions(panel) -> list[str]:
    return [panel.grid.item(r).text().split("\n")[1] for r in range(panel.grid.count())]


def wait_results(qtbot, panel, calls_before: int, h) -> None:
    qtbot.waitUntil(lambda: len(h.catalog.facet_calls) > calls_before, timeout=3000)
    qtbot.waitUntil(lambda: not panel._runner.any_busy("search:"), timeout=3000)
    settle()


def menu_texts(menu) -> list[str]:
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def trigger(menu, label: str) -> None:
    action = next(a for a in menu.actions() if a.text().split("\t")[0] == label)
    action.trigger()


# --- the toolbar ---------------------------------------------------------------------------------------


def test_the_toolbar_offers_genre_year_tags_and_the_new_sorts(harness, qtbot):
    h = facet_harness(harness)
    panel = open_catalog(qtbot, h)
    genre = child(panel, QPushButton, "catalogGenreButton")
    decade = child(panel, QPushButton, "catalogDecadeButton")
    tags = child(panel, QPushButton, "catalogTagsButton")
    assert (genre.text(), decade.text(), tags.text()) == ("Género", "Año", "Etiquetas")
    assert all(b.isVisible() and not b.isChecked() for b in (genre, decade, tags))
    assert [panel.sort.itemText(i) for i in range(panel.sort.count())] == [
        "Más recientes", "A-Z", "Lanzamiento: más nuevos", "Lanzamiento: más antiguos", "Mejor valorados",
        "Desarrollador"]
    for widget in (genre, decade, tags, panel.sort):  # every control reachable by keyboard
        assert widget.focusPolicy() & Qt.FocusPolicy.TabFocus


def test_without_the_facet_api_the_toolbar_stays_as_before(harness, qtbot):
    h = harness(games=0, catalog_count=4)
    assert not supports(h.catalog, "facets")
    child(h.window, QPushButton, "catalogNavButton").click()
    panel = h.window.catalog_panel
    qtbot.waitUntil(lambda: panel.grid.count() > 0, timeout=5000)
    assert not child(panel, QPushButton, "catalogGenreButton").isVisible()
    assert panel.sort.count() == 2


def test_a_genre_is_one_choice_with_counts_and_todos_returns(harness, qtbot):
    h = facet_harness(harness, count=12)
    panel = open_catalog(qtbot, h)
    genre = child(panel, QPushButton, "catalogGenreButton")
    texts = menu_texts(panel.genre_menu)
    assert texts[0] == "Todos\t12"
    assert texts[-1] == "Sin clasificar\t2"  # the game without tags (twice in 12): never lost
    assert "Simulación\t6" in texts and "Acción\t4" in texts
    before = len(h.catalog.facet_calls)
    trigger(panel.genre_menu, "Simulación")
    wait_results(qtbot, panel, before, h)
    assert genre.text() == "Simulación" and genre.isChecked()
    assert len(titles(panel)) == 6
    assert child(panel, QLabel, "catalogCount").text() == "6 juegos"
    assert h.catalog.facet_calls[-1]["genre"] == "599"
    checked = [a.text() for a in panel.genre_menu.actions() if a.isChecked()]
    assert checked == ["Simulación\t6"]
    before = len(h.catalog.facet_calls)
    trigger(panel.genre_menu, "Sin clasificar")
    wait_results(qtbot, panel, before, h)
    assert genre.text() == "Sin clasificar" and len(titles(panel)) == 2
    before = len(h.catalog.facet_calls)
    trigger(panel.genre_menu, "Todos")
    wait_results(qtbot, panel, before, h)
    assert genre.text() == "Género" and not genre.isChecked() and len(titles(panel)) == 12


def test_decades_combine_with_the_genre_and_the_search(harness, qtbot):
    h = facet_harness(harness, count=12)
    panel = open_catalog(qtbot, h)
    decade = child(panel, QPushButton, "catalogDecadeButton")
    texts = menu_texts(panel.decade_menu)
    assert texts[0] == "Todos\t12" and texts[-1] == "Sin clasificar\t2"
    assert texts[1:-1] == ["2020-2029\t2", "2010-2019\t6", "2000-2009\t2"]
    before = len(h.catalog.facet_calls)
    trigger(panel.decade_menu, "2010-2019")
    wait_results(qtbot, panel, before, h)
    assert decade.text() == "2010-2019" and decade.isChecked() and len(titles(panel)) == 6
    # the genre counts follow the decade chosen
    assert "Simulación\t4" in menu_texts(panel.genre_menu)
    before = len(h.catalog.facet_calls)
    trigger(panel.genre_menu, "Acción")
    wait_results(qtbot, panel, before, h)
    assert len(titles(panel)) == 2
    assert child(panel, QLabel, "catalogCount").text() == "2 juegos"
    first = titles(panel)[0]
    before = len(h.catalog.facet_calls)
    panel.search_input.setText(first)
    wait_results(qtbot, panel, before, h)
    assert titles(panel) == [first] and h.catalog.facet_calls[-1]["decade"] == "2010"


def test_tags_are_found_by_name_and_all_must_match(harness, qtbot):
    h = facet_harness(harness, count=12)
    panel = open_catalog(qtbot, h)
    button = child(panel, QPushButton, "catalogTagsButton")
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    picker = panel.tag_picker
    qtbot.waitUntil(picker.isVisible, timeout=2000)
    tree = child(picker, QTreeWidget, "catalogTagList")
    rows = [(tree.topLevelItem(i).text(0), tree.topLevelItem(i).text(1)) for i in range(tree.topLevelItemCount())]
    assert rows[0] == ("Simulación", "6")  # the most frequent first, each with its count
    find = child(picker, QLineEdit, "catalogTagFind")
    find.setText("superviv")
    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == ["Supervivencia"]
    before = len(h.catalog.facet_calls)
    tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
    wait_results(qtbot, panel, before, h)
    assert button.text() == "Supervivencia" and button.isChecked() and len(titles(panel)) == 4
    find.setText("simulacion")  # accents do not matter
    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == ["Simulación"]
    before = len(h.catalog.facet_calls)
    tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
    wait_results(qtbot, panel, before, h)
    assert button.text() == "Etiquetas (2)"
    assert sorted(h.catalog.facet_calls[-1]["tags"]) == ["1662", "599"]
    assert len(titles(panel)) == 2  # only the games carrying both
    picker.hide()
    before = len(h.catalog.facet_calls)
    picker.set_chosen([], emit=True)
    wait_results(qtbot, panel, before, h)
    assert button.text() == "Etiquetas" and not button.isChecked() and len(titles(panel)) == 12


def test_cards_show_the_value_they_are_sorted_by(harness, qtbot):
    h = facet_harness(harness, count=6)
    panel = open_catalog(qtbot, h)
    for index, expected in ((2, ["2023", "2019", "2016", "2014", "2008", "Sin año"]),
                            (3, ["2008", "2014", "2016", "2019", "2023", "Sin año"]),
                            (4, ["98 % · 600.000 reseñas", "97 % · 237.502 reseñas", "88 % · 1.234 reseñas",
                                 "75 % · 5.000 reseñas", "70 % · 300 reseñas", "Sin reseñas"]),
                            (5, ["Arc System Works", "Bloober Team", "Coffee Stain Studios", "ConcernedApe",
                                 "Remedy Entertainment", "Sin desarrollador"])):
        before = len(h.catalog.facet_calls)
        panel.sort.setCurrentIndex(index)
        wait_results(qtbot, panel, before, h)
        assert captions(panel) == expected, panel.sort.currentText()
    before = len(h.catalog.facet_calls)
    panel.sort.setCurrentIndex(0)  # back to Más recientes: the release label and date again
    wait_results(qtbot, panel, before, h)
    assert all(c.startswith("v1.3") for c in captions(panel))


def test_para_ti_keeps_the_choices_waiting(harness, qtbot):
    h = facet_harness(harness)
    panel = open_catalog(qtbot, h)
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    for name in ("catalogGenreButton", "catalogDecadeButton", "catalogTagsButton"):
        button = child(panel, QPushButton, name)
        assert not button.isEnabled() and "Para ti" in button.toolTip()
    qtbot.mouseClick(child(panel, QPushButton, "catalogForYouButton"), Qt.MouseButton.LeftButton)
    assert child(panel, QPushButton, "catalogGenreButton").isEnabled()


def test_the_game_page_names_genres_year_and_developer_before_its_details(harness, qtbot):
    h = facet_harness(harness)
    h.catalog.delay = 0.0
    panel = open_catalog(qtbot, h)
    panel.show_game("game0")
    facts = child(panel.game_page, QLabel, "catalogGameFacts")
    qtbot.waitUntil(lambda: "Coffee Stain Studios" in facts.text(), timeout=3000)
    assert facts.text().startswith("Simulación  ·  2019  ·  Coffee Stain Studios")


def test_english_parity(harness, qtbot):
    h = facet_harness(harness, language="en")
    panel = open_catalog(qtbot, h)
    assert child(panel, QPushButton, "catalogGenreButton").text() == "Genre"
    assert child(panel, QPushButton, "catalogDecadeButton").text() == "Year"
    assert child(panel, QPushButton, "catalogTagsButton").text() == "Tags"
    assert [panel.sort.itemText(i) for i in range(2, 6)] == ["Release: newest", "Release: oldest", "Best rated",
                                                              "Developer"]
    assert menu_texts(panel.genre_menu)[0].startswith("All\t") and "Simulation\t" in " ".join(
        menu_texts(panel.genre_menu))
    assert menu_texts(panel.genre_menu)[-1].startswith("Unclassified\t")
    before = len(h.catalog.facet_calls)
    panel.sort.setCurrentIndex(4)
    wait_results(qtbot, panel, before, h)
    assert captions(panel)[0] == "98% · 600,000 reviews"
    panel.show_game("game0")
    facts = child(panel.game_page, QLabel, "catalogGameFacts")
    qtbot.waitUntil(lambda: facts.text().startswith("Simulation  ·  2019"), timeout=3000)


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("size", [(1100, 740), (1440, 900), (1920, 1080)])
def test_the_toolbar_fits_with_the_longest_choices(harness, qtbot, size, language):
    h = facet_harness(harness, language=language, size=size, count=12)
    panel = open_catalog(qtbot, h)
    before = len(h.catalog.facet_calls)
    panel.sort.setCurrentIndex(3)  # «Lanzamiento: más antiguos», the longest sort
    wait_results(qtbot, panel, before, h)
    before = len(h.catalog.facet_calls)
    trigger(panel.decade_menu, "2010-2019")
    wait_results(qtbot, panel, before, h)
    before = len(h.catalog.facet_calls)
    trigger(panel.genre_menu, "Sin clasificar" if language == "es" else "Unclassified")
    wait_results(qtbot, panel, before, h)
    widgets = [panel.search_input, panel.sort, child(panel, QPushButton, "catalogGenreButton"),
               child(panel, QPushButton, "catalogDecadeButton"), child(panel, QPushButton, "catalogTagsButton"),
               child(panel, QPushButton, "catalogForYouButton"), child(panel, QLabel, "catalogCount"),
               panel.refresh_button]
    assert_inside_and_apart(h.window, widgets)
    assert panel.search_input.width() >= 240
    # the choices sit beside the search when they fit, else on a second row
    assert panel.toolbar_rows() == {1100: 2, 1440: 2 if language == "es" else 1, 1920: 1}[size[0]]
    sort_text = panel.fontMetrics().horizontalAdvance(panel.sort.currentText())
    assert panel.sort.width() >= sort_text  # the current sort reads whole
    for button in widgets[2:5]:
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()), button.objectName()


# --- the classification ------------------------------------------------------------------------------


def test_the_first_open_classifies_with_one_progress_line(harness, qtbot, monkeypatch):
    monkeypatch.setattr(catalog_games, "CLASSIFY_DELAY_MS", 0)
    h = facet_harness(harness, auto=True)
    h.catalog.classify_gate = threading.Event()
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: h.catalog.classify_calls == 1, timeout=3000)
    note = child(panel, QLabel, "catalogSyncNote")
    qtbot.waitUntil(note.isVisible, timeout=3000)
    assert note.text() == "Clasificando con Steam: 5.000 de 137.415"
    assert panel.sync_bar.isVisible() and panel.sync_bar.maximum() == 137415
    assert panel.grid.isEnabled() and panel.search_input.isEnabled()  # the grid stays usable
    before = len(h.catalog.facet_calls)
    h.catalog.classify_gate.set()
    qtbot.waitUntil(lambda: not panel.classifying(), timeout=3000)
    qtbot.waitUntil(lambda: len(h.catalog.facet_calls) > before, timeout=3000)  # the counts are read again
    assert not note.isVisible()
    panel.search()  # once per session
    settle()
    assert h.catalog.classify_calls == 1


def test_no_automatic_classification_when_the_catalog_refresh_is_off(harness, qtbot, monkeypatch):
    monkeypatch.setattr(catalog_games, "CLASSIFY_DELAY_MS", 0)
    h = facet_harness(harness, auto=False)
    panel = open_catalog(qtbot, h)
    settle(10)
    assert h.catalog.classify_calls == 0
    # the manual refresh starts it (sync_index of a never-classified catalog carries no "facets")
    qtbot.mouseClick(panel.refresh_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: h.catalog.classify_calls == 1, timeout=3000)


def test_closing_cancels_a_running_classification(harness, qtbot, monkeypatch):
    monkeypatch.setattr(catalog_games, "CLASSIFY_DELAY_MS", 0)
    h = facet_harness(harness, auto=True)
    h.catalog.classify_gate = threading.Event()
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(panel.classifying, timeout=3000)
    panel.cancel_all()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)



def test_a_classification_started_elsewhere_shows_its_progress_and_rereads_the_games(harness, qtbot, monkeypatch):
    """Parent's review of #19: the update check's refresh classifies in its own CatalogService; the catalog showed
    nothing while that ran and kept the old games and counts after it."""
    monkeypatch.setattr(catalog_games, "CLASSIFY_WATCH_MS", 20)
    h = facet_harness(harness, auto=False)  # the panel starts no classification itself
    panel = open_catalog(qtbot, h)
    note = child(panel, QLabel, "catalogSyncNote")
    assert not note.isVisible()
    h.catalog.status = {"phase": "facets", "step": "store", "done": 5000, "total": 137415, "message": ""}
    qtbot.waitUntil(note.isVisible, timeout=3000)
    assert note.text() == "Clasificando con Steam: 5.000 de 137.415"
    assert panel.sync_bar.isVisible() and panel.sync_bar.maximum() == 137415
    before = len(h.catalog.facet_calls)
    h.catalog.status = None
    qtbot.waitUntil(lambda: not note.isVisible(), timeout=3000)
    qtbot.waitUntil(lambda: len(h.catalog.facet_calls) > before, timeout=3000)  # games and counts read again
    assert h.catalog.classify_calls == 0


def test_unchecked_tags_show_their_box(qtbot):
    """Parent's review of #19 (the child's request): the tag picker's unchecked boxes were invisible on the
    app's stylesheet, which styled only QCheckBox indicators."""
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

    from gamedock.ui import styles
    from gamedock.ui import tokens as t

    tree = QTreeWidget()
    tree.setStyleSheet(styles.STYLE_SHEET)
    tree.setHeaderHidden(True)
    tree.resize(240, 80)
    item = QTreeWidgetItem(["Supervivencia"])
    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
    item.setCheckState(0, Qt.CheckState.Unchecked)
    tree.addTopLevelItem(item)
    qtbot.addWidget(tree)
    tree.show()
    qtbot.waitExposed(tree)
    rect = tree.visualItemRect(item)
    image = tree.viewport().grab().toImage()
    edge = QColor(t.TEXT_3)
    near = 0
    for x in range(rect.left(), rect.left() + 40):
        for y in range(rect.top(), rect.bottom() + 1):
            c = image.pixelColor(x, y)
            near += abs(c.red() - edge.red()) + abs(c.green() - edge.green()) + abs(c.blue() - edge.blue()) <= 24
    assert near >= 20, near


def test_a_disabled_choice_looks_disabled(qtbot):
    """Parent's review of #19: while "Para ti" holds them, Género, Año and Etiquetas were disabled but drawn like
    live chips (the chip rule came after the general disabled rule and kept its brighter text)."""
    from PySide6.QtWidgets import QWidget

    from gamedock.ui import styles
    from gamedock.ui.widgets import push

    host = QWidget()
    host.setStyleSheet(styles.STYLE_SHEET)
    live = push("Género", "liveChip", role="chip", height=36)
    held = push("Género", "heldChip", role="chip", height=36)
    for button, x in ((live, 0), (held, 140)):
        button.setParent(host)
        button.move(x, 0)
        button.resize(120, 36)
    held.setEnabled(False)
    qtbot.addWidget(host)
    host.resize(280, 40)
    host.show()
    qtbot.waitExposed(host)

    def brightest(button) -> int:
        image = button.grab().toImage()
        return max(image.pixelColor(x, y).lightness() for x in range(image.width()) for y in range(image.height()))

    assert brightest(held) + 25 < brightest(live), (brightest(held), brightest(live))

