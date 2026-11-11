"""#18 hand checks: Steam news of every game whose first page a candidate rule changes (kinds 1 and 2), beside its
old and new first page and its two-part or plain-number versions with their lastmods.

    PYTHONPATH=src python hand_checks2.py <names2-base.json> <scratch dir> <out.json>

The copy the probe left in <scratch dir>/names2-data is read (its steam_matches give the app ids; a game without one
is searched in the store the way the app does, through steam_store at its own pace). One GetNewsForApp request per
game, 1.5 s apart, cached in the scratch dir; per news item its day, its title and the version strings its first
600 characters name. The judgement per game is written by hand in hand-checks.md from this file.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

NEWS = ("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={}&count=100&maxlength=600"
        "&feeds=steam_community_announcements")
VERSION = re.compile(r"(?<![\w.])v?(\d+\.\d+(?:\.\d+)*[a-z]?)(?![\w.])", re.IGNORECASE)
requests = {"news": 0, "store_search": 0}


def news(appid: str, cache: Path) -> list[list]:
    path = cache / f"news-{appid}.json"
    if path.exists():
        return json.loads(path.read_text())
    request = urllib.request.Request(NEWS.format(appid), headers={"User-Agent": "GameDock-evidence/1 (#18)"})
    with urllib.request.urlopen(request, timeout=20) as response:
        items = json.load(response).get("appnews", {}).get("newsitems", [])
    requests["news"] += 1
    out = [[datetime.datetime.fromtimestamp(n["date"], datetime.UTC).strftime("%Y-%m-%d"), n["title"][:120],
            sorted(set(VERSION.findall(n["title"] + " " + n["contents"])))[:10]] for n in items]
    path.write_text(json.dumps(out, ensure_ascii=False))
    time.sleep(1.5)
    return out


def main(base: str, scratch: str, out: str) -> None:
    from gamedock import steam_store
    from gamedock.errors import GameDockError

    probe = json.loads(Path(base).read_text())
    cases = [("kind1", e) for e in probe["kind1_decimal_versions"]["candidate"]["changed"]]
    cases += [("kind2", e) for e in probe["kind2_numbers_beside_dotted"]["candidate"]["changed"]]
    conn = sqlite3.connect(Path(scratch) / "names2-data" / "catalog" / "catalog.sqlite3")
    conn.row_factory = sqlite3.Row
    store = steam_store.SteamStore()
    checks = []
    for kind, entry in cases:
        key = entry["game"]
        rows = conn.execute("SELECT url, label, version, build, lastmod, game_title FROM entries WHERE game_key=? "
                            "ORDER BY rank_key DESC", (key,)).fetchall()
        found = conn.execute("SELECT appid FROM steam_matches WHERE key=?", (key,)).fetchone()
        appid = found[0] if found and found[0] else ""
        if not appid:
            title = rows[0]["game_title"]
            requests["store_search"] += 1
            try:
                match = steam_store.match(store.search(title), title)
            except GameDockError:
                match = None
            appid = match["id"] if match else ""
        items = news(appid, Path(scratch)) if appid else []
        checks.append({
            "kind": kind, "game": key, "appid": appid, "old": entry["old"], "new": entry["new"],
            "old_place_now": entry["old_place_now"],
            "pages_newest_first_on_base": [[r["label"], r["lastmod"][:10]] for r in rows][:16],
            "news_with_versions": [n for n in items if n[2]][:25], "news_items": len(items),
        })
    result = {"requests": requests, "checks": checks}
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(requests))


if __name__ == "__main__":
    main(*sys.argv[1:4])
