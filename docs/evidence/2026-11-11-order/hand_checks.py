"""#16 hand checks: 20 games whose first page changes, with every piece of evidence beside them, plus Project
Zomboid's order before and after on the as-parent copy (its v42.22.2 heading read) and on the copy of his catalog.

Usage: PYTHONPATH=src python docs/evidence/2026-11-11-order/hand_checks.py <his catalog.sqlite3> <as-parent source>
           <scratch dir> <order-own.json> <out.json> [--news]

Both sources are copied through the sqlite backup API into their own scratch folders and grouped by this branch.

The 20 games are a seeded random sample (seed 16) of order-own.json's changed list. Evidence per first page: the
slug label, its lastmod and whether a re-date batch holds it, the build clock date, the rank evidence date, the
real heading when one was read (page-reads.json), and with --news the Steam news of the game's matched app (one
public API request per game, 1.5 s apart, cached in the scratch dir; titles and dates only) where a version label is
mentioned.
"""
from __future__ import annotations

import json
import random
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

from gamedock import catalog, catalog_titles, steam_store
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

sys.path.insert(0, str(Path(__file__).parent))
from measure_order import base_rank_keys, copy  # noqa: E402

NEWS = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={}&count=200&maxlength=1&format=json"


def day(stamp) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(stamp)) if stamp else ""


def describe(row, batches, clock, reads) -> dict:
    scheme = catalog_titles.release_identity(row["version"], row["build"])[0]
    return {
        "slug": row["url"].rstrip("/").rsplit("/", 1)[-1], "label": row["label"], "scheme": scheme or "none",
        "lastmod": row["lastmod"], "site_batch": row["lastmod"][:16] in batches,
        "clock_date": day(catalog._clock_date(clock, row["build"])) if scheme == "build" else "",
        "evidence_date": day(int(row["rank_key"].split()[1])) if row["rank_key"].startswith("1 ") else "",
        "heading": reads.get(row["url"], ""),
    }


def news(appid: str, cache: Path) -> list[tuple[str, str]]:
    path = cache / f"news-{appid}.json"
    if path.exists():
        return [tuple(item) for item in json.loads(path.read_text())]
    request = urllib.request.Request(NEWS.format(appid), headers={"User-Agent": "GameDock-evidence/1"})
    with urllib.request.urlopen(request, timeout=20) as response:
        items = json.load(response).get("appnews", {}).get("newsitems", [])
    titles = [(day(n["date"]), n["title"][:120]) for n in items]
    path.write_text(json.dumps(titles, ensure_ascii=False))
    time.sleep(1.5)
    return titles


def order_table(conn, key, batches, clock, reads) -> list[dict]:
    rows = conn.execute("SELECT * FROM entries WHERE game_key=? ORDER BY rank_key DESC", (key,)).fetchall()
    old = base_rank_keys(rows)
    old_order = sorted(rows, key=lambda r: old[r["id"]], reverse=True)
    return [{"new": describe(new, batches, clock, reads)["label"] or "(none)", "new_slug": new["url"].rsplit("/", 2)[-2],
             "new_evidence": describe(new, batches, clock, reads)["evidence_date"],
             "old": was["label"] or "(none)", "old_slug": was["url"].rsplit("/", 2)[-2]}
            for new, was in zip(rows, old_order, strict=True)]


def main(own: str, asparent: str, scratch: str, changed_path: str, out: str, with_news: bool) -> None:
    reads = {r["url"]: r["heading"] for r in json.loads((Path(out).parent / "page-reads.json").read_text())
             if r["heading"]}
    changed = json.loads(Path(changed_path).read_text())["changed"]
    random.seed(16)
    sample = random.sample(changed, 20)
    mine = copy(own, Path(scratch) / "hc-own")
    CatalogService(mine).search_games("")  # regroup by this branch
    conn = sqlite3.connect(mine / "catalog" / "catalog.sqlite3")
    conn.row_factory = sqlite3.Row
    batches, clock = catalog._order_evidence(conn)
    store = steam_store.SteamStore()
    checks = []
    for item in sample:
        rows = {r["url"].rstrip("/").rsplit("/", 1)[-1]: r for r in conn.execute(
            "SELECT * FROM entries WHERE game_key=?", (item["game"],))}
        old, new = rows[item["old"]["slug"]], rows[item["new"]["slug"]]
        appid = conn.execute("SELECT appid FROM steam_matches WHERE key=?", (item["game"],)).fetchone()
        appid = appid[0] if appid else ""
        if with_news and not appid:  # the store search the app itself uses (steam_store: its own pace and limits)
            title = new["game_title"]
            try:
                found = steam_store.match(store.search(title), title)
            except GameDockError:
                found = None
            appid = found["id"] if found else ""
        entry = {"game": item["game"], "pages": item["pages"], "appid": appid,
                 "old": describe(old, batches, clock, reads), "new": describe(new, batches, clock, reads)}
        if with_news and entry["appid"]:
            try:
                titles = news(entry["appid"], Path(scratch))
            except OSError as exc:
                titles, entry["news_error"] = [], str(exc)
            words = {w for side in ("old", "new") for w in (entry[side]["label"].split() or [""])[:1]
                     if w.startswith("v")}
            entry["news_items"] = len(titles)
            entry["news_newest"] = titles[:3]
            entry["news_mentions"] = [t for t in titles if any(w[1:] in t[1] for w in words if len(w) > 2)][:6]
        checks.append(entry)
    result = {"sample": "random.seed(16); random.sample(order-own.json changed, 20)", "checks": checks}
    # Project Zomboid, before and after
    parent = copy(asparent, Path(scratch) / "pz-asparent")
    CatalogService(parent).search_games("project zomboid")  # regroup by this branch
    pconn = sqlite3.connect(parent / "catalog" / "catalog.sqlite3")
    pconn.row_factory = sqlite3.Row
    pbatches, pclock = catalog._order_evidence(pconn)
    result["zomboid_asparent"] = order_table(pconn, "projectzomboid", pbatches, pclock, reads)
    result["zomboid_own"] = order_table(conn, "projectzomboid", batches, clock, reads)
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    for entry in checks:
        o, n = entry["old"], entry["new"]
        print(f"{entry['game'][:26]:26} OLD {o['label'][:22]:22} {o['lastmod'][:10]} {'B' if o['site_batch'] else ' '}"
              f" ck {o['clock_date']:10} | NEW {n['label'][:22]:22} {n['lastmod'][:10]}"
              f" {'B' if n['site_batch'] else ' '} ck {n['clock_date']:10} ev {n['evidence_date']}"
              f" | app {entry['appid']} news {entry.get('news_items', '-')}")
        for mention in entry.get("news_mentions", []):
            print("      news:", mention)


if __name__ == "__main__":
    main(*sys.argv[1:6], with_news="--news" in sys.argv)
