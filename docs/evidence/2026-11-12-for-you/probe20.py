"""Live probe of #20: "Para ti" prepared in the background, on a build's real window over a copy of the owner's data.

  open <source state> <state> <out> <tree>   copy <source state> (sqlite backup API) into <state>; open the catalog;
        wait for the background preparation (none on a build before #20) while a 5 ms precise timer measures the
        UI thread's longest gap; open "Para ti" and time its first cards; toggle it again; mark a game from its page
        and wait for the preparation that follows; open "Para ti" again. Captures.
  restart <state> <out> <tree>               a second process on the same copy: the cold preparation, then "Para ti".
<tree> is the src dir the build must be imported from (asserted). Qt offscreen; never installs or launches anything;
the catalog's source site is refused in-process (Steam answers for real: the enrichment of a new mark asks it).
"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

mode = sys.argv[1]
import os  # noqa: E402

if os.environ.get("PROBE_SWITCH_MS"):  # experiment: the interpreter's thread switch interval
    sys.setswitchinterval(float(os.environ["PROBE_SWITCH_MS"]) / 1000)
if mode == "open":
    source, state, out, tree = (Path(a).resolve() for a in sys.argv[2:6])
    for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
        dst = state / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect((source / rel).as_uri() + "?mode=ro", uri=True) as s, sqlite3.connect(dst) as d:
            s.backup(d)
    # no update check; the automatic refresh only with PROBE_AUTO=1 (the catalog then classifies itself on open, as
    # on his first open of the new build), the index young enough that it is not synced
    (state / "settings.json").write_text(json.dumps({
        "language": "es", "check_app_updates": False, "auto_apply_app_updates": False,
        "check_game_updates": False, "auto_refresh_catalog": bool(os.environ.get("PROBE_AUTO")),
        "catalog_max_age_hours": 720}))
else:
    state, out, tree = (Path(a).resolve() for a in sys.argv[2:5])
out.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

import gamedock  # noqa: E402
from gamedock import catalog_http  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402
from gamedock.errors import GameDockError  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import covers  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402

assert gamedock.__file__.startswith(str(tree)), (gamedock.__file__, tree)
if not os.environ.get("PROBE_SWITCH_MS"):  # what cli.open_gui does on a build that sets it (#20)
    from gamedock import cli

    sys.setswitchinterval(getattr(cli, "UI_SWITCH_INTERVAL", sys.getswitchinterval()))
real_fetch = catalog_http.fetch_bytes


def guarded_fetch(url, *a, **kw):
    if "repack-games.com" in str(url):
        raise GameDockError("the source site is not contacted in this probe")
    return real_fetch(url, *a, **kw)


catalog_http.fetch_bytes = guarded_fetch
calls: list[dict] = []  # every recommend_games call: when, how long, on which thread, what it returned
original = CatalogService.recommend_games


def recorded(self, *args, **kwargs):
    entry = {"start": time.monotonic(), "thread": threading.current_thread().name, "end": None}
    calls.append(entry)
    try:
        result = original(self, *args, **kwargs)
        entry.update(scored=result.get("scored"), items=len(result.get("items") or []))
        return result
    finally:
        entry["end"] = time.monotonic()


CatalogService.recommend_games = recorded
if os.environ.get("PROBE_NO_PREPARE"):  # diagnostic: the same flow without #20's background preparation
    from gamedock.ui import catalog_games as _cg

    _cg.CatalogWorkspace._prepare_for_you = lambda self: None
app = QApplication([])
ticks: list[float] = []
timer = QTimer()
timer.setTimerType(Qt.TimerType.PreciseTimer)
timer.setInterval(5)
timer.timeout.connect(lambda: ticks.append(time.monotonic()))
service = GameService(state)
window = MainWindow(service, "es")
window.resize(1440, 900)
window.show()
report: dict = {"mode": mode, "module": gamedock.__file__, "switch_ms": sys.getswitchinterval() * 1000}


def settle(seconds: float, until=None) -> float:
    start = time.monotonic()
    while time.monotonic() < start + seconds:
        app.processEvents()
        if until is not None and until():
            break
        time.sleep(0.002)
    return round(time.monotonic() - start, 3)


def longest_gap(start: float, end: float) -> float:
    inside = [t for t in ticks if start - 0.05 <= t <= end + 0.05]
    return round(max((b - a for a, b in zip(inside, inside[1:], strict=False)), default=0.0) * 1000, 1)


settle(2.0)
catalog = window.catalog_service()
assert str(catalog.store.path).startswith(str(state)), catalog.store.path
timer.start()
window.findChild(QPushButton, "catalogNavButton").click()
panel = window.catalog_panel


def grid_ready() -> bool:
    kinds = {panel.grid.item(r).data(covers.KIND_ROLE) for r in range(panel.grid.count())}
    return bool(kinds) and "skeleton" not in kinds


def count_text() -> str:
    return panel.findChild(QLabel, "catalogCount").text()


opened = time.monotonic()
report["first_screen_s"] = settle(30, grid_ready)
first_screen_at = time.monotonic()


def prepared_after(moment: float, seconds: float) -> dict | None:
    """The first recommend_games call started after ``moment`` that is not "Para ti" being shown, once it ended."""
    def done() -> bool:
        return any(c["start"] > moment and c["end"] is not None for c in calls)
    settle(seconds, done)
    found = [c for c in calls if c["start"] > moment and c["end"] is not None]
    if not found:  # a build without the preparation: the same window's longest gap, for comparison
        return {"none": True, "ui_longest_gap_ms_next_1s": longest_gap(moment, moment + 1.0)}
    call = found[0]
    return {"started_after_s": round(call["start"] - moment, 2), "took_s": round(call["end"] - call["start"], 3),
            "thread": call["thread"], "scored": call.get("scored"),
            "ui_longest_gap_ms": longest_gap(call["start"], call["end"])}


def open_for_you() -> dict:
    before = len(calls)
    start = time.monotonic()
    panel.for_you.click()

    def shown() -> bool:
        return (grid_ready() and panel.grid.count() > 0
                and all(panel.grid.item(r).data(covers.KIND_ROLE) == "game" for r in range(min(6, panel.grid.count())))
                and "para ti" in count_text().casefold())
    took = settle(20, shown)
    new = calls[before:before + 1]
    return {"cards_after_s": took, "count": count_text(), "ranking_took_s":
            round(new[0]["end"] - new[0]["start"], 3) if new and new[0]["end"] else None,
            "ui_longest_gap_ms": longest_gap(start, start + took),
            "first": [panel.grid.item(r).text().replace("\n", " | ") for r in range(min(8, panel.grid.count()))]}


# the UI thread's longest gap with nothing of #20 running: from the first screen until the preparation starts
report["prepare"] = prepared_after(first_screen_at, 8)
if not report["prepare"].get("none"):
    start_prep = first_screen_at + report["prepare"]["started_after_s"]
    report["idle_longest_gap_ms"] = longest_gap(max(first_screen_at, start_prep - 1.5), start_prep)
else:
    report["idle_longest_gap_ms"] = longest_gap(first_screen_at, time.monotonic())
if os.environ.get("PROBE_AUTO"):  # the catalog classifies itself; the preparation follows its end
    report["classify_started_s"] = settle(30, lambda: panel.classifying())
    started = time.monotonic()
    notes: list[str] = []

    def watch() -> bool:
        note = panel.findChild(QLabel, "catalogSyncNote")
        if note is not None and note.isVisible() and note.text() and (not notes or notes[-1] != note.text()):
            notes.append(note.text())
        return not panel.classifying()

    settle(1800, watch)
    ended = time.monotonic()
    report["classify_s"] = round(ended - started, 1)
    report["classify_notes"] = notes[:2] + notes[-2:]
    report["prepare_after_classify"] = prepared_after(ended - 1.0, 20)
    with sqlite3.connect((state / "catalog/catalog.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        report["db_after_classify"] = {
            "steam_facets": db.execute("SELECT COUNT(*) FROM steam_facets").fetchone()[0],
            "steam_items": db.execute("SELECT COUNT(*) FROM steam_items").fetchone()[0]}
settle(1.0)
report["open_for_you"] = open_for_you()
window.grab().save(str(out / "para-ti.png"))
panel.for_you.click()  # off: every game again
settle(20, lambda: grid_ready() and "para ti" not in count_text().casefold())
settle(1.0)
report["open_again"] = open_for_you()
panel.for_you.click()
settle(20, lambda: grid_ready() and "para ti" not in count_text().casefold())

if mode == "open":
    # a new mark from a game page, with "Para ti" off: the preparation follows it in the background
    mark_text, mark_key = os.environ.get("PROBE_MARK", "Battlefield 4|battlefield4").split("|")
    report["mark_key"] = mark_key
    panel.search_input.setText(mark_text)
    settle(20, lambda: grid_ready() and any(panel.grid.item(r).data(covers.KEY_ROLE) == mark_key
                                            for r in range(panel.grid.count())))
    item = next(panel.grid.item(r) for r in range(panel.grid.count())
                if panel.grid.item(r).data(covers.KEY_ROLE) == mark_key)
    panel.grid.itemClicked.emit(item)
    page = panel.game_page
    settle(10, lambda: bool(page.findChildren(QPushButton, "versionRow")))
    marked_at = time.monotonic()
    page.findChild(QPushButton, "catalogLikeButton").click()
    settle(10, lambda: catalog.marks().get(mark_key) == "like")
    report["after_mark"] = {"marks": catalog.marks(), "prepare": prepared_after(marked_at, 6),
                            "gap_first_1s_ms": longest_gap(marked_at, marked_at + 1.0)}
    page.findChild(QPushButton, "catalogBackButton").click()
    settle(5, grid_ready)
    panel.search_input.setText("")
    settle(20, lambda: grid_ready() and not panel.search_input.text())
    settle(1.0)
    report["after_mark"]["open_for_you"] = open_for_you()
    window.grab().save(str(out / "para-ti-after-mark.png"))
    panel.for_you.click()  # left while Steam is asked about the new mark (its look-alikes)
    left_at = time.monotonic()
    report["after_mark"]["left_while_steam_answers"] = bool(getattr(panel, "_enriching", False))
    settle(20, lambda: grid_ready() and "para ti" not in count_text().casefold())
    settle(40, lambda: not getattr(panel, "_enriching", False))
    answered_at = time.monotonic()
    report["after_mark"]["steam_answered_after_s"] = round(answered_at - left_at, 2)
    report["after_mark"]["prepare_after_steam"] = prepared_after(answered_at - 0.5, 6)
    settle(1.0)
    report["after_mark"]["open_after_steam"] = open_for_you()
    panel.for_you.click()
    settle(20, lambda: grid_ready() and "para ti" not in count_text().casefold())

report["calls"] = [{"start_s": round(c["start"] - opened, 2), "took_s": round((c["end"] or c["start"]) - c["start"], 3),
                    "thread": c["thread"], "scored": c.get("scored")} for c in calls]
print(json.dumps(report, ensure_ascii=False, indent=1))
(out / f"report-{mode}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
panel.cancel_all()
window.close()
settle(2.0)
