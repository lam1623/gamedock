"""Offscreen real-data captures for #19 (Género, Año, Etiquetas, the new sorts) over COPIES of the owner's data.

Builds the real MainWindow with the real services over ``--state`` (a copy made with the sqlite backup API; with
``--fresh`` the copy is made here from his data and never classified). A settings.json in the COPY turns off the
update checks and the automatic catalog refresh. The catalog's source site is never contacted: ``details`` and
``artwork`` (the repack page and its image) are replaced by a refusal in this process; card and page art come
from Steam at the app's pace. Never clicks Instalar or anything that runs a game.

Modes:
  classified  over a classified copy: the toolbar with a genre and a decade chosen, each menu open (Etiquetas with
              two tags), the grid under the release, rating and developer sorts, «Sin clasificar», a game page
  pass        over a fresh copy: starts the classification and captures its progress line, then closes (cancel)
Usage: QT_QPA_PLATFORM=offscreen PYTHONPATH=<tree>/src python facets-capture.py MODE --state DIR --out DIR
       [--size WxH] [--language es|en]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=("classified", "pass"))
parser.add_argument("--state", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock")
parser.add_argument("--size", default="1440x900")
parser.add_argument("--language", default="es")
parser.add_argument("--game", default="factorio")
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
state = args.state.resolve()
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    src_path, dst_path = args.source / rel, state / rel
    if dst_path.exists():
        continue
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(dst_path) as dst:
        src.backup(dst)
(state / "settings.json").write_text(json.dumps({
    "language": args.language, "check_app_updates": False, "auto_apply_app_updates": False,
    "check_game_updates": False, "auto_refresh_catalog": False}))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
)

import gamedock  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402
from gamedock.errors import GameDockError  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import covers  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402


def refused(*_args, **_kwargs):
    raise GameDockError("the source site is not contacted in captures")


CatalogService.details = refused  # the repack page (links, heading): never read here
CatalogService.artwork = refused  # the repack page's own image

app = QApplication([])
w, h = (int(v) for v in args.size.split("x"))
service = GameService(state)
assert str(service.data_dir).startswith(str(state)), service.data_dir
window = MainWindow(service, args.language)
window.resize(w, h)
window.show()
report: dict = {"module": gamedock.__file__, "mode": args.mode, "size": args.size, "language": args.language,
                "shots": {}}
es = args.language == "es"


def settle(seconds: float, until=None) -> float:
    start = time.monotonic()
    while time.monotonic() < start + seconds:
        app.processEvents()
        if until is not None and until():
            break
        time.sleep(0.02)
    return round(time.monotonic() - start, 2)


def grab(name: str, widget=None) -> None:
    path = args.out / f"{name}-{args.size}-{args.language}.png"
    (widget or window).grab().save(str(path))
    report["shots"][name] = str(path)


def grid_text(panel, rows: int = 12) -> list[str]:
    return [panel.grid.item(r).text().replace("\n", " | ") for r in range(min(rows, panel.grid.count()))]


def idle_search(panel) -> None:
    settle(0.5)
    settle(20, lambda: not panel._runner.any_busy("search:"))
    settle(0.3)


def open_catalog():
    window.findChild(QPushButton, "catalogNavButton").click()
    settle(60, lambda: window.catalog_panel is not None and window.catalog_panel.grid.count() > 0 and all(
        window.catalog_panel.grid.item(r).data(covers.KIND_ROLE) != "skeleton"
        for r in range(window.catalog_panel.grid.count())))
    return window.catalog_panel


def choose(menu, label: str) -> None:
    action = next(a for a in menu.actions() if a.text().split("\t")[0] == label)
    action.trigger()


def show_menu(panel, button, menu, name: str) -> None:
    menu.popup(button.mapToGlobal(QPoint(0, button.height() + 4)))
    settle(0.6)
    grab(name, menu)
    report[name] = [a.text().replace("\t", " = ") for a in menu.actions() if not a.isSeparator()]
    menu.hide()
    settle(0.2)


panel = open_catalog()
t0 = time.monotonic()
if args.mode == "pass":
    report["first_results_s"] = settle(2)
    panel.classify()
    note = panel.findChild(QLabel, "catalogSyncNote")
    report["note_wait_s"] = settle(30, lambda: note.isVisible() and "Steam" in note.text() and any(
        ch.isdigit() and ch != "0" for ch in note.text().split(":")[-1]))
    settle(6)
    report["sync_note"] = note.text()
    report["grid_usable"] = panel.grid.isEnabled() and panel.grid.count() > 0
    grab("pass-running")
    panel.cancel_all()
    settle(10, lambda: not panel.is_busy())
    report["pass_next"] = window.catalog_service().store.meta("facets_pass_next")
else:
    settle(25)  # card art arrives (Steam pace)
    grab("catalog")
    report["toolbar_rows"] = panel.toolbar_rows()
    show_menu(panel, panel.genre_button, panel.genre_menu, "menu-genre")
    show_menu(panel, panel.decade_button, panel.decade_menu, "menu-decade")
    choose(panel.genre_menu, "Simulación" if es else "Simulation")
    idle_search(panel)
    choose(panel.decade_menu, "2010-2019")
    idle_search(panel)
    settle(20)
    grab("genre-decade")
    report["genre_decade"] = {"genre": panel.genre_button.text(), "decade": panel.decade_button.text(),
                              "count": panel.count_label.text(), "grid": grid_text(panel)}
    # Etiquetas with two tags chosen (found by name)
    panel.tags_button.click()
    settle(0.5)
    picker = panel.tag_picker
    find = picker.findChild(QLineEdit, "catalogTagFind")
    tree = picker.findChild(QTreeWidget, "catalogTagList")
    for name in (("Gestión de recursos", "Construcción de bases") if es else ("Resource Management", "Base Building")):
        find.setText(name.split()[0][:6])
        settle(0.3)
        for i in range(tree.topLevelItemCount()):
            if tree.topLevelItem(i).text(0) == name:
                tree.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked)
                break
        idle_search(panel)
    find.setText("")
    settle(0.5)
    grab("menu-tags", picker)
    report["tags"] = {"button": panel.tags_button.text(), "count": panel.count_label.text(),
                      "rows": [(tree.topLevelItem(i).text(0), tree.topLevelItem(i).text(1))
                               for i in range(min(12, tree.topLevelItemCount()))]}
    settle(15)
    picker.hide()
    grab("tags-grid")
    report["tags"]["grid"] = grid_text(panel)
    picker.set_chosen([], emit=True)
    idle_search(panel)
    choose(panel.decade_menu, "Todos" if es else "All")
    idle_search(panel)
    for index, name in ((2, "sort-newest"), (4, "sort-rating"), (5, "sort-developer")):
        panel.sort.setCurrentIndex(index)
        idle_search(panel)
        settle(20)
        grab(name)
        report[name] = {"sort": panel.sort.currentText(), "count": panel.count_label.text(), "grid": grid_text(panel)}
    panel.sort.setCurrentIndex(0)
    idle_search(panel)
    choose(panel.genre_menu, "Sin clasificar" if es else "Unclassified")
    idle_search(panel)
    settle(15)
    grab("unclassified")
    report["unclassified"] = {"button": panel.genre_button.text(), "count": panel.count_label.text(),
                              "grid": grid_text(panel)}
    choose(panel.genre_menu, "Todos" if es else "All")
    idle_search(panel)
    panel.show_game(args.game)
    facts = panel.game_page.findChild(QLabel, "catalogGameFacts")
    settle(20)
    grab("game-page")
    report["game_page"] = {"key": args.game, "facts": facts.text(), "title": panel.game_page.title.text()}
report["seconds"] = round(time.monotonic() - t0, 1)
(args.out / f"report-{args.mode}-{args.size}-{args.language}.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=1))
print(json.dumps(report, ensure_ascii=False, indent=1))
window.close()
settle(3)
