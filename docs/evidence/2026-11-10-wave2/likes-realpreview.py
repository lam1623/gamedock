"""Offscreen real-data captures for #14 (Me gusta / Me encanta and "Para ti") over COPIES of the owner's data.

Extends the redesign's realpreview.py: copies gamedock.db and catalog.sqlite3 (sqlite backup API, read-only
source) into ``--state`` unless they are there, writes a settings.json in the COPY that turns off the app and
catalog update checks (fewer requests; nothing captured depends on them), builds the real MainWindow with the
real services, then:

1. opens the catalog and Satisfactory's catalog page, clicks "Me encanta" (stored in the COPY's catalog),
   captures the page;
2. goes back, clicks "Para ti", waits for the Steam enrichment and the covers, captures the list;
3. opens the library, then Satisfactory's library page (Detalles), captures it with its mark.

Never clicks Instalar, Jugar or Preparar, never launches anything, never writes to the owner's data.
Usage: QT_QPA_PLATFORM=offscreen PYTHONPATH=<tree>/src python likes-realpreview.py --state DIR --out DIR
       [--size WxH] [--language es|en]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--state", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock")
parser.add_argument("--size", default="1440x900")
parser.add_argument("--language", default="es")
parser.add_argument("--game", default="satisfactory")
parser.add_argument("--catalog-wait", type=float, default=20.0)
parser.add_argument("--game-wait", type=float, default=15.0)
parser.add_argument("--foryou-wait", type=float, default=40.0)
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

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

import gamedock  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import covers  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402

app = QApplication([])
w, h = (int(v) for v in args.size.split("x"))
service = GameService(state)
assert str(service.data_dir).startswith(str(state)), service.data_dir
window = MainWindow(service, args.language)
window.resize(w, h)
window.show()
shots: dict[str, str] = {}
report: dict = {"module": gamedock.__file__, "size": args.size, "language": args.language}


def settle(seconds: float, until=None) -> float:
    start = time.monotonic()
    end = start + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            break
        time.sleep(0.02)
    return round(time.monotonic() - start, 2)


def grab(name: str) -> None:
    path = args.out / f"{name}-{args.size}-{args.language}.png"
    window.grab().save(str(path))
    shots[name] = str(path)


def button(parent: QWidget, name: str) -> QPushButton:
    found = parent.findChild(QPushButton, name)
    assert found is not None, name
    return found


def fits(widgets: list[QWidget]) -> dict:
    out = {}
    for widget in widgets:
        top_left = widget.mapTo(window, widget.rect().topLeft())
        out[widget.objectName()] = {"visible": widget.isVisible(), "x": top_left.x(), "y": top_left.y(),
                                    "w": widget.width(), "h": widget.height(),
                                    "inside": window.rect().contains(top_left) and top_left.x() + widget.width()
                                    <= window.width()}
    return out


t0 = time.monotonic()
settle(3.0)
button(window, "catalogNavButton").click()
workspace = window.catalog_panel
report["catalog_ready_s"] = settle(args.catalog_wait, lambda: workspace.grid.count() > 0 and all(
    workspace.grid.item(r).data(covers.KIND_ROLE) != "skeleton" for r in range(workspace.grid.count())))
workspace.show_game(args.game)
page = workspace.game_page
settle(args.game_wait, lambda: bool(page.findChildren(QPushButton, "versionRow")))
love = button(page, "catalogLoveButton")
report["mark_before"] = page.marks.mark()
if page.marks.mark() != "love":
    love.click()
catalog = window.catalog_service()
report["mark_stored_s"] = settle(10.0, lambda: catalog.marks().get(args.game) == "love")
settle(args.game_wait)
report["marks_in_copy"] = catalog.marks()
report["catalog_page"] = fits([love, button(page, "catalogLikeButton"), page.install])
report["catalog_page_hscroll"] = page.horizontalScrollBar().maximum()
grab("catalog-game-marked")

button(page, "catalogBackButton").click()
settle(1.0)
for_you = button(workspace, "catalogForYouButton")
for_you.click()


def reasons() -> list[tuple[str, str]]:
    out = []
    for row in range(workspace.grid.count()):
        item = workspace.grid.item(row)
        if item.data(covers.KIND_ROLE) == "game":
            title, _, caption = item.text().partition("\n")
            out.append((title, caption))
    return out


report["foryou_first_list_s"] = settle(args.foryou_wait, lambda: bool(reasons()) and all(
    c.startswith(("Porque", "Because", "Como ", "Similar to ")) for _t, c in reasons()))
report["foryou_enriched_s"] = settle(args.foryou_wait, lambda: not workspace._runner.is_busy("enrich"))
settle(args.foryou_wait, lambda: not workspace._art_runner.active_count and not workspace.art_queue())
settle(3.0)
report["foryou"] = reasons()[:30]
report["foryou_count"] = workspace.findChild(QLabel, "catalogCount").text()
empty = workspace.findChild(QLabel, "catalogEmptyLabel")
report["foryou_empty"] = empty.text() if empty.isVisible() else ""
report["toolbar"] = fits([workspace.search_input, workspace.sort, for_you, workspace.refresh_button])
report["recommend"] = {k: v for k, v in catalog.recommend_games().items() if k != "items"}
grab("foryou")

button(window, "libraryNavButton").click() if window.findChild(QPushButton, "libraryNavButton") else None
settle(2.0)
toggle = window.findChild(QPushButton, "detailsToggle")
if toggle is not None and toggle.isEnabled():
    toggle.click()
    lib_page = window.game_page
    settle(args.game_wait, lambda: lib_page.marks.isVisible() and lib_page.marks.mark() == "love")
    settle(3.0)
    report["library_page"] = {"game": lib_page._game.get("name"), "mark_key": lib_page.mark_key(),
                              "mark": lib_page.marks.mark(), "marks_visible": lib_page.marks.isVisible(),
                              "fits": fits(list(lib_page.marks.buttons.values()) + [lib_page.play]),
                              "hscroll": lib_page.horizontalScrollBar().maximum()}
    grab("library-game")
report["seconds"] = round(time.monotonic() - t0, 1)
report["shots"] = shots
print(json.dumps(report, ensure_ascii=False, indent=1))
(args.out / f"report-{args.size}-{args.language}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
workspace.cancel_all()
window.close()
settle(2.0)
