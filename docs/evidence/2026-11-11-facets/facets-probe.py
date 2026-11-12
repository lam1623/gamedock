"""#19 measurement probe: can the whole Steam store be paged once and matched locally to the catalog?

Read-only network probe at the app's Steam pace (``steam_store.SHARED_BUCKET``: 1 request/s, burst 4), through
``catalog_http`` (public addresses only, bounded reads). It never touches ``~/.local/share/gamedock``: the catalog
is copied with the sqlite backup API into the scratch dir first, and the copy is only read.

Steps (each writes its part of ``facets-measurements.json`` beside this file; raw pages stay in the scratch dir):

  explore  page order of IStoreQueryService/Query under several sorts, bytes per data_request option (~30 requests)
  pass     one full Query pass into scratch/pass-<name>.jsonl (about 140 requests at 1/s)
  match    local matching of every catalog game with steam_store.match's rule (no network)
  check    40 random local matches checked against the store's own search (<= 60 requests)

Usage: PYTHONPATH=src python docs/evidence/2026-11-11-facets/facets-probe.py <step> [--name NAME]
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from gamedock import catalog_http, catalog_titles, steam_store

HERE = Path(__file__).resolve().parent
OUT = HERE / "facets-measurements.json"
SCRATCH = Path("/home/lino/AI/personal/games/.tmp/gamedock-facets")
SOURCE = Path.home() / ".local/share/gamedock/catalog/catalog.sqlite3"
API = "https://api.steampowered.com"
LIMIT = 40 * 1024 * 1024
REQUESTS = {"count": 0}


def save(part: str, value) -> None:
    data = json.loads(OUT.read_text()) if OUT.exists() else {}
    data[part] = value
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def fetch(url: str) -> tuple[bytes, float, float]:
    """(body, seconds waited in the shared bucket, transfer seconds)."""
    t0 = time.monotonic()
    steam_store.SHARED_BUCKET.take()
    t1 = time.monotonic()
    REQUESTS["count"] += 1
    body, _final = catalog_http.fetch_bytes(url, LIMIT, seconds=90)
    return body, round(t1 - t0, 2), round(time.monotonic() - t1, 2)


def query(start: int, count: int, sort=None, data_request=None, language="english") -> dict:
    q = {"start": start, "count": count,
         "filters": {"released_only": True, "type_filters": {"include_games": True}}}
    if sort is not None:
        q["sort"] = sort
    req = {"query": q, "context": {"language": language, "country_code": "US"}}
    if data_request:
        req["data_request"] = data_request
    url = f"{API}/IStoreQueryService/Query/v1/?input_json={quote(json.dumps(req, separators=(',', ':')))}"
    body, waited, seconds = fetch(url)
    response = json.loads(body).get("response") or {}
    return {"bytes": len(body), "waited": waited, "seconds": seconds,
            "total": (response.get("metadata") or {}).get("total_matching_records"),
            "ids": [i.get("appid") for i in response.get("ids") or []],
            "items": response.get("store_items") or []}


def get_items(appids, data_request, language="english") -> dict:
    req = {"ids": [{"appid": int(a)} for a in appids], "context": {"language": language, "country_code": "US"},
           "data_request": data_request}
    url = f"{API}/IStoreBrowseService/GetItems/v1/?input_json={quote(json.dumps(req, separators=(',', ':')))}"
    body, waited, seconds = fetch(url)
    items = (json.loads(body).get("response") or {}).get("store_items") or []
    return {"bytes": len(body), "waited": waited, "seconds": seconds, "items": items, "url_chars": len(url)}


FACETS = {"include_release": True, "include_tag_count": 20, "include_reviews": True}


def explore() -> None:
    out: dict = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
    # 1. which sort keeps one order across requests: the same window asked twice, and two overlapping windows
    orders = {}
    for sort in (None, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13):
        page = query(0, 20, sort, {"include_release": True})
        names = [i.get("name") for i in page["items"]]
        dates = [(i.get("release") or {}).get("steam_release_date") for i in page["items"]]
        orders[str(sort)] = {"ids": page["ids"], "names": names[:8], "dates": dates[:8],
                             "ascending_ids": page["ids"] == sorted(page["ids"]),
                             "ascending_names": names == sorted(names, key=lambda n: (n or "").casefold()),
                             "descending_dates": dates == sorted(dates, key=lambda d: -(d or 0)),
                             "ascending_dates": dates == sorted(dates, key=lambda d: d or 0)}
    out["sorts_first_20"] = orders
    # 2. stability: window [0, 1000) twice and [500, 1500) under the default and under ascending-id candidates
    stable = {}
    for sort in [None] + [int(s) for s, v in orders.items() if s != "None" and v["ascending_ids"]][:2]:
        a = query(0, 1000, sort)
        b = query(0, 1000, sort)
        c = query(500, 1000, sort)
        stable[str(sort)] = {"same_window_equal": a["ids"] == b["ids"],
                             "same_window_overlap": len(set(a["ids"]) & set(b["ids"])),
                             "shifted_overlap_expected_500": len(set(a["ids"][500:]) & set(c["ids"][:500])),
                             "shifted_in_order": a["ids"][500:] == c["ids"][:500],
                             "ids_ascending": a["ids"] == sorted(a["ids"]),
                             "seconds": [a["seconds"], b["seconds"], c["seconds"]]}
    out["stability_1000"] = stable
    # 3. bytes per data_request option, one 1,000-item page each
    sizes = {}
    for label, request in (("ids_only", None), ("names", {"include_release": False}),
                           ("release", {"include_release": True}),
                           ("release_tags20", {"include_release": True, "include_tag_count": 20}),
                           ("facets", FACETS),
                           ("facets_basic_info", {**FACETS, "include_basic_info": True})):
        page = query(0, 1000, 1 if orders.get("1", {}).get("ascending_ids") else None, request)
        sample = page["items"][0] if page["items"] else {}
        sizes[label] = {"bytes": page["bytes"], "seconds": page["seconds"], "items": len(page["items"]),
                        "item_keys": sorted(sample)}
        if label == "facets_basic_info":
            sizes[label]["sample"] = {k: sample.get(k) for k in ("appid", "name", "basic_info", "release", "reviews")}
    out["query_bytes_1000"] = sizes
    # 4. GetItems: 200 ids with basic_info only (developers), and the largest batch answered
    ids = [a for a in query(0, 1000, None)["ids"]][:400]
    for n in (200, 400):
        try:
            r = get_items(ids[:n], {"include_basic_info": True})
            out[f"getitems_basic_info_{n}"] = {"bytes": r["bytes"], "seconds": r["seconds"], "items": len(r["items"]),
                                               "url_chars": r["url_chars"], "per_app": round(r["bytes"] / max(1, n))}
        except Exception as exc:  # noqa: BLE001 - a probe reports any failure
            out[f"getitems_basic_info_{n}"] = {"error": repr(exc)}
    # 5. tag names
    for lang in ("spanish", "english"):
        body, _w, secs = fetch(f"https://store.steampowered.com/tagdata/populartags/{lang}")
        tags = json.loads(body)
        (SCRATCH / f"tags-{lang}.json").write_bytes(body)
        out[f"tags_{lang}"] = {"count": len(tags), "bytes": len(body), "seconds": secs}
    out["requests"] = REQUESTS["count"]
    save("explore", out)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:12000])


def run_pass(name: str, sort, count: int, data_request: dict) -> None:
    path = SCRATCH / f"pass-{name}.jsonl"
    t0 = time.monotonic()
    first = query(0, count, sort, data_request)
    total = first["total"]
    pages = [first]
    rows = []
    stats = {"bytes": first["bytes"], "transfer": first["seconds"], "waited": first["waited"], "requests": 1}
    with path.open("w") as fh:
        def keep(page):
            for item in page["items"]:
                fh.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
            rows.extend(page["ids"])
        keep(first)
        for start in range(count, total, count):
            page = query(start, count, sort, data_request)
            stats["bytes"] += page["bytes"]
            stats["transfer"] += page["seconds"]
            stats["waited"] += page["waited"]
            stats["requests"] += 1
            keep(page)
            print(start, len(page["ids"]), page["bytes"], page["seconds"], file=sys.stderr)
        del pages
    counts = Counter(rows)
    total_after = query(0, 1, sort)["total"]
    out = {"sort": sort, "count": count, "data_request": data_request, "total_first": total,
           "total_after": total_after, "ids": len(rows), "unique": len(counts),
           "repeated": sum(1 for v in counts.values() if v > 1), "missing_vs_total": total - len(counts),
           "seconds": round(time.monotonic() - t0, 1), **{k: round(v, 1) if isinstance(v, float) else v
                                                         for k, v in stats.items()},
           "file": str(path), "file_bytes": path.stat().st_size}
    save(f"pass_{name}", out)
    print(json.dumps(out, indent=1))


def copy_catalog() -> Path:
    dst = SCRATCH / "copy" / "catalog.sqlite3"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(SOURCE.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(dst) as out:
            src.backup(out)
    return dst


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("explore", "pass", "copy"))
    parser.add_argument("--name", default="a")
    parser.add_argument("--sort", type=int, default=None)
    parser.add_argument("--count", type=int, default=1000)
    args = parser.parse_args()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    if args.step == "explore":
        explore()
    elif args.step == "pass":
        run_pass(args.name, args.sort, args.count, FACETS)
    elif args.step == "copy":
        print(copy_catalog())


if __name__ == "__main__":
    main()
