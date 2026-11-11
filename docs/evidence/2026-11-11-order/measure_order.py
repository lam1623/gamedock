"""#16 measurement 2: the one-time regroup after the update, and how the new order changes each game's first page.

Usage (the source is copied through the sqlite backup API; nothing is fetched, his data is never opened for writing):
    PYTHONPATH=src python docs/evidence/2026-11-11-order/measure_order.py <catalog.sqlite3> <scratch dir> <out.json>

1. Regroup: the copy carries the stamp of the installed build (games_parser "2:2"); the first grouped call of this
   branch regroups every game once. Timed through the real path (CatalogService.search_games, the catalog's first
   call), with the evidence pass and the per-game ranking timed apart, plus one _reparse (a page's heading read).
2. Change: for every game whose pages use more than one naming scheme, the first page under the base rule (the
   ranking of main 8ac4490, re-implemented below verbatim) and under this branch; the changed games are listed with
   the evidence that moved them.
"""
from __future__ import annotations

import collections
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from gamedock import catalog, catalog_titles
from gamedock.catalog import CatalogService


def base_rank_keys(rows) -> dict[str, str]:
    """_rank_keys of main 8ac4490 (whole schemes ranked by page count, then by their newest lastmod)."""
    identity = {r["id"]: catalog_titles.release_identity(r["version"], r["build"]) for r in rows}
    stats: dict[str, tuple] = {}
    for row in rows:
        scheme = identity[row["id"]][0]
        if scheme:
            count, newest = stats.get(scheme, (0, ""))
            stats[scheme] = (count + 1, max(newest, row["lastmod"]))
    order = sorted(stats, key=lambda scheme: (stats[scheme][0], stats[scheme][1], scheme), reverse=True)
    rank = {scheme: len(order) - index for index, scheme in enumerate(order)}
    return {r["id"]: f"{rank.get(identity[r['id']][0], 0)} {identity[r['id']][1]} {r['lastmod']} {r['id']}"
            for r in rows}


def copy(source: str, scratch: Path) -> Path:
    data = scratch / "order-data"
    shutil.rmtree(data, ignore_errors=True)
    (data / "catalog").mkdir(parents=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(data / "catalog" / "catalog.sqlite3")
    src.backup(dst)
    dst.close()
    src.close()
    return data


def slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def main(source: str, scratch: str, out: str) -> None:
    data = copy(source, Path(scratch))
    result: dict = {"source": source, "grouping_stamp_after": catalog._grouping_stamp()}
    with sqlite3.connect(data / "catalog" / "catalog.sqlite3") as conn:
        result["grouping_stamp_before"] = conn.execute(
            "SELECT value FROM meta WHERE key='games_parser'").fetchone()[0]

    # 1. the regroup, through the app's first call
    svc = CatalogService(data)
    started = time.monotonic()
    first = svc.search_games("", limit=60)
    result["regroup"] = {"first_search_games_seconds": round(time.monotonic() - started, 2),
                         "games": first["total"]}
    started = time.monotonic()
    svc.search_games("", limit=60)
    result["regroup"]["second_search_games_seconds"] = round(time.monotonic() - started, 3)
    with svc.store.connect() as conn:
        started = time.monotonic()
        batches, clock = catalog._order_evidence(conn)
        result["regroup"]["evidence_seconds"] = round(time.monotonic() - started, 3)
        result["evidence"] = {"site_batch_minutes": len(batches), "clock_buckets": len(clock[0])}
        rows = conn.execute("SELECT id, url, game_key, title_verified, lastmod, version, build, label, rank_key "
                            "FROM entries").fetchall()
    games = collections.defaultdict(list)
    for row in rows:
        games[row["game_key"]].append(row)
    started = time.monotonic()
    for items in games.values():
        catalog._rank_keys(items, batches, clock)
    result["regroup"]["rank_all_games_seconds"] = round(time.monotonic() - started, 2)
    zomboid = next(r["id"] for r in rows if slug(r["url"]) == "project-zomboid-build-23177452-free-download")
    started = time.monotonic()
    svc._reparse(zomboid)
    result["regroup"]["one_reparse_seconds"] = round(time.monotonic() - started, 3)

    # 2. first page per mixed game, base rule against this branch
    mixed = changed = 0
    examples = []
    reasons = collections.Counter()
    for key, items in games.items():
        schemes = {catalog_titles.release_identity(r["version"], r["build"])[0] for r in items} - {""}
        if len(schemes) < 2:
            continue
        mixed += 1
        old = base_rank_keys(items)
        new = {r["id"]: r["rank_key"] for r in items}
        old_first = max(items, key=lambda r: old[r["id"]])
        new_first = max(items, key=lambda r: new[r["id"]])
        if old_first["id"] == new_first["id"]:
            continue
        changed += 1
        old_in_batch = old_first["lastmod"][:16] in batches
        reason = ("old first dated by a site batch" if old_in_batch else
                  "new first dated later" if new_first["lastmod"] > old_first["lastmod"] else
                  "old first in a game batch, or the new first dated by its name or the build clock")
        reasons[reason] += 1
        examples.append({
            "game": key, "pages": len(items),
            "old": {"slug": slug(old_first["url"]), "label": old_first["label"], "lastmod": old_first["lastmod"],
                    "site_batch": old_in_batch},
            "new": {"slug": slug(new_first["url"]), "label": new_first["label"], "lastmod": new_first["lastmod"],
                    "site_batch": new_first["lastmod"][:16] in batches,
                    "evidence_date": time.strftime("%Y-%m-%d", time.gmtime(int(new_first["rank_key"].split()[1])))},
            "reason": reason,
        })
    examples.sort(key=lambda e: e["game"])
    result["mixed_games"] = mixed
    result["changed_first_page"] = changed
    result["reasons"] = dict(reasons)
    result["changed"] = examples
    head = json.dumps({k: v for k, v in result.items() if k != "changed"}, indent=1, ensure_ascii=False)
    lines = ",\n".join("  " + json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in examples)
    Path(out).write_text(head[:-2] + ',\n "changed": [\n' + lines + "\n ]\n}\n")  # one changed game per line
    json.loads(Path(out).read_text())
    print(json.dumps({k: v for k, v in result.items() if k != "changed"}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
