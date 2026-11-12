# ruff: noqa: F811  (fixtures re-exported from test_artwork / test_catalog are used as arguments)
"""#19: the catalog classified by genre, year, tags, rating and developer from one paged pass of Steam's store.

A local server stands in for IStoreQueryService/Query (the whole store, app ids ascending), GetItems (tags,
developers, release and reviews of the matched apps) and the store's tag names, in the shapes measured on
2026-11-11 (docs/evidence/2026-11-11-facets/facets-measurements.json). No public host is contacted.
"""
from __future__ import annotations

import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from test_artwork import SteamSite, local_steam  # noqa: F401
from test_catalog import allow_loopback  # noqa: F401

from gamedock import catalog, steam_store
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

SITE = "https://repack-games.com/"
FIRST_PAGE = "2025-09-10T10:00:00+00:00"  # the catalog pages' lastmod: 1757498400
SLUGS = ["satisfactory-free-download", "factorio-free-download", "resident-evil-4-free-download",
         "coffee-shop-simulator-free-download", "terraria-free-download", "hollow-knight-free-download",
         "grim-dawn-free-download", "unknown-indie-thing-free-download", "stardew-valley-free-download",
         "doom-eternal-deluxe-edition-free-download"]
Y2014, Y2016, Y2017, Y2019, Y2020, Y2023, Y2024, Y2026 = (1393545600, 1456426831, 1487894400, 1552521600,
                                                       1600000000, 1679616000, 1710000000, 1795000000)


def app(appid, name, released, reviews=0, score=0, percent=0, **release):
    return {"appid": appid, "name": name, "release": {"steam_release_date": released, **release},
            "reviews": {"summary_filtered": {"review_count": reviews, "percent_positive": percent,
                                             "review_score": score, "review_score_label": "x"}}}


# the whole "store", app ids ascending as sort 2 lists them
STORE = sorted([
    app(526870, "Satisfactory", Y2024, 237502, 9, 97, original_steam_release_date=Y2019),
    app(427520, "Factorio", Y2020, 193725, 9, 96, original_steam_release_date=Y2016),
    app(254700, "Resident Evil 4", Y2014, 20000, 8, 90),           # the 2005 game on Steam
    app(2050650, "Resident Evil 4", Y2023, 150000, 9, 95),         # the remake: far more reviews
    app(1111, "Coffee Shop Simulator", Y2020, 10, 0, 80),
    app(2222, "Coffee Shop Simulator", Y2026, 3, 0, 100),          # released after the catalog's first page
    app(105600, "Terraria", Y2017, 100, 6, 70),
    app(105601, "Terraria", Y2019, 150, 6, 75),                    # two apps, no evidence decides
    app(367520, "Hollow Knight", Y2017, 300000, 9, 97),
    app(367521, "Hollow Knight Soundtrack", Y2017, 50, 8, 90),
    app(219990, "Grim Dawn Definitive Edition", Y2016, 90000, 8, 92),
    app(999413, "Stardew Valley", Y2016, 5, 0, 60),                # the search already chose 413150
    app(782330, "DOOM Eternal Deluxe Edition", Y2020, 1000, 8, 88),
    app(3000000, "Some Store Game", Y2023, 1, 0, 0),
], key=lambda a: a["appid"])

