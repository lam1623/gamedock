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


def _stamp(text: str) -> int:
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def released(item: dict) -> int:
    """Earliest release timestamp the store gives (0 when none). An app that left early access without an original
    date only says when it left (VOID/BREAKER: 2026, in early access since 2023): its first release is unknown."""
    release = item.get("release") or {}
    originals = [release.get(k) for k in ("original_release_date", "original_steam_release_date")]
    originals = [int(v) for v in originals if isinstance(v, int) and v > 0]
    if release.get("release_from_early_access_date") and not originals:
        return 0
    values = originals + [v for v in [release.get("steam_release_date")] if isinstance(v, int) and v > 0]
    return min(values) if values else 0


def load_apps(name: str) -> list[dict]:
    apps = []
    with (SCRATCH / f"pass-{name}.jsonl").open() as fh:
        for line in fh:
            item = json.loads(line)
            reviews = ((item.get("reviews") or {}).get("summary_filtered") or {})
            apps.append({"appid": str(item["appid"]), "name": " ".join(str(item.get("name") or "").split()),
                         "released": released(item), "reviews": int(reviews.get("review_count") or 0),
                         "score": int(reviews.get("review_score") or 0),
                         "percent": int(reviews.get("percent_positive") or 0),
                         "tags": [t["tagid"] for t in item.get("tags") or []],
                         "weights": [t["weight"] for t in item.get("tags") or []]})
    return apps


def catalog_games(path: Path) -> list[dict]:
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT g.key, g.title, g.art_appid, g.genres, g.release_date, e.edition,"
        " (SELECT MIN(lastmod) FROM entries x WHERE x.game_key = g.key AND x.lastmod != '') AS first_page"
        " FROM games g LEFT JOIN entries e ON e.id = g.latest_entry").fetchall()
    matches = {r["key"]: (r["appid"], r["name"], r["tried"]) for r in conn.execute("SELECT * FROM steam_matches")}
    out = []
    for r in rows:
        sm = matches.get(r["key"])
        out.append({"key": r["key"], "title": r["title"], "edition": r["edition"] or "", "art_appid": r["art_appid"],
                    "first_page": _stamp(r["first_page"] or ""), "search_appid": sm[0] if sm else None,
                    "search_name": sm[1] if sm else None, "genres": r["genres"], "release_date": r["release_date"]})
    conn.close()
    return out


def local_match(index: dict, pindex: dict, title: str, edition: str, first_page: int):
    """(app or None, how): steam_store.match's three tests over every app, evidence for several apps."""
    key = catalog_titles.game_key(title)
    if not key:
        return None, "no_key"
    with_edition = catalog_titles.game_key(f"{title} {edition}") if edition else ""
    pool = {a["appid"]: a for a in index.get(key, []) + (index.get(with_edition, []) if with_edition else [])
            + pindex.get(key, [])}
    usable = [a for a in pool.values() if steam_store._names_the_game(a["name"], title)]
    for how, test in (("exact", lambda a: catalog_titles.game_key(a["name"]) == key),
                      ("edition", lambda a: bool(with_edition) and catalog_titles.game_key(a["name"]) == with_edition),
                      ("parsed", lambda a: catalog_titles.parse_title(a["name"])["key"] == key)):
        hits = [a for a in usable if test(a)]
        if len(hits) == 1:
            return hits[0], how
        if len(hits) > 1:
            # an app released after the game's first catalog page cannot be it (unknown release: kept)
            before = [a for a in hits if not (a["released"] and first_page and a["released"] > first_page)]
            if len(before) == 1:
                return before[0], f"{how}_release"
            pool2 = sorted(before or hits, key=lambda a: -a["reviews"])
            if pool2[0]["reviews"] >= 5 * max(1, pool2[1]["reviews"]):
                return pool2[0], f"{how}_reviews"
            return None, f"{how}_ambiguous"
    return None, "none"


