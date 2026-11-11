"""#17 hand checks: Steam news of 15 games whose first page changes, beside their old and new first page.

    python hand_checks.py <names-change.json> <out.json>

One GetNewsForApp request per game (Steam's public news API, 1.5 s apart, 14 requests; Killer Bean's news was read
while writing the tests). The judgement per game is written by hand in hand-checks.md from this file.
"""
from __future__ import annotations

import datetime
import json
import sys
import time
import urllib.request
from pathlib import Path

APPS = {  # catalog key -> Steam app id
    "remnant2": 1282100, "enshrouded": 1203620, "readyornot": 1144200, "warhammervermintide2": 552500,
    "squad": 393380, "ultrakill": 1229490, "killerbean": 1597080, "baldursgate3": 1086940,
    "sonsoftheforest": 1326470, "grandtheftauto5": 271590, "subnauticabelowzero": 848450, "kenshi": 233860,
    "subnautica": 264710, "lumaisland": 2408820, "longvinter": 1635450,
}
SKIP_FETCH = {"killerbean"}  # read on 2026-11-11 while writing tests/test_release_names.py


def news(appid: int) -> list[list[str]]:
    url = (f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={appid}&count=60&maxlength=160"
           "&feeds=steam_community_announcements")
    request = urllib.request.Request(url, headers={"User-Agent": "GameDock/hand-check (#17)"})
    with urllib.request.urlopen(request, timeout=20) as response:
        items = json.load(response)["appnews"]["newsitems"]
    return [[datetime.datetime.fromtimestamp(n["date"], datetime.UTC).strftime("%Y-%m-%d"), n["title"][:110],
             " ".join(n["contents"].split())[:160]] for n in items]


def main(change: str, out: str) -> None:
    changed = {e["game"]: e for e in json.loads(Path(change).read_text())["changed"]}
    result = {}
    for key, appid in APPS.items():
        entry = changed[key]
        result[key] = {"appid": appid, "old": entry["old"], "new": entry["new"], "families": entry["families"],
                       "old_place_now": entry["old_place_now"]}
        if key not in SKIP_FETCH:
            result[key]["news"] = news(appid)
            time.sleep(1.5)
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
