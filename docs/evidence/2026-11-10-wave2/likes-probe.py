"""Measure what "Para ti" (#14) can compare on the owner's real catalog, and what Steam adds (bounded probe).

Reads a COPY of the owner's catalog (sqlite backup API from a read-only source) and asks Steam's keyless store
APIs a bounded number of questions (``--cap``, default 100) through GameDock's own transport
(``catalog_http.fetch_bytes``: public addresses only, bounded reads), one request per second:

1. coverage today: catalog games, games with a Steam app id (``art_appid`` or ``steam_matches``), games
   with genres;
2. ``IStoreService/GetTagList`` (tag names, to check the generic-tag stoplist);
3. ``IStoreBrowseService/GetItems`` for every known app id (50 per request) with ``include_tag_count`` and
   ``include_basic_info``: how many come back with tags, developers, publishers, and the answer size;
4. ``IStoreQueryService/Query`` with the store tags of seed games (Satisfactory first), several sort
   orders: how many of the store's look-alikes are in the catalog (matched by the catalog's own title key);
5. one page of the store's most-reviewed games per sort, to see whether a broad crawl would match many
   catalog games.

Writes ``likes-measurements.json`` beside ``--out``. Never writes to the owner's data, never downloads or
starts anything.

Usage: PYTHONPATH=<tree>/src python likes-probe.py --state DIR --out FILE
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

parser = argparse.ArgumentParser()
parser.add_argument("--state", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock/catalog/catalog.sqlite3")
parser.add_argument("--cap", type=int, default=100)
parser.add_argument("--seed", action="append", default=None, help="appid of a seed game (repeatable)")
args = parser.parse_args()

from gamedock import catalog_http, catalog_titles  # noqa: E402

copy = args.state / "catalog.sqlite3"
if not copy.exists():
    copy.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.source.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(copy) as dst:
        src.backup(dst)

API = "https://api.steampowered.com"
log: list[dict] = []
last = [0.0]


def get(url: str, label: str):
    if len(log) >= args.cap:
        raise SystemExit(f"request cap {args.cap} reached")
    wait = 1.0 - (time.monotonic() - last[0])
    if wait > 0:
        time.sleep(wait)
    last[0] = time.monotonic()
    start = time.monotonic()
    try:
        data, _final = catalog_http.fetch_bytes(url, 4 * 1024 * 1024)
        status, body = 200, json.loads(data.decode("utf-8"))
    except catalog_http.HTTPStatusError as exc:
        status, body, data = exc.status, None, b""
    log.append({"label": label, "status": status, "bytes": len(data), "seconds": round(time.monotonic() - start, 3)})
    return body


def input_json(path: str, request: dict) -> str:
    return f"{API}/{path}?input_json={quote(json.dumps(request, separators=(',', ':')))}"


db = sqlite3.connect(copy)
db.row_factory = sqlite3.Row
games = {r["key"]: r for r in db.execute("SELECT key, title, art_appid, genres FROM games")}
matches = {r["key"]: r["appid"] for r in db.execute("SELECT key, appid FROM steam_matches WHERE appid != ''")}
appids = {}
for key, row in games.items():
    appid = row["art_appid"] or matches.get(key, "")
    if appid:
        appids[key] = appid
with_genres = sum(1 for r in games.values() if r["genres"] not in ("", "[]"))
title_keys = {}
for key, row in games.items():
    title_keys.setdefault(catalog_titles.game_key(row["title"]), key)
    title_keys.setdefault(key, key)
result: dict = {"catalog": {"games": len(games), "with_appid": len(appids), "with_genres": with_genres,
                            "steam_matches_with_appid": len(matches)}}

# 2. tag names
tags = get(f"{API}/IStoreService/GetTagList/v1/?language=spanish", "taglist")
names = {str(t["tagid"]): t["name"] for t in (tags or {}).get("response", {}).get("tags", [])}
result["tag_names"] = {"count": len(names), "generic_candidates": {
    tid: names.get(tid, "?") for tid in ("492", "493", "4182", "3859", "113", "1685", "3843", "4166", "1742", "7208")}}

# 3. GetItems for every known app id
items: dict[str, dict] = {}
ids = sorted(set(appids.values()), key=int)
for start in range(0, len(ids), 50):
    batch = ids[start:start + 50]
    body = get(input_json("IStoreBrowseService/GetItems/v1/", {
        "ids": [{"appid": int(a)} for a in batch], "context": {"language": "spanish", "country_code": "US"},
        "data_request": {"include_tag_count": 20, "include_basic_info": True}}), f"items:{len(batch)}")
    for entry in (body or {}).get("response", {}).get("store_items", []):
        if entry.get("success") == 1:
            items[str(entry["appid"])] = {
                "name": entry.get("name", ""),
                "tags": {str(t["tagid"]): t["weight"] for t in entry.get("tags", [])},
                "developers": [d.get("name") for d in (entry.get("basic_info") or {}).get("developers", [])],
                "publishers": [p.get("name") for p in (entry.get("basic_info") or {}).get("publishers", [])],
            }
result["items"] = {"asked": len(ids), "answered": len(items),
                   "with_tags": sum(1 for i in items.values() if i["tags"]),
                   "with_developer": sum(1 for i in items.values() if i["developers"]),
                   "requests": (len(ids) + 49) // 50}


def in_catalog(name: str) -> str:
    return title_keys.get(catalog_titles.game_key(name)) or title_keys.get(
        catalog_titles.parse_title(name)["key"], "")


def query(label: str, tagids: list[str] | None, sort: int, count: int = 100) -> dict:
    filters: dict = {"released_only": True, "type_filters": {"include_games": True}}
    if tagids:
        filters["tagids_must_match"] = [{"tagids": [int(t)]} for t in tagids]
    body = get(input_json("IStoreQueryService/Query/v1/", {
        "query": {"start": 0, "count": count, "sort": sort, "filters": filters},
        "context": {"language": "english", "country_code": "US"},
        "data_request": {"include_tag_count": 20, "include_basic_info": True}}), label)
    response = (body or {}).get("response", {})
    found = []
    for entry in response.get("store_items", []):
        if entry.get("success") != 1:
            continue
        key = in_catalog(entry.get("name", ""))
        found.append({"appid": str(entry["appid"]), "name": entry.get("name", ""), "catalog_key": key,
                      "tags": len(entry.get("tags", []))})
    hits = [f for f in found if f["catalog_key"]]
    return {"label": label, "sort": sort, "tagids": tagids or [], "total": response.get("metadata", {}).get(
        "total_matching_records"), "returned": len(found), "in_catalog": len(hits),
        "first": [f["name"] for f in found[:8]], "hits": [(f["name"], f["catalog_key"]) for f in hits[:25]]}


seeds = args.seed or ["526870", "367520", "413150"]
seed_info = {}
need = [s for s in seeds if s not in items]
if need:
    body = get(input_json("IStoreBrowseService/GetItems/v1/", {
        "ids": [{"appid": int(a)} for a in need], "context": {"language": "spanish", "country_code": "US"},
        "data_request": {"include_tag_count": 20, "include_basic_info": True}}), "items:seeds")
    for entry in (body or {}).get("response", {}).get("store_items", []):
        if entry.get("success") == 1:
            items[str(entry["appid"])] = {"name": entry.get("name", ""),
                                          "tags": {str(t["tagid"]): t["weight"] for t in entry.get("tags", [])}}
queries = []
# which sort order lists well-known games first: Satisfactory's top tag alone, small pages
top = items.get(seeds[0], {}).get("tags", {})
ranked_tags = [t for t, _w in sorted(top.items(), key=lambda kv: -kv[1]) if t not in ("492", "493", "4182", "3859")]
for sort in (0, 1, 2, 3, 10, 11, 12):
    queries.append(query(f"sort-test:{sort}", ranked_tags[:1], sort, count=10))
result["sort_tests"] = queries
for seed in seeds:
    seed_tags = items.get(seed, {}).get("tags", {})
    ordered = [t for t, _w in sorted(seed_tags.items(), key=lambda kv: -kv[1])
               if t not in ("492", "493", "4182", "3859")]
    seed_info[seed] = {"name": items.get(seed, {}).get("name", ""), "top_tags": [(t, names.get(t, "?")) for t in ordered[:6]]}
    for sort in (0, 12):
        seed_info[seed][f"top2-sort{sort}"] = query(f"seed:{seed}:top2:{sort}", ordered[:2], sort)
        seed_info[seed][f"top3-sort{sort}"] = query(f"seed:{seed}:top3:{sort}", ordered[:3], sort)
result["seeds"] = seed_info
result["broad"] = [query(f"broad:{sort}", None, sort) for sort in (0, 12)]
result["requests"] = log
result["request_count"] = len(log)
args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False))
print(json.dumps({k: v for k, v in result.items() if k not in ("requests", "seeds", "sort_tests", "broad")},
                 ensure_ascii=False))
print("requests", len(log))
for q in result["sort_tests"]:
    print("sort", q["sort"], q["total"], q["first"][:6])
for seed, info in seed_info.items():
    print(seed, info["name"], info["top_tags"])
    for k, v in info.items():
        if isinstance(v, dict):
            print("  ", k, v["total"], v["returned"], "in catalog:", v["in_catalog"], v["hits"][:10])
for q in result["broad"]:
    print("broad", q["sort"], q["returned"], q["in_catalog"], q["first"][:6])
