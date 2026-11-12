"""Describe again every classified app of a copy with the worktree's code, so its tag weights are stored (what a
catalog classified by #20's build holds). Usage: python reweigh_copy.py <src state> <dst state> <src tree>"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

src, dst, tree = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    (dst / rel).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect((src / rel).as_uri() + "?mode=ro", uri=True) as s, sqlite3.connect(dst / rel) as d:
        s.backup(d)
(dst / "settings.json").write_text((src / "settings.json").read_text())
sys.path.insert(0, tree)
import gamedock  # noqa: E402
from gamedock import catalog_http  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402
from gamedock.errors import GameDockError  # noqa: E402

real_fetch = catalog_http.fetch_bytes


def guarded_fetch(url, *a, **kw):
    if "repack-games.com" in str(url):
        raise GameDockError("the source site is not contacted in this run")
    return real_fetch(url, *a, **kw)


catalog_http.fetch_bytes = guarded_fetch
svc = CatalogService(dst)
assert str(svc.store.path).startswith(str(dst)) and gamedock.__file__.startswith(tree), gamedock.__file__
with svc.store.write() as conn:
    conn.execute("UPDATE steam_facets SET tried = 0")  # described before the last pass: described again
start = time.monotonic()
result = svc.classify()
print(json.dumps(result)[:300], f"{time.monotonic() - start:.0f} s")
with svc.store.connect() as conn:
    print("steam_items:", conn.execute("SELECT COUNT(*) FROM steam_items").fetchone()[0])
