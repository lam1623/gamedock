"""What keeping the compared features between rankings would cost and save, on a copy of the owner's catalog.
Usage: python feat_mem.py <state> <src tree>"""
from __future__ import annotations

import gc
import sys
import time
import tracemalloc
from pathlib import Path

state, tree = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, tree)
from gamedock import recommend  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402

svc = CatalogService(state)
svc.search_games("", limit=1)
query = (f"{svc._FEATURE_SELECT} WHERE g.genres NOT IN ('', '[]') OR si.appid IS NOT NULL"
         " OR sf.appid IS NOT NULL OR g.key IN (SELECT key FROM marks)")
gc.collect()
tracemalloc.start()
t0 = time.perf_counter()
with svc.store.connect() as conn:
    rows = conn.execute(query).fetchall()
t1 = time.perf_counter()
found = {row["key"]: svc._features(row) for row in rows}
t2 = time.perf_counter()
del rows
gc.collect()
current, _peak = tracemalloc.get_traced_memory()
print(f"rows {t1 - t0:.3f} s, features {t2 - t1:.3f} s, kept features: {len(found)} games, {current / 1e6:.1f} MB")
marks = svc.marks()
marked = {k: (m, found[k]) for k, m in marks.items() if k in found}
t3 = time.perf_counter()
recommend.rank({k: f for k, f in found.items() if k not in marks}, marked, 200)
t4 = time.perf_counter()
print(f"rank alone {t4 - t3:.3f} s")
t5 = time.perf_counter()
del found
t6 = time.perf_counter()
print(f"freeing the features: {(t6 - t5) * 1000:.1f} ms in one go")
