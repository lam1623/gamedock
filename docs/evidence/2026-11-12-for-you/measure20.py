"""Time "Para ti" on a copy of the owner's catalog and show its first screen. Usage:
python measure20.py <state> <label> [--tree <src dir>]   (without --tree: the installed build)"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

args = sys.argv[1:]
state, label = Path(args[0]).resolve(), args[1]
if "--tree" in args:
    sys.path.insert(0, args[args.index("--tree") + 1])

import gamedock  # noqa: E402
from gamedock import recommend  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402

timing: dict[str, float] = {}
real_rank = recommend.rank


def timed_rank(*a, **k):
    start = time.perf_counter()
    try:
        return real_rank(*a, **k)
    finally:
        timing["rank_s"] = round(time.perf_counter() - start, 3)


recommend.rank = timed_rank
svc = CatalogService(state)
assert str(svc.store.path).startswith(str(state))
svc.search_games("", limit=1)  # groups the games, as the catalog's first screen does
start = time.perf_counter()
first = svc.recommend_games(limit=60)
cold = round(time.perf_counter() - start, 3)
start = time.perf_counter()
again = svc.recommend_games(limit=60)
warm = round(time.perf_counter() - start, 3)
report = {
    "label": label, "module": gamedock.__file__, "marks": svc.marks(), "cold_s": cold, "warm_s": warm, **timing,
    "scored": first["scored"], "pending": first["pending"], "items": len(first["items"]),
    "same_again": [i["key"] for i in again["items"]] == [i["key"] for i in first["items"]],
    "first": [f'{i["title"]} | {i["reason_title"]} | {i["score"]}' for i in first["items"][:24]],
}
if hasattr(svc, "_for_you_stamp"):
    with svc.store.connect() as conn:
        start = time.perf_counter()
        svc._for_you_stamp(conn)
        report["stamp_s"] = round(time.perf_counter() - start, 4)
out = Path(__file__).with_name(f"measure20-{label}.json")
out.write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(json.dumps({k: v for k, v in report.items() if k != "first"}, ensure_ascii=False))
for line in report["first"][:24]:
    print("  ", line)