def match_step(name: str) -> None:
    t0 = time.monotonic()
    apps = load_apps(name)
    index: dict[str, list] = {}
    pindex: dict[str, list] = {}
    for app in apps:
        index.setdefault(catalog_titles.game_key(app["name"]), []).append(app)
        pkey = catalog_titles.parse_title(app["name"])["key"]
        pindex.setdefault(pkey, []).append(app)
    built = time.monotonic() - t0
    games = catalog_games(copy_catalog())
    hows = Counter()
    results = {}
    for game in games:
        app, how = local_match(index, pindex, game["title"], game["edition"], game["first_page"])
        hows[how] += 1
        results[game["key"]] = (app, how)
    matched = {k: a for k, (a, _h) in results.items() if a}
    # the games already matched by store search keep their appid: compare
    searched = [g for g in games if g["search_appid"]]
    agree = [g for g in searched if matched.get(g["key"]) and matched[g["key"]]["appid"] == g["search_appid"]]
    differ = [{"key": g["key"], "title": g["title"], "search": [g["search_appid"], g["search_name"]],
               "local": [matched[g["key"]]["appid"], matched[g["key"]]["name"]], "how": results[g["key"]][1]}
              for g in searched if matched.get(g["key"]) and matched[g["key"]]["appid"] != g["search_appid"]]
    local_none = [{"key": g["key"], "title": g["title"], "search": [g["search_appid"], g["search_name"]],
                   "how": results[g["key"]][1]} for g in searched if not matched.get(g["key"])]
    negatives = [g for g in games if g["search_appid"] == ""]
    neg_found = [g["key"] for g in negatives if matched.get(g["key"])]
    art = [g for g in games if g["art_appid"]]
    art_differ = [{"key": g["key"], "art": g["art_appid"], "local": matched[g["key"]]["appid"]}
                  for g in art if matched.get(g["key"]) and matched[g["key"]]["appid"] != g["art_appid"]]
    # coverage: with the search matches kept, plus art ids
    final = {}
    by_id = {a["appid"]: a for a in apps}
    for g in games:
        appid = g["art_appid"] or g["search_appid"] or (matched[g["key"]]["appid"] if g["key"] in matched else "")
        if appid:
            final[g["key"]] = by_id.get(appid)
    with_app = len(final)
    with_data = sum(1 for a in final.values() if a)
    with_year = sum(1 for a in final.values() if a and a["released"])
    with_tags = sum(1 for a in final.values() if a and a["tags"])
    # tag counts over the matched catalog games (genre list from the counts)
    names_es = {t["tagid"]: t["name"] for t in json.loads((SCRATCH / "tags-spanish.json").read_text())}
    names_en = {t["tagid"]: t["name"] for t in json.loads((SCRATCH / "tags-english.json").read_text())}
    counts = {k: Counter() for k in (5, 10, 15, 20)}
    tags_per_app = Counter()
    for a in final.values():
        if not a:
            continue
        tags_per_app[len(a["tags"])] += 1
        for k in counts:
            counts[k].update(a["tags"][:k])
    top20 = counts[20].most_common(60)
    tag_table = [{"tagid": t, "es": names_es.get(t, ""), "en": names_en.get(t, ""), "games_top20": n,
                  "games_top5": counts[5][t], "games_top10": counts[10][t], "games_top15": counts[15][t]}
                 for t, n in top20]
    distinct = {k: len(c) for k, c in counts.items()}
    years = Counter()
    for a in final.values():
        if a and a["released"]:
            years[time.gmtime(a["released"]).tm_year // 10 * 10] += 1
    random.seed(19)
    sample_keys = random.sample(sorted(k for k in matched if not any(g["key"] == k and g["search_appid"]
                                                                      for g in searched)), 40)
    sample = [{"key": k, "title": next(g["title"] for g in games if g["key"] == k),
               "appid": matched[k]["appid"], "name": matched[k]["name"], "how": results[k][1],
               "released": matched[k]["released"]} for k in sample_keys]
    (SCRATCH / f"match-{name}.json").write_text(json.dumps(
        {k: [a["appid"], a["name"], h] for k, (a, h) in results.items() if a}, ensure_ascii=False))
    out = {"apps": len(apps), "index_seconds": round(built, 1), "games": len(games), "matched_local": len(matched),
           "how": dict(hows.most_common()), "searched": len(searched), "search_agree": len(agree),
           "search_differ": differ, "search_local_none": local_none,
           "search_negatives": len(negatives), "negatives_found_locally": len(neg_found),
           "art_appids": len(art), "art_differ": art_differ,
           "coverage": {"with_appid": with_app, "share": round(with_app / len(games), 4), "with_store_data": with_data,
                        "with_year": with_year, "with_tags": with_tags},
           "tags_per_app": dict(sorted(tags_per_app.items())), "distinct_tags": distinct,
           "decades": dict(sorted(years.items())), "tags_top60": tag_table, "sample40": sample,
           "seconds": round(time.monotonic() - t0, 1)}
    save(f"match_{name}", out)
    print(json.dumps({k: v for k, v in out.items() if k not in ("tags_top60", "sample40")}, ensure_ascii=False,
                     indent=1)[:8000])


def check_step(name: str) -> None:
    """The 40 sampled local matches against the store's own search (steam_store.match on its answer), and the
    year of the first 8 against appdetails; at most 60 requests."""
    data = json.loads(OUT.read_text())[f"match_{name}"]
    store = steam_store.SteamStore()
    rows = []
    for item in data["sample40"]:
        try:
            found = steam_store.match(store.search(item["title"]), item["title"])
        except Exception as exc:  # noqa: BLE001 - a probe reports any failure
            found = {"id": "error", "name": repr(exc)}
        rows.append({**item, "search": [found["id"], found["name"]] if found else None,
                     "agree": bool(found) and found["id"] == item["appid"],
                     "year_local": time.gmtime(item["released"]).tm_year if item["released"] else None})
    for row in rows[:8] + [{"appid": d["search"][0], "title": d["title"], "released": 0}
                           for d in data["search_differ"]] + [
                               {"appid": d["local"][0], "title": d["title"], "released": 0}
                               for d in data["search_differ"]]:
        if store.requests >= 60:
            break
        try:
            details = store.appdetails(row["appid"])
            row["store_release_date"] = details.get("release_date", "")
        except Exception as exc:  # noqa: BLE001
            row["store_release_date"] = repr(exc)
        if row not in rows:
            rows.append(row)
    out = {"requests": store.requests, "agree": sum(1 for r in rows if r.get("agree")),
           "search_none": sum(1 for r in rows[:40] if r.get("search") is None), "rows": rows}
    save(f"check_{name}", out)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:12000])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("explore", "pass", "copy", "match", "check"))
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
    elif args.step == "match":
        match_step(args.name)
    elif args.step == "check":
        check_step(args.name)


if __name__ == "__main__":
    main()