FACETS = {  # what GetItems says about the matched apps
    526870: {"tags": [7332, 1695, 599, 21, 1685], "devs": ["Coffee Stain Studios"], "released": Y2024,
             "original": Y2019, "reviews": 237502, "score": 9, "percent": 97},
    427520: {"tags": [9, 7332, 599], "devs": ["Wube Software LTD."], "released": Y2020, "original": Y2016,
             "reviews": 193725, "score": 9, "percent": 96},
    2050650: {"tags": [19, 1667, 21], "devs": ["CAPCOM Co., Ltd."], "released": Y2023, "reviews": 150000,
              "score": 9, "percent": 95},
    1111: {"tags": [599, 597], "devs": ["Small Studio"], "released": Y2020, "reviews": 10, "score": 0, "percent": 80},
    367520: {"tags": [19, 21, 3834, 492], "devs": ["Team Cherry"], "released": Y2017, "reviews": 300000,
             "score": 9, "percent": 97},
    219990: {"tags": [122, 19], "devs": ["Crate Entertainment"], "released": Y2016, "reviews": 90000, "score": 8,
             "percent": 92},
    413150: {"tags": [599, 122, 597], "devs": ["ConcernedApe"], "released": Y2016, "reviews": 600000, "score": 9,
             "percent": 98},
    782330: {"tags": [19, 1774], "devs": ["id Software"], "released": Y2020, "reviews": 1000, "score": 8,
             "percent": 88},
}
TAG_NAMES = {"spanish": {19: "Acción", 21: "Aventura", 122: "Rol", 9: "Estrategia", 599: "Simulación",
                         597: "Casuales", 1695: "Mundo abierto", 7332: "Construcción de bases", 1667: "Terror",
                         3834: "Exploración", 492: "Indie", 1685: "Cooperativos", 1774: "Disparos"},
             "english": {19: "Action", 21: "Adventure", 122: "RPG", 9: "Strategy", 599: "Simulation",
                         597: "Casual", 1695: "Open World", 7332: "Base Building", 1667: "Horror",
                         3834: "Exploration", 492: "Indie", 1685: "Co-op", 1774: "Shooter"}}


def request_of(handler) -> dict:
    return json.loads(parse_qs(urlsplit(handler.path).query)["input_json"][0])


class Steam:
    def __init__(self, site: SteamSite):
        self.site = site
        self.queries: list[dict] = []
        self.items: list[dict] = []
        self.fail_at: int | None = None  # a Query start that answers 429
        self.store = list(STORE)
        site.routes["/IStoreQueryService/Query/v1/"] = self.query
        site.routes["/IStoreBrowseService/GetItems/v1/"] = self.get_items
        for language in ("spanish", "english"):
            site.routes[f"/tagdata/populartags/{language}"] = json.dumps(
                [{"tagid": k, "name": v} for k, v in TAG_NAMES[language].items()]).encode()

    def query(self, handler):
        request = request_of(handler)
        self.queries.append(request)
        q = request["query"]
        if self.fail_at is not None and q["start"] == self.fail_at:
            return (429, {}, b"slow down")
        page = self.store[q["start"]:q["start"] + q["count"]]
        body = {"response": {"metadata": {"total_matching_records": len(self.store), "start": q["start"],
                                          "count": len(page)},
                             "ids": [{"appid": a["appid"]} for a in page],
                             "store_items": [{"item_type": 0, "id": a["appid"], "success": 1, "visible": True,
                                              "type": 0, **a} for a in page]}}
        return (200, {}, json.dumps(body))

    def get_items(self, handler):
        request = request_of(handler)
        self.items.append(request)
        found = []
        for wanted in request["ids"]:
            f = FACETS.get(wanted["appid"])
            if f is None:
                continue
            release = {"steam_release_date": f["released"]}
            if f.get("original"):
                release["original_steam_release_date"] = f["original"]
            found.append({"appid": wanted["appid"], "id": wanted["appid"], "success": 1, "name": "x",
                          "tags": [{"tagid": t, "weight": 1000 - i} for i, t in enumerate(f["tags"])],
                          "basic_info": {"developers": [{"name": d} for d in f["devs"]]},
                          "release": release,
                          "reviews": {"summary_filtered": {"review_count": f["reviews"], "review_score": f["score"],
                                                           "percent_positive": f["percent"]}}})
        return (200, {}, json.dumps({"response": {"store_items": found}}))


@pytest.fixture
def steam(allow_loopback, monkeypatch):
    monkeypatch.setattr(steam_store, "PASS_COUNT", 5)  # three pages for the 14 apps
    site = SteamSite()
    yield Steam(site)
    site.close()


def service(tmp_path, steam: Steam) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc.steam = local_steam(steam.site)
    svc._save_batch([(SITE + slug + "/", FIRST_PAGE) for slug in SLUGS])
    svc.search_games("")
    with svc.store.write() as conn:  # a match the store search made earlier: it keeps its app
        conn.execute("INSERT INTO steam_matches (key, appid, name, tried) VALUES ('stardewvalley', '413150',"
                     " 'Stardew Valley', 1)")
    return svc


