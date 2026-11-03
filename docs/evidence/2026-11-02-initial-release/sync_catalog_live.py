"""Index the actual public catalog and verify stored counts and library-path preservation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from gamedock.catalog import CatalogService
from gamedock.service import GameService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    library = GameService()
    fields = ("id", "exe", "prefix_path", "userdata_path")
    before = [{k: g[k] for k in fields} for g in library.list_games()]
    catalog = CatalogService(library.data_dir)
    result = catalog.sync_index(progress=lambda row: print(json.dumps(row), flush=True))
    stats = catalog.stats()
    matches = catalog.search("satisfactory", limit=10)
    detail = catalog.details(matches["items"][0]["id"]) if matches["items"] else None
    after = [{k: g[k] for k in fields} for g in library.list_games()]
    checks = [
        {"name": "Every advertised post sitemap fetched", "passed": result["complete"] and not result["errors"]},
        {"name": "Persisted count agrees with sync and search", "passed": stats["indexed"] == result["indexed"] == matches["indexed"]},
        {"name": "Existing library paths unchanged", "passed": before == after},
        {"name": "Actual Satisfactory article resolved", "passed": bool(detail and detail["title_verified"] and detail["links"])},
    ]
    report = {
        "scope": "Live public sitemap/page metadata only. No commercial game payload downloaded or executed.",
        "data_dir": str(library.data_dir), "sync": result, "stats": stats,
        "satisfactory_matches": matches, "selected_details": detail, "checks": checks,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({"report": str(args.report), "sync": result, "checks": checks}, ensure_ascii=False), flush=True)
    return 0 if all(row["passed"] for row in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
