"""#17 measurement: misread release names in the owner's catalog, and what the fix changes.

Nothing is fetched; his catalog is only read, through the sqlite backup API, into a copy in the scratch dir.

    # 1. the order of every game, with the code on PYTHONPATH (run once with the base tree, once with this branch)
    PYTHONPATH=<tree>/src python measure_names.py dump <catalog.sqlite3> <scratch dir> <order.json> [--regrouped]
    # 2. the families under the base rule, and (given the branch's dump) which first pages change
    python measure_names.py families <base-order.json> <out.json> [<new-order.json>]

`dump` copies the catalog, opens it with CatalogService and makes the app's first catalog call (search_games), which
re-parses the stored pages when PARSER_VERSION changed and regroups every game: timed. `--regrouped` first lets the
installed build's stamp be current (as if he had opened the catalog once since the #16 update) by stamping the copy
with this tree's grouping stamp minus the parser bump; the plain run starts from his copy as it is.

`families` classifies every page by its stored version/build text with the regular expressions below (independent of
the code under test), counts games and pages per family, gives real examples, and with the branch's dump lists every
game whose first page (the card, "Recomendada", the update check) changes.
"""
from __future__ import annotations

import collections
import datetime
import json
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

DAY_BUILD = re.compile(r"(\d\d)(\d\d)(20[1-3]\d)")  # DDMMYYYY, year 2014..2039 (checked below)
DAY_DOTTED = re.compile(r"(\d\d)\.(\d\d)\.(20[1-3]\d)")  # DD.MM.YYYY
YMD_BUILD = re.compile(r"(20[1-3]\d)(\d\d)(\d\d)")  # YYYYMMDD written as a build


def day(y: str, m: str, d: str) -> datetime.date | None:
    try:
        moment = datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None
    return moment if moment.year >= 2014 else None


def slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def copy(source: str, scratch: Path) -> Path:
    data = scratch / "names-data"
    shutil.rmtree(data, ignore_errors=True)
    (data / "catalog").mkdir(parents=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(data / "catalog" / "catalog.sqlite3")
    src.backup(dst)
    dst.close()
    src.close()
    return data


def dump(source: str, scratch: str, out: str, *flags: str) -> None:
    from gamedock import catalog, catalog_titles
    from gamedock.catalog import CatalogService

    data = copy(source, Path(scratch))
    if "--reparse" in flags:  # what a PARSER_VERSION bump would cost: every stored page parsed again
        catalog_titles.PARSER_VERSION += 1
    db = data / "catalog" / "catalog.sqlite3"
    with sqlite3.connect(db) as conn:
        before = conn.execute("SELECT value FROM meta WHERE key='games_parser'").fetchone()[0]
        if "--regrouped" in flags:  # his copy as the #16 build (main 07c80b6) leaves it after one catalog open
            conn.execute("UPDATE meta SET value='2:3' WHERE key='games_parser'")
            before = "2:3"
        stale = conn.execute("SELECT COUNT(*) FROM entries WHERE parsed != ?",
                             (catalog_titles.PARSER_VERSION,)).fetchone()[0]
    result: dict = {"tree": catalog.__file__, "stamp_before": before, "stamp_after": catalog._grouping_stamp(),
                    "pages_to_reparse": stale}
    svc = CatalogService(data)
    started = time.monotonic()
    first = svc.search_games("", limit=60)
    result["first_search_games_seconds"] = round(time.monotonic() - started, 2)
    result["games"] = first["total"]
    started = time.monotonic()
    svc.search_games("", limit=60)
    result["second_search_games_seconds"] = round(time.monotonic() - started, 3)
    with svc.store.connect() as conn:
        rows = conn.execute("SELECT id, url, game_key, lastmod, version, build, label, rank_key FROM entries "
                            "ORDER BY game_key, rank_key DESC").fetchall()
        result["pages"] = len(rows)
        batches, clock = catalog._order_evidence(conn)
    false_dates, ymd_days = [], []
    for r in rows:
        m = DAY_BUILD.fullmatch(r["build"])
        when = catalog._clock_date(clock, r["build"]) if r["build"] else None
        if m and day(m.group(3), m.group(2), m.group(1)) and when is not None:
            false_dates.append([slug(r["url"]), time.strftime("%Y-%m-%d", time.gmtime(when))])
        m = YMD_BUILD.fullmatch(r["build"])
        if m and day(*m.groups()) and when is not None and r["lastmod"][:10] < time.strftime(
                "%Y-%m-%d", time.gmtime(when - 60 * 86400)):  # posted 60+ days before the clock dates its build
            ymd_days.append([slug(r["url"]), r["lastmod"][:10], time.strftime("%Y-%m-%d", time.gmtime(when))])
    result["day_builds_dated_by_the_clock"] = {"pages": len(false_dates), "examples": false_dates[:12]}
    result["ymd_builds_posted_before_their_clock_date"] = {"pages": len(ymd_days), "examples": ymd_days[:12]}
    games: dict[str, list] = collections.defaultdict(list)
    for r in rows:
        games[r["game_key"]].append([slug(r["url"]), r["version"], r["build"], r["label"], r["lastmod"],
                                     r["rank_key"].split()[1] if r["rank_key"].startswith("1 ") else ""])
    result["order"] = games
    Path(out).write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    print(json.dumps({k: v for k, v in result.items() if k != "order"}, indent=1))


def counters(dotted: list[str]) -> list[int]:
    """The last numeric part of the game's dotted versions with three or more numeric parts (a build counter)."""
    return [int(re.findall(r"\d+", v)[-1]) for v in dotted if len(re.findall(r"\d+", v)) >= 3]


def classify(pages: list[list]) -> dict[str, list[str]]:
    """family -> slugs of this game's pages in it, under the base reading of their names."""
    out: dict[str, list[str]] = collections.defaultdict(list)
    dotted = [p[1] for p in pages if "." in p[1] and p[1][:1].isdigit() and not DAY_DOTTED.fullmatch(p[1])]
    count = counters(dotted)
    majors = {v.split(".")[0] for v in dotted}
    for name, version, build, *_rest in pages:
        if build:
            m = DAY_BUILD.fullmatch(build)
            if m and day(m.group(3), m.group(2), m.group(1)):
                out["day_build"].append(name)
            m = YMD_BUILD.fullmatch(build)
            if m and day(*m.groups()):
                out["ymd_shaped_build"].append(name)
            continue
        m = DAY_BUILD.fullmatch(version)
        if m and day(m.group(3), m.group(2), m.group(1)):
            out["day_number"].append(name)
            continue
        m = DAY_DOTTED.fullmatch(version)
        if m and day(m.group(3), m.group(2), m.group(1)):
            out["day_dotted"].append(name)
            continue
        bare = re.fullmatch(r"(\d+)[a-z]*", version)
        two = re.fullmatch(r"(\d+)\.(\d{4,})[a-z]*", version)
        if bare and re.fullmatch(r"(19|20)\d{6}", version):  # a date-named release (v20250503): read right already
            continue
        digits = bare.group(1) if bare else two.group(2) if two else ""
        lead = two.group(1) if two else ""
        if digits and len(digits) >= 3 and count and min(count) / 2 <= int(digits) <= max(count) * 2 \
                and (bare or lead in majors):
            out["counter_number" if bare else "counter_two_part"].append(name)
        elif bare and dotted:
            out["number_beside_dotted"].append(name)
    return out


def families(base: str, out: str, new: str = "") -> None:
    old = json.loads(Path(base).read_text())
    fresh = json.loads(Path(new).read_text()) if new else None
    result: dict = {"base_dump": {k: v for k, v in old.items() if k != "order"}}
    if fresh:
        result["branch_dump"] = {k: v for k, v in fresh.items() if k != "order"}
    stats: dict[str, dict] = {}
    for key, pages in old["order"].items():
        found = classify(pages)
        first = pages[0][0]
        for family, names in found.items():
            entry = stats.setdefault(family, {"games": 0, "pages": 0, "base_first_page_in_family": 0, "examples": []})
            entry["games"] += 1
            entry["pages"] += len(names)
            entry["base_first_page_in_family"] += first in names
            if len(entry["examples"]) < 12:
                entry["examples"].append({"game": key, "pages": names[:4], "base_first": first})
    result["families"] = stats
    if fresh:
        changed = []
        reasons = collections.Counter()
        for key, pages in old["order"].items():
            now = fresh["order"].get(key)
            if not now or now[0][0] == pages[0][0]:
                continue
            found = classify(pages)
            touched = sorted(f for f, names in found.items() if pages[0][0] in names or now[0][0] in names)
            reasons[",".join(touched) or "order of the other pages (evidence moved)"] += 1
            changed.append({"game": key, "pages": len(pages), "families": touched,
                            "old": pages[0][:5] + [pages[0][5]], "new": now[0][:5] + [now[0][5]],
                            "old_place_now": [p[0] for p in now].index(pages[0][0]) + 1})
        result["changed_first_page"] = len(changed)
        result["changed_by_family"] = dict(reasons)
        changed.sort(key=lambda e: e["game"])
        result["changed"] = changed
    text = json.dumps({k: v for k, v in result.items() if k != "changed"}, indent=1, ensure_ascii=False)
    if fresh:
        lines = ",\n".join("  " + json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in result["changed"])
        text = text[:-2] + ',\n "changed": [\n' + lines + "\n ]\n}"
    Path(out).write_text(text + "\n")
    json.loads(Path(out).read_text())
    print(json.dumps({k: (v if k != "families" else {f: {x: y for x, y in s.items() if x != "examples"}
                                                     for f, s in v.items()})
                      for k, v in result.items() if k != "changed"}, indent=1))


if __name__ == "__main__":
    {"dump": dump, "families": families}[sys.argv[1]](*sys.argv[2:])
