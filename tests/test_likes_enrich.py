# ruff: noqa: F811  (fixtures re-exported from test_artwork / test_catalog are used as arguments)
"""#14: enrich_recommendations asks Steam's store, bounded and cached, for what "Para ti" compares.

A local server stands in for Steam's item API (GetItems), its query API (Query) and the store search, with
answers in the measured shapes (docs/evidence/2026-11-10-wave2/likes-measurements.json). No public host
is contacted.
"""
from __future__ import annotations

import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from test_artwork import SteamSite, local_steam, search_json  # noqa: F401
from test_catalog import allow_loopback  # noqa: F401
from test_likes import SITE, SLUGS

from gamedock import catalog, steam_store
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

SATISFACTORY = {"appid": 526870, "name": "Satisfactory", "tags": [
    {"tagid": 7332, "weight": 1005}, {"tagid": 255534, "weight": 929}, {"tagid": 1695, "weight": 773},
    {"tagid": 1685, "weight": 700}, {"tagid": 1702, "weight": 650}, {"tagid": 492, "weight": 146}],
    "basic_info": {"developers": [{"name": "Coffee Stain Studios"}],
                   "publishers": [{"name": "Coffee Stain Publishing"}]}}
LOOKALIKES = [
    {"appid": 427520, "name": "Factorio", "tags": [{"tagid": 7332, "weight": 900}, {"tagid": 255534, "weight": 950},
                                                   {"tagid": 1702, "weight": 700}],
     "basic_info": {"developers": [{"name": "Wube Software LTD."}]}},
    {"appid": 1366540, "name": "Dyson Sphere Program", "tags": [{"tagid": 7332, "weight": 950},
                                                               {"tagid": 255534, "weight": 900}]},
    {"appid": 526870, "name": "Satisfactory", "tags": SATISFACTORY["tags"]},  # the seed itself
    {"appid": 999001, "name": "Not In The Catalog", "tags": [{"tagid": 7332, "weight": 900}]},
    {"appid": 999002, "name": "Factorio Space Age Soundtrack", "tags": [{"tagid": 7332, "weight": 10}]},
]


def entry(item: dict) -> dict:
    return {"item_type": 0, "id": item["appid"], "success": 1, "visible": True, "type": 0, **item}


def request_of(handler) -> dict:
    return json.loads(parse_qs(urlsplit(handler.path).query)["input_json"][0])


class Steam:
    def __init__(self, site: SteamSite):
        self.site = site
        self.items: list[dict] = []
        self.queries: list[dict] = []
        self.query_status = 200
        self.orders: list[list[dict]] = []  # answers of the next queries, in order (default: LOOKALIKES)
        site.routes["/IStoreBrowseService/GetItems/v1/"] = self.get_items
        site.routes["/IStoreQueryService/Query/v1/"] = self.query
        site.routes["/api/storesearch/"] = search_json(("526870", "Satisfactory"))

    def get_items(self, handler):
        request = request_of(handler)
        self.items.append(request)
        known = {i["appid"]: i for i in [SATISFACTORY, *LOOKALIKES]}
        found = [entry(known[i["appid"]]) for i in request["ids"] if i["appid"] in known]
        return (200, {}, json.dumps({"response": {"store_items": found}}))

    def query(self, handler):
        self.queries.append(request_of(handler))
        if self.query_status != 200:
            return (self.query_status, {}, b"slow down")
        items = self.orders.pop(0) if self.orders else LOOKALIKES
        body = {"response": {"metadata": {"total_matching_records": len(items)},
                             "store_items": [entry(i) for i in items]}}
        return (200, {}, json.dumps(body))


@pytest.fixture
def steam(allow_loopback):
    site = SteamSite()
    yield Steam(site)
    site.close()


def service(tmp_path, steam: Steam, *, appid: bool = True) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc.steam = local_steam(steam.site)
    svc._save_batch([(SITE + slug + "/", "2025-09-10T10:00:00+00:00") for slug in SLUGS])
    svc.search_games("")
    if appid:
        svc._set_game("satisfactory", art_appid="526870")
    return svc


def test_nothing_marked_asks_nothing(tmp_path, steam):
    svc = service(tmp_path, steam)
    assert svc.enrich_recommendations() == {"requests": 0, "items": 0, "matched": 0, "similar": 0, "errors": []}
    assert steam.site.hits == []


