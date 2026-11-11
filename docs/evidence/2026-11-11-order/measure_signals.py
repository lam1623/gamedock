"""#16 measurement 1: which evidence a re-date cannot fake, measured on a copy of the owner's catalog.

Usage (read-only on the source, which is copied through the sqlite backup API first):
    PYTHONPATH=src python docs/evidence/2026-11-11-order/measure_signals.py <catalog.sqlite3> <scratch dir> <out.json>

Measures:
- site-wide re-date batches: pages per sitemap-lastmod minute over the whole catalog;
- per-game batches: runs of pages of one game whose consecutive lastmods are at most 10 minutes apart, outside
  the site-wide minutes, by run size, with what the pairs are (same release twice, or two schemes);
- the Steam build clock: build numbers (7+ digits) of build pages whose lastmod is in no batch, mapped to dates by
  the 25th percentile of each 100,000-build bucket and made monotone (a higher build is never dated earlier);
  then how far each such page's own lastmod sits from the clock.
No network, no write outside the scratch dir.
"""
from __future__ import annotations

import bisect
import collections
import json
import sqlite3
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from gamedock import catalog_titles

DAY = 86400.0


def copy(source: str, scratch: Path) -> Path:
    scratch.mkdir(parents=True, exist_ok=True)
    target = scratch / "signals-copy.sqlite3"
    target.unlink(missing_ok=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    src.backup(dst)
    dst.close()
    src.close()
    return target


def ts(lastmod: str) -> float:
    return datetime.fromisoformat(lastmod).timestamp()


def quantiles(values, points=(0.1, 0.25, 0.5, 0.75, 0.9, 0.99)) -> dict:
    values = sorted(values)
    if not values:
        return {}
    return {f"p{int(p * 100)}": values[int(p * (len(values) - 1))] for p in points}


def main(source: str, scratch: str, out: str) -> None:
    started = time.monotonic()
    path = copy(source, Path(scratch))
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, url, game_key, lastmod, version, build, title_verified FROM entries").fetchall()
    result: dict = {"source": source, "pages": len(rows), "games": len({r["game_key"] for r in rows}),
                    "title_verified": sum(1 for r in rows if r["title_verified"])}

    # site-wide batches
    per_minute = collections.Counter(r["lastmod"][:16] for r in rows)
    sizes = sorted(per_minute.values(), reverse=True)
    result["site_minutes"] = {
        "minutes": len(per_minute),
        "pages_per_minute": quantiles(per_minute.values(), (0.5, 0.9, 0.99, 0.999)),
        "top": per_minute.most_common(30),
        "by_threshold": {str(t): {"minutes": sum(1 for s in sizes if s >= t), "pages": sum(s for s in sizes if s >= t)}
                         for t in (20, 30, 40, 50, 100, 1000)},
    }
    site_batch = {minute for minute, count in per_minute.items() if count >= 30}

    # per-game runs outside the site-wide minutes
    games = collections.defaultdict(list)
    for row in rows:
        games[row["game_key"]].append(row)
    runs = collections.Counter()
    pair_kinds = collections.Counter()
    in_game_batch: set[str] = set()
    examples: dict[int, list] = collections.defaultdict(list)
    for items in games.values():
        items = sorted((r for r in items if r["lastmod"][:16] not in site_batch), key=lambda r: r["lastmod"])
        run: list = []
        for row in items + [None]:
            if row is not None and run and ts(row["lastmod"]) - ts(run[-1]["lastmod"]) <= 600:
                run.append(row)
                continue
            if len(run) >= 2:
                runs[len(run)] += 1
                if len(run) == 2:
                    a, b = (catalog_titles.release_identity(r["version"], r["build"]) for r in run)
                    pair_kinds["same release" if a == b else ("two schemes" if a[0] != b[0] else "one scheme")] += 1
                else:
                    in_game_batch.update(r["id"] for r in run)
                    if len(examples[min(len(run), 13)]) < 2:
                        examples[min(len(run), 13)].append([(r["lastmod"], r["url"].rstrip("/").rsplit("/", 1)[-1])
                                                            for r in run])
            run = [row] if row is not None else []
    result["game_runs"] = {"window_seconds": 600, "runs_by_size": dict(sorted(runs.items())),
                           "pairs": dict(pair_kinds), "pages_in_runs_of_3_or_more": len(in_game_batch),
                           "examples": {str(k): v for k, v in sorted(examples.items())}}

    # the build clock
    trusted = [r for r in rows if r["build"].isdigit() and len(r["build"]) >= 7
               and r["lastmod"][:16] not in site_batch and r["id"] not in in_game_batch]
    buckets = collections.defaultdict(list)
    for row in trusted:
        buckets[int(row["build"]) // 100_000].append(ts(row["lastmod"]))
    points = sorted((b, sorted(v)[len(v) // 4], len(v)) for b, v in buckets.items() if len(v) >= 10)
    variants = {}
    # A: running max from the lowest bucket (one late bucket lifts every higher one)
    floor, a_t = 0.0, []
    for _bucket, stamp, _n in points:
        floor = max(floor, stamp)
        a_t.append(floor)
    variants["p25_running_max"] = a_t
    # B: pool adjacent violators, weighted by pages (the least-squares monotone fit)
    blocks: list[list[float]] = []  # [sum, weight, count of buckets]
    for _bucket, stamp, n in points:
        blocks.append([stamp * n, n, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, w, c = blocks.pop()
            blocks[-1] = [blocks[-1][0] + s, blocks[-1][1] + w, blocks[-1][2] + c]
    variants["p25_isotonic"] = [s / w for s, w, c in blocks for _ in range(int(c))]
    clock_b = [b for b, _s, _n in points]
    result["build_clock"] = {"trusted_build_pages": len(trusted), "buckets_with_10_pages": len(points),
                             "variants": {}}
    for name, clock_t in variants.items():

        def clock(build: int, clock_t=clock_t) -> float:
            index = min(bisect.bisect_left(clock_b, build // 100_000), len(clock_b) - 1)
            return clock_t[index]

        residual = [(ts(r["lastmod"]) - clock(int(r["build"]))) / DAY for r in trusted]
        result["build_clock"]["variants"][name] = {
            "points_every_1m": [(b * 100_000, datetime.fromtimestamp(t).date().isoformat())
                                for b, t in zip(clock_b, clock_t, strict=True) if b % 10 == 0],
            "lastmod_minus_clock_days": {k: round(v, 1) for k, v in quantiles(residual).items()},
            "share_within_30_days": round(sum(1 for d in residual if -30 <= d <= 30) / len(residual), 3),
            "share_more_than_30_days_early": round(sum(1 for d in residual if d < -30) / len(residual), 3),
            "median_abs_days": round(statistics.median(abs(d) for d in residual), 1),
            "dates": {str(b): datetime.fromtimestamp(clock(b)).date().isoformat()
                      for b in (15256060, 17077174, 20494977, 21238897, 21554219, 22869276, 23177452, 23685521,
                                24971131)},
        }
    result["seconds"] = round(time.monotonic() - started, 2)
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: result[k] for k in ("pages", "games", "seconds")}))
    print(json.dumps(result["site_minutes"]["by_threshold"]))
    print(json.dumps(result["game_runs"]["runs_by_size"]), json.dumps(result["game_runs"]["pairs"]))
    print(json.dumps(result["build_clock"], indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
