"""#16: read real page headings on a copy of the owner's catalog, at most 40 reads in all, logged.

Usage: PYTHONPATH=src python docs/evidence/2026-11-11-order/read_headings.py <copy data dir> <log.json> <url>...

Each URL is read through CatalogService.details() (catalog_http: robots, public hosts only, bounded) on the COPY
given, three seconds apart. The log keeps every read (the two of the v43.15.3 page included) and refuses to go
past 40.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

LIMIT = 40


def main(data: str, log_path: str, urls: list[str]) -> None:
    log = Path(log_path)
    reads = json.loads(log.read_text()) if log.exists() else []
    svc = CatalogService(data)
    for url in urls:
        if len(reads) >= LIMIT:
            print("read budget spent")
            break
        with svc.store.connect() as conn:
            row = conn.execute("SELECT id, lastmod, label FROM entries WHERE url=?", (url,)).fetchone()
        if row is None:
            print("not in the copy:", url)
            continue
        try:
            entry = svc.details(row["id"])
            heading, error = entry["title"], ""
        except GameDockError as exc:
            heading, error = "", str(exc)
        reads.append({"url": url, "lastmod": row["lastmod"], "slug_label": row["label"], "heading": heading,
                      "error": error, "read_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        log.write_text(json.dumps(reads, indent=1, ensure_ascii=False) + "\n")
        print(len(reads), row["label"], "|", heading or error)
        time.sleep(3)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
