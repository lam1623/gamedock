"""Classify a fresh copy of the owner's catalog with the installed build (real Steam, the catalog's source site
refused in-process), headless. Usage: python classify_copy.py <state dir>"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

state = Path(sys.argv[1]).resolve()
SOURCE = Path.home() / ".local/share/gamedock"
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    dst = state / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect((SOURCE / rel).as_uri() + "?mode=ro", uri=True) as s, sqlite3.connect(dst) as d:
        s.backup(d)
(state / "settings.json").write_text(json.dumps({"language": "es", "check_app_updates": False,
                                                 "auto_apply_app_updates": False, "check_game_updates": False,
                                                 "auto_refresh_catalog": False}))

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
catalog = CatalogService(state)
assert str(catalog.store.path).startswith(str(state)), catalog.store.path
print("module", gamedock.__file__, flush=True)
started = time.monotonic()
last = [0.0]


def progress(event: dict) -> None:
    if time.monotonic() - last[0] > 30:
        last[0] = time.monotonic()
        print(f"{time.monotonic() - started:6.0f}s {event}", flush=True)


for attempt in range(3):  # a pass cut by Steam resumes at its next page
    result = catalog.classify(progress=progress)
    print(f"attempt {attempt}: {json.dumps(result)[:400]}", flush=True)
    if result.get("complete"):
        break
print(f"done in {time.monotonic() - started:.0f} s", flush=True)