def matches(svc) -> dict[str, str]:
    with svc.store.connect() as conn:
        return {r["key"]: r["appid"] for r in conn.execute("SELECT key, appid FROM steam_matches WHERE appid != ''")}


# ---- the store pass ---------------------------------------------------------------------------------


def test_first_release_is_the_earliest_date_the_store_gives():
    assert steam_store.first_release({"steam_release_date": Y2024, "original_steam_release_date": Y2019}) == Y2019
    assert steam_store.first_release({"steam_release_date": Y2019, "original_release_date": Y2024}) == Y2019
    assert steam_store.first_release({"steam_release_date": Y2017, "original_release_date": 0}) == Y2017
    # left early access without an original date: the store only says when it left (VOID/BREAKER)
    assert steam_store.first_release({"steam_release_date": Y2026, "release_from_early_access_date": Y2026}) == 0
    assert steam_store.first_release({"steam_release_date": Y2026, "release_from_early_access_date": Y2026,
                                      "original_steam_release_date": Y2023}) == Y2023
    assert steam_store.first_release({}) == 0 and steam_store.first_release(None) == 0


def test_one_pass_pages_the_whole_store_in_a_stable_order(tmp_path, steam):
    svc = service(tmp_path, steam)
    steps = []
    result = svc.classify(progress=lambda info: steps.append((info["phase"], info["step"])))
    assert result["errors"] == []
    assert result["apps"] == len(STORE) and result["pages"] == 3
    starts = [q["query"]["start"] for q in steam.queries]
    assert starts == [0, 5, 10]
    for q in steam.queries:
        assert q["query"]["sort"] == steam_store.PASS_SORT == 2  # measured: app ids ascending, repeatable
        assert q["query"]["count"] == 5
        assert q["query"]["filters"] == {"released_only": True, "type_filters": {"include_games": True}}
        assert q["data_request"] == {"include_release": True, "include_reviews": True}
    assert ("facets", "store") in steps and ("facets", "match") in steps and steps[-1] == ("facets", "done")
    with svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM steam_apps").fetchone()[0] == len(STORE)