def test_a_loved_game_brings_its_look_alikes_from_the_catalog(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.set_mark("satisfactory", "love")
    assert svc.recommend_games()["pending"] == 1  # nothing to compare before Steam answered
    phases = []
    result = svc.enrich_recommendations(progress=lambda info: phases.append(info["phase"]))
    assert result["errors"] == [] and result["matched"] == 1
    assert result["similar"] == 2  # Factorio and Dyson Sphere Program; the seed, strangers and a soundtrack not
    assert result["requests"] == 1 + 2  # one GetItems for the marked app, two store queries
    assert len(steam.items) == 1 and steam.items[0]["data_request"] == {"include_tag_count": 20,
                                                                         "include_basic_info": True}
    first, second = (q["query"] for q in steam.queries)
    for query in (first, second):
        assert query["sort"] == steam_store.QUERY_SORT and query["count"] == 100
        assert query["filters"]["released_only"] is True
        assert query["filters"]["type_filters"] == {"include_games": True}
    # the defining tags, strongest first; Co-op (1685) and Indie (492) say nothing about what the game is
    assert first["filters"]["tagids_must_match"] == [{"tagids": [7332]}, {"tagids": [255534]}]
    assert second["filters"]["tagids_must_match"] == [{"tagids": [7332]}, {"tagids": [255534]}, {"tagids": [1695]}]
    assert phases[-1] == "done" and "similar" in phases
    with svc.store.connect() as conn:
        matched = {r["key"]: r["appid"] for r in conn.execute("SELECT key, appid FROM steam_matches")}
    assert matched == {"factorio": "427520", "dysonsphereprogram": "1366540"}  # free matches for the card art
    result = svc.recommend_games()
    keys = [item["key"] for item in result["items"]]
    assert keys == ["factorio", "dysonsphereprogram"]
    assert {item["reason_key"] for item in result["items"]} == {"satisfactory"}
    assert result["pending"] == 0 and result["scored"] == 3


def test_a_second_run_in_the_same_week_asks_nothing(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.set_mark("satisfactory", "love")
    svc.enrich_recommendations()
    hits = len(steam.site.hits)
    assert svc.enrich_recommendations()["requests"] == 0
    assert len(steam.site.hits) == hits


def test_a_marked_game_without_a_steam_app_is_searched_once(tmp_path, steam):
    svc = service(tmp_path, steam, appid=False)
    svc.set_mark("satisfactory", "love")
    result = svc.enrich_recommendations()
    assert steam.site.api_hits("storesearch") == 1
    assert result["matched"] == 1 and result["similar"] == 2 and result["requests"] == 4


def test_known_catalog_apps_are_described_in_batches_of_fifty(tmp_path, steam, monkeypatch):
    monkeypatch.setattr(catalog, "ENRICH_BATCHES", 2)
    svc = service(tmp_path, steam)
    svc._save_batch([(f"{SITE}other-game-{i}-free-download/", "2025-01-01T00:00:00+00:00") for i in range(130)])
    svc._games_ready = False  # the new pages are grouped on the next grouped query
    svc.search_games("")
    with svc.store.write() as conn:
        conn.executemany("INSERT INTO steam_matches (key, appid, name, tried) VALUES (?, ?, ?, 0)",
                         [(f"othergame{i}", str(100000 + i), f"Other Game {i}") for i in range(130)])
    svc.set_mark("satisfactory", "love")
    steam.query_status = 404  # only the item API here
    svc.enrich_recommendations()
    assert [len(r["ids"]) for r in steam.items] == [50, 50]  # bounded per run; the marked app goes first
    assert steam.items[0]["ids"][0] == {"appid": 526870}


def test_steam_asking_to_wait_is_reported_and_keeps_what_was_stored(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.set_mark("satisfactory", "love")
    steam.query_status = 429
    result = svc.enrich_recommendations()
    assert result["errors"] and "429" in result["errors"][0]
    assert len(steam.queries) == 1  # the cooldown stops the second query
    assert svc.recommend_games()["pending"] == 0  # the item API's answer was kept
    with svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM steam_similar").fetchone()[0] == 0  # asked again later


def test_cancel_stops_before_any_request(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.set_mark("satisfactory", "love")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GameDockError, match="Cancelado"):
        svc.enrich_recommendations(cancel=cancel)
    assert steam.site.hits == []


def test_store_requests_keep_the_shared_pace(tmp_path, steam):
    svc = service(tmp_path, steam)
    taken = []

    class Bucket(steam_store.TokenBucket):
        def take(self, cancel=None, reserve=0):
            taken.append(reserve)

    svc.steam.bucket = Bucket()
    svc.set_mark("satisfactory", "love")
    svc.enrich_recommendations()
    # every request waits for a store token, leaving the reserve for the page the reader opened
    assert taken == [steam_store.BACKGROUND_RESERVE] * 3



def places(svc: CatalogService) -> dict[str, int]:
    with svc.store.connect() as conn:
        return {r["appid"]: r["position"] for r in conn.execute("SELECT appid, position FROM steam_rank")}


def test_look_alikes_keep_their_best_place_in_the_store_answers(tmp_path, steam):
    svc = service(tmp_path, steam)
    factorio, dyson = LOOKALIKES[0], LOOKALIKES[1]
    steam.orders = [LOOKALIKES, [dyson, factorio, *LOOKALIKES[2:]]]  # the second query lists Dyson first
    svc.set_mark("satisfactory", "love")
    svc.enrich_recommendations()
    assert places(svc) == {"427520": 0, "1366540": 0}  # catalog look-alikes only, each at its best place
    with svc.store.write() as conn:
        conn.execute("UPDATE steam_similar SET tried = 0")  # ask the store again, the same week
    steam.orders = [[dyson, factorio], [dyson, factorio]]
    svc.enrich_recommendations()
    assert places(svc)["427520"] == 0  # this week's best place is kept
    with svc.store.write() as conn:
        conn.execute("UPDATE steam_similar SET tried = 0")
        conn.execute("UPDATE steam_rank SET tried = 0")  # last week's places
    steam.orders = [[dyson, factorio], [dyson, factorio]]
    svc.enrich_recommendations()
    assert places(svc)["427520"] == 1  # replaced, not kept


def test_a_best_place_raises_the_score_by_at_most_a_tenth(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.set_mark("satisfactory", "love")
    svc.enrich_recommendations()  # Factorio first in the answers (place 0), Dyson Sphere Program second (1)
    ranked = {i["key"]: i["score"] for i in svc.recommend_games()["items"]}
    with svc.store.write() as conn:
        conn.execute("DELETE FROM steam_rank")
    plain = {i["key"]: i["score"] for i in svc.recommend_games()["items"]}
    assert ranked["factorio"] == pytest.approx(plain["factorio"] * 1.1, rel=1e-5)
    assert ranked["dysonsphereprogram"] == pytest.approx(plain["dysonsphereprogram"] * (1 + 0.1 * 0.99), rel=1e-5)
