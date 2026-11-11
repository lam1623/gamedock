"""Coverage of "Para ti" (#14) on a COPY of the owner's catalog, before and after the real enrichment.

Copies catalog.sqlite3 (sqlite backup API, read-only source) into ``--state`` unless it is there, marks the
given games in the COPY (default: Satisfactory "Me encanta"), and prints ``recommend_games()`` before and
after one real ``enrich_recommendations()`` (Steam's keyless store APIs through GameDock's own paced,
allow-listed client: one GetItems request per 50 known apps, two store queries per marked app). Writes the
numbers to ``--out``. Never touches the owner's data, never downloads or starts anything.

Usage: PYTHONPATH=<tree>/src python likes-coverage.py --state DIR --out FILE [--mark key=love ...]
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
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock/catalog/catalog.sqlite3")
parser.add_argument("--mark", action="append", default=None, help="key=like|love (repeatable)")
args = parser.parse_args()

copy = args.state / "catalog" / "catalog.sqlite3"
if not copy.exists():
    copy.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.source.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(copy) as dst:
        src.backup(dst)

from gamedock.catalog import CatalogService  # noqa: E402

svc = CatalogService(args.state)
assert str(svc.store.path).startswith(str(args.state)), svc.store.path


def summary(result: dict) -> dict:
    return {k: result[k] for k in ("marked", "pending", "scored")} | {
        "items": len(result["items"]),
        "first": [(i["title"], i["reason_title"], i["reason_mark"], round(i["score"], 3)) for i in result["items"][:15]]}


out: dict = {"before_marks": summary(svc.recommend_games())}
for item in args.mark or ["satisfactory=love"]:
    key, mark = item.split("=", 1)
    svc.set_mark(key, mark)
out["marks"] = svc.marks()
out["before"] = summary(svc.recommend_games())
start = time.monotonic()
out["enrich"] = svc.enrich_recommendations(progress=lambda info: None)
out["enrich_seconds"] = round(time.monotonic() - start, 2)
out["after"] = summary(svc.recommend_games())
with svc.store.connect() as conn:
    out["tables"] = {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                     for name in ("steam_items", "steam_similar", "marks")}
    out["tables"]["steam_matches_with_appid"] = conn.execute(
        "SELECT COUNT(*) FROM steam_matches WHERE appid != ''").fetchone()[0]
start = time.monotonic()
svc.recommend_games()
out["recommend_seconds"] = round(time.monotonic() - start, 3)
args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False))
print(json.dumps(out, indent=1, ensure_ascii=False))
