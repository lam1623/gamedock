"""#19: one real classification pass on a copy of the owner's catalog (real Steam, the app's own code and pace).

Copies gamedock.db and catalog/catalog.sqlite3 with the sqlite backup API into ``--state`` (never touches
``~/.local/share/gamedock``), runs ``CatalogService.classify`` with progress, and reports time, requests, bytes,
the database growth, coverage, the facet counts and timings of the new queries; ``--cut N`` cancels after N
store pages and resumes, to show the resume on real data. Usage:
PYTHONPATH=src python docs/evidence/2026-11-11-facets/facets-realpass.py --state DIR [--cut N]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import threading
import time
from pathlib import Path

from gamedock import catalog_http
from gamedock.catalog import CatalogService

HERE = Path(__file__).resolve().parent
SOURCE = Path.home() / ".local/share/gamedock"

parser = argparse.ArgumentParser()
parser.add_argument("--state", type=Path, required=True)
parser.add_argument("--cut", type=int, default=0)
args = parser.parse_args()
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    src, dst = SOURCE / rel, args.state / rel
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(src.as_uri() + "?mode=ro", uri=True) as a, sqlite3.connect(dst) as b:
            a.backup(b)

received = {"bytes": 0, "requests": 0}
real_fetch = catalog_http.fetch_bytes


def counting_fetch(url, limit, **kwargs):
    data, final = real_fetch(url, limit, **kwargs)
    received["bytes"] += len(data)
    received["requests"] += 1
    return data, final


catalog_http.fetch_bytes = counting_fetch
db = args.state / "catalog/catalog.sqlite3"


def size() -> int:
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return db.stat().st_size


svc = CatalogService(args.state)
before_size = size()
lines: list[str] = []
last = {"t": 0.0}


def progress(info):
    now = time.monotonic()
    if info["step"] != "store" or now - last["t"] > 10 or info["done"] == info["total"]:
        last["t"] = now
        line = f"{time.strftime('%H:%M:%S')} {info['step']} {info['done']}/{info['total']}"
        lines.append(line)
        print(line, flush=True)


report: dict = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
t0 = time.monotonic()
if args.cut:
    cancel = threading.Event()

    def cutting(info):
        progress(info)
        if info["step"] == "store" and info["done"] >= args.cut * 1000:
            cancel.set()

    try:
        svc.classify(progress=cutting, cancel=cancel)
    except Exception as exc:  # noqa: BLE001 - the cut is the point
        report["cut"] = {"error": str(exc), "next": svc.store.meta("facets_pass_next"),
                         "seconds": round(time.monotonic() - t0, 1)}
    svc = CatalogService(args.state)  # a new process would read the same database
result = svc.classify(progress=progress)
report["seconds"] = round(time.monotonic() - t0, 1)
report["result"] = result
report["received"] = dict(received)
report["db_bytes_before"] = before_size
report["db_bytes_after"] = size()
with sqlite3.connect(db) as conn:
    report["rows"] = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("steam_apps", "steam_facets", "steam_matches", "games")}
    report["matched_games"] = conn.execute(
        "SELECT COUNT(*) FROM games g LEFT JOIN steam_matches sm ON sm.key = g.key AND sm.appid != ''"
        " WHERE COALESCE(NULLIF(g.art_appid, ''), sm.appid, '') != ''").fetchone()[0]
for label, call in (
        ("facets_all", lambda: svc.facets("")),
        ("search_recent", lambda: svc.search_games("")),
        ("search_genre", lambda: svc.search_games("", genre="19")),
        ("search_newest", lambda: svc.search_games("", sort="newest")),
        ("search_rating", lambda: svc.search_games("", sort="rating")),
        ("search_developer", lambda: svc.search_games("", sort="developer")),
        ("search_none", lambda: svc.search_games("", genre="none")),
        ("facets_query", lambda: svc.facets("simulator", decade="2020"))):
    t1 = time.monotonic()
    out = call()
    report.setdefault("timings_ms", {})[label] = round((time.monotonic() - t1) * 1000, 1)
    if label == "facets_all":
        report["facets_all"] = {"total": out["total"], "unclassified": out["unclassified"],
                                "genres": [(g["es"], g["count"]) for g in out["genres"]],
                                "decades": [(d["id"], d["count"]) for d in out["decades"]],
                                "tags_top20": [(g["es"], g["count"]) for g in out["tags"][:20]],
                                "tags_with_names": len(out["tags"])}
    elif label.startswith("search"):
        report.setdefault("totals", {})[label] = out["total"]
page = svc.get_game("satisfactory")
report["satisfactory"] = {k: page.get(k) for k in ("year", "developers", "genre_tags", "rating")}
report["progress"] = lines[-40:]
(args.state.parent / "realpass.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(json.dumps({k: v for k, v in report.items() if k != "progress"}, ensure_ascii=False, indent=1))