def test_catalog_games_are_matched_locally_with_the_search_rule(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.classify()
    found = matches(svc)
    assert found["satisfactory"] == "526870" and found["factorio"] == "427520"
    assert found["hollowknight"] == "367520"          # the soundtrack is not the game
    assert found["grimdawn"] == "219990"              # its store name parses to the same game
    assert found["doometernal"] == "782330"           # the title plus its edition
    assert found["residentevil4"] == "2050650"        # two apps: five times the reviews decide
    assert found["coffeeshopsimulator"] == "1111"     # two apps: the other came out after the first page
    assert "terraria" not in found                    # two apps and no evidence: left unmatched
    assert "unknownindiething" not in found
    assert found["stardewvalley"] == "413150"         # the store search's match is kept


def test_local_match_accepts_what_the_store_search_accepts():
    names = ["Satisfactory", "Satisfactory Soundtrack", "DOOM Eternal Deluxe Edition", "Grim Dawn Definitive Edition",
             "Hollow Knight", "Factorio Demo"]
    for title, edition in (("Satisfactory", ""), ("Doom Eternal", "Deluxe Edition"), ("Grim Dawn", ""),
                           ("Hollow Knight", ""), ("Factorio", ""), ("Hollow Knight Soundtrack", "")):
        items = [{"id": str(i), "name": n} for i, n in enumerate(names)]
        apps = [{"id": str(i), "name": n, "released": 0, "reviews": 0} for i, n in enumerate(names)]
        by_search = steam_store.match(items, title, edition)
        by_map = steam_store.match_local(apps, title, edition)
        assert (by_search or {}).get("id") == (by_map or {}).get("id"), title


def test_ambiguous_names_are_decided_by_evidence_or_left_unmatched():
    first_page = Y2024
    twins = [{"id": "1", "name": "Pathos", "released": Y2017, "reviews": 100},
             {"id": "2", "name": "Pathos", "released": Y2026, "reviews": 9000}]
    assert steam_store.match_local(twins, "Pathos", first_page=first_page)["id"] == "1"  # 2 came out later
    twins[1]["released"] = Y2019
    assert steam_store.match_local(twins, "Pathos", first_page=first_page)["id"] == "2"  # 90 times the reviews
    twins[1]["reviews"] = 400
    assert steam_store.match_local(twins, "Pathos", first_page=first_page) is None
    twins[1]["released"] = 0  # an unknown release is never ruled out
    twins[0]["released"] = Y2026
    assert steam_store.match_local(twins, "Pathos", first_page=first_page)["id"] == "2"


def test_matched_apps_get_tags_developers_year_and_rating(tmp_path, steam):
    svc = service(tmp_path, steam)
    result = svc.classify()
    asked = [int(i["appid"]) for r in steam.items for i in r["ids"]]
    assert sorted(asked) == sorted({526870, 427520, 2050650, 1111, 367520, 219990, 413150, 782330})
    assert all(len(r["ids"]) <= steam_store.FACET_COUNT for r in steam.items)
    assert steam.items[0]["data_request"] == {"include_tag_count": steam_store.TAG_COUNT, "include_basic_info": True,
                                              "include_release": True, "include_reviews": True}
    assert result["described"] == 8
    page = svc.get_game("satisfactory")
    assert page["year"] == 2019  # its first release (early access), not the 1.0 date
    assert page["developers"] == ["Coffee Stain Studios"]
    assert [g["id"] for g in page["genre_tags"]] == ["1695", "599", "21"]  # menu genres, Steam's order
    assert page["genre_tags"][1] == {"id": "599", "es": "Simulación", "en": "Simulation"}
    assert page["rating"] == {"score": 9, "percent": 97, "reviews": 237502}
    unknown = svc.get_game("unknownindiething")
    assert unknown["year"] == 0 and unknown["developers"] == [] and unknown["rating"] is None
    with svc.store.connect() as conn:  # only the matched apps keep tags: the map stays small
        assert conn.execute("SELECT COUNT(*) FROM steam_facets").fetchone()[0] == 8


def test_a_second_run_within_the_week_asks_the_store_nothing(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.classify()
    queries, items, hits = len(steam.queries), len(steam.items), len(steam.site.hits)
    result = svc.classify()
    assert result["pages"] == 0 and len(steam.queries) == queries and len(steam.items) == items
    assert len(steam.site.hits) == hits  # tag names are kept too
    # a new catalog title is matched against the stored map; only its app's facets are asked
    svc._save_batch([(SITE + "some-store-game-free-download/", FIRST_PAGE)])
    FACETS[3000000] = {"tags": [19], "devs": ["Someone"], "released": Y2023, "reviews": 1, "score": 0, "percent": 0}
    try:
        result = svc.classify()
    finally:
        del FACETS[3000000]
    assert result["pages"] == 0 and len(steam.queries) == queries
    assert matches(svc)["somestoregame"] == "3000000"
    assert [int(i["appid"]) for i in steam.items[-1]["ids"]] == [3000000]


def test_a_week_later_the_store_is_paged_again(tmp_path, steam, monkeypatch):
    svc = service(tmp_path, steam)
    svc.classify()
    queries = len(steam.queries)
    with svc.store.write() as conn:
        svc.store.set_meta(conn, "facets_pass_done", repr(1.0))
    assert svc.classify()["pages"] == 3 and len(steam.queries) == queries + 3


def test_a_refused_page_keeps_the_pages_done_and_the_next_run_resumes(tmp_path, steam):
    svc = service(tmp_path, steam)
    steam.fail_at = 10
    result = svc.classify()
    assert result["errors"] and "429" in result["errors"][0]
    assert result["pages"] == 2
    with svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM steam_apps").fetchone()[0] == 10
    assert steam.items == []  # matching waits for a complete map
    steam.fail_at = None
    svc.steam = local_steam(steam.site)  # a fresh cooldown (the real one waits 15 minutes)
    before = len(steam.queries)
    result = svc.classify()
    assert result["errors"] == [] and result["pages"] == 1
    assert [q["query"]["start"] for q in steam.queries[before:]] == [10]
    assert matches(svc)["satisfactory"] == "526870"


def test_cancel_stops_the_pass_and_keeps_its_pages(tmp_path, steam):
    svc = service(tmp_path, steam)
    cancel = threading.Event()

    def progress(info):
        if info["step"] == "store" and info["done"] >= 5:
            cancel.set()

    with pytest.raises(GameDockError, match="Cancelado"):
        svc.classify(progress=progress, cancel=cancel)
    with svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM steam_apps").fetchone()[0] >= 5
    assert svc.store.meta("facets_pass_next") in ("5", "10")


def test_the_refresh_runs_the_job_once_it_has_started(tmp_path, steam, monkeypatch):
    svc = service(tmp_path, steam)
    empty = b'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></sitemapindex>'
    monkeypatch.setattr(svc, "_fetch_checked", lambda url, *a, **k: (empty, url))
    svc.sync_index(incremental=True)
    assert steam.queries == []  # never classified: a refresh alone does not start the store pass
    svc.classify()
    with svc.store.write() as conn:
        svc.store.set_meta(conn, "facets_pass_done", repr(1.0))  # a week has passed
    before = len(steam.queries)
    result = svc.sync_index(incremental=True)
    assert result["facets"]["pages"] == 3 and len(steam.queries) == before + 3
    assert "Cancelado" not in result["errors"]


# ---- search_games: genre, decade, tags, sorts and the counts ------------------------------------------


@pytest.fixture
def classified(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.classify()
    return svc


def keys(result) -> list[str]:
    return [c["key"] for c in result["items"]]


def test_a_genre_shows_only_its_games(classified):
    assert set(keys(classified.search_games("", genre="599", limit=50))) == {
        "satisfactory", "factorio", "coffeeshopsimulator", "stardewvalley"}
    assert classified.search_games("", genre="599")["total"] == 4
    assert set(keys(classified.search_games("factorio", genre="599"))) == {"factorio"}  # the search combines
    # games without a match, and matched games with no menu genre, are «Sin clasificar»
    assert set(keys(classified.search_games("", genre="none", limit=50))) == {"terraria", "unknownindiething"}


def test_a_decade_uses_the_year_the_game_first_came_out(classified):
    assert set(keys(classified.search_games("", decade="2010", limit=50))) == {
        "satisfactory", "factorio", "hollowknight", "grimdawn", "stardewvalley"}
    assert set(keys(classified.search_games("", decade="2020", limit=50))) == {
        "residentevil4", "coffeeshopsimulator", "doometernal"}
    assert set(keys(classified.search_games("", decade="none", limit=50))) == {"terraria", "unknownindiething"}
    assert set(keys(classified.search_games("", decade="2010", genre="599", limit=50))) == {
        "satisfactory", "factorio", "stardewvalley"}


def test_tags_must_all_be_there_as_in_the_store(classified):
    assert set(keys(classified.search_games("", tags=["7332"], limit=50))) == {"satisfactory", "factorio"}
    assert set(keys(classified.search_games("", tags=["7332", "1695"], limit=50))) == {"satisfactory"}
    assert keys(classified.search_games("", tags=["7332", "1667"], limit=50)) == []


def test_release_rating_and_developer_sorts(classified):
    newest = keys(classified.search_games("", sort="newest", limit=50))
    assert newest[:3] == ["residentevil4", "coffeeshopsimulator", "doometernal"] or newest[0] == "residentevil4"
    assert newest[-2:] and set(newest[-2:]) == {"terraria", "unknownindiething"}  # no year: last
    oldest = keys(classified.search_games("", sort="oldest", limit=50))
    assert oldest[0] in ("factorio", "grimdawn", "stardewvalley") and set(oldest[-2:]) == {"terraria",
                                                                                         "unknownindiething"}
    rating = keys(classified.search_games("", sort="rating", limit=50))
    # score first, then the review count: Stardew (9, 600k), Hollow Knight (9, 300k), Satisfactory (9, 237k)
    assert rating[:3] == ["stardewvalley", "hollowknight", "satisfactory"]
    assert set(rating[-2:]) == {"terraria", "unknownindiething"}
    developer = classified.search_games("", sort="developer", limit=50)
    assert [c["developer"] for c in developer["items"][:3]] == ["CAPCOM Co., Ltd.", "Coffee Stain Studios",
                                                               "ConcernedApe"]
    assert developer["items"][-1]["developer"] == ""
    card = next(c for c in developer["items"] if c["key"] == "satisfactory")
    assert card["year"] == 2019 and card["rating"] == {"score": 9, "percent": 97, "reviews": 237502}
    with pytest.raises(GameDockError):
        classified.search_games("", sort="nonsense")


def test_counts_follow_the_search_and_the_other_choices(classified):
    counts = classified.facets("")
    genres = {g["id"]: g for g in counts["genres"]}
    assert genres["599"]["count"] == 4 and genres["599"]["es"] == "Simulación" and genres["599"]["en"] == "Simulation"
    assert genres["19"]["count"] == 4  # Resident Evil 4, Hollow Knight, Grim Dawn, DOOM Eternal
    assert "492" not in genres  # Indie is not a genre
    assert counts["genres"] == sorted(counts["genres"], key=lambda g: -g["count"])  # most games first
    assert counts["unclassified"] == {"genre": 2, "decade": 2}
    assert counts["any"] == {"genre": len(SLUGS), "decade": len(SLUGS)} and counts["total"] == len(SLUGS)
    assert [d["id"] for d in counts["decades"]] == ["2020", "2010"]
    assert {d["id"]: d["count"] for d in counts["decades"]} == {"2020": 3, "2010": 5}
    tags = {t["id"]: t for t in counts["tags"]}
    assert tags["7332"]["count"] == 2 and tags["7332"]["es"] == "Construcción de bases"
    assert counts["tags"][0]["count"] >= counts["tags"][-1]["count"]
    # a decade chosen: the genre counts follow it, the decade counts do not
    narrowed = classified.facets("", decade="2020")
    assert {g["id"]: g["count"] for g in narrowed["genres"]}.get("599") == 1
    assert {d["id"]: d["count"] for d in narrowed["decades"]} == {"2020": 3, "2010": 5}
    assert narrowed["any"] == {"genre": 3, "decade": len(SLUGS)} and narrowed["total"] == 3
    assert classified.facets("hollow")["total"] == 1
    assert {t["id"] for t in classified.facets("", tags=["7332"])["tags"]} >= {"7332", "1695", "599"}


def test_before_any_pass_every_game_is_unclassified(tmp_path, steam):
    svc = service(tmp_path, steam)
    counts = svc.facets("")
    assert counts["genres"] == [] and counts["decades"] == [] and counts["tags"] == []
    assert counts["unclassified"]["genre"] == len(SLUGS)
    assert svc.search_games("", genre="none")["total"] == len(SLUGS)
    assert len(keys(svc.search_games("", sort="newest", limit=50))) == len(SLUGS)


def test_genre_menu_is_bounded_and_leaves_out_non_genres():
    assert len(catalog.GENRES) <= 20
    assert not {"492", "493", "113"} & set(catalog.GENRES)  # Indie, Early Access, Free to Play
    assert {"19", "21", "122", "9", "599", "597"} <= set(catalog.GENRES)
    assert all(catalog.GENRE_NAMES[g][0] and catalog.GENRE_NAMES[g][1] for g in catalog.GENRES)


def test_a_running_classification_is_visible_to_every_service_of_the_catalog(tmp_path, steam, monkeypatch):
    """Parent's review of #19: the update check classifies through its own CatalogService, so the window's must
    see that run's progress (classify_status), and nothing once it ends."""
    svc = service(tmp_path, steam)
    other = CatalogService(tmp_path / "data")
    gate, entered = threading.Event(), threading.Event()
    real_page = svc.steam.store_page

    def slow_page(start, cancel=None, count=None):
        entered.set()
        assert gate.wait(5)
        return real_page(start, cancel, count)

    monkeypatch.setattr(svc.steam, "store_page", slow_page)
    assert other.classify_status() is None
    worker = threading.Thread(target=svc.classify)
    worker.start()
    try:
        assert entered.wait(5)
        status = other.classify_status()
        assert status is not None and status["phase"] == "facets" and status["step"] == "store"
    finally:
        gate.set()
        worker.join(10)
    assert not worker.is_alive()
    assert other.classify_status() is None and svc.classify_status() is None

