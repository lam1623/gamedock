"""#18: time the one-time regroup through the app's first catalog call, on copies of the owner's catalog.

    PYTHONPATH=<tree>/src python regroup_timing.py <catalog.sqlite3> <scratch dir> [<stamp to set before>]

Copies the catalog through the sqlite backup API (the probe's copy), optionally stamps it as an earlier build left
it, then times CatalogService.search_games("") twice (the first call regroups every game when the stamp differs).
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from measure_names2 import copy  # noqa: E402


def main(source: str, scratch: str, stamp: str = "") -> None:
    from gamedock import catalog
    from gamedock.catalog import CatalogService

    data = copy(source, Path(scratch) / "timing")
    with sqlite3.connect(data / "catalog" / "catalog.sqlite3") as conn:
        if stamp:
            conn.execute("UPDATE meta SET value=? WHERE key='games_parser'", (stamp,))
        before = conn.execute("SELECT value FROM meta WHERE key='games_parser'").fetchone()[0]
    svc = CatalogService(data)
    started = time.monotonic()
    svc.search_games("", limit=60)
    first = round(time.monotonic() - started, 2)
    started = time.monotonic()
    svc.search_games("", limit=60)
    second = round(time.monotonic() - started, 3)
    print(json.dumps({"tree": catalog.__file__.split("/src/")[0].rsplit("/", 1)[-1], "stamp_before": before,
                      "stamp_after": catalog._grouping_stamp(), "first_call_s": first, "second_call_s": second}))


if __name__ == "__main__":
    main(*sys.argv[1:4])
