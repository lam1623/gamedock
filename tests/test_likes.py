"""#14: "Me gusta" / "Me encanta" marks kept in the catalog database, and "Para ti" built from them.

Games are seeded through CatalogService._save_batch (what sync_index calls per sitemap); the Steam data a
recommendation compares (store tags, developers, publishers) is written with the same helper the
enrichment uses. No public host is contacted.
"""
from __future__ import annotations

import inspect

import pytest
from fakes_redesign import FakeCatalog

from gamedock import recommend
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

SITE = "https://repack-games.com/"
SLUGS = ["satisfactory-free-download", "dyson-sphere-program-free-download", "factorio-free-download",
         "shapez-2-free-download", "hollow-knight-free-download", "stardew-valley-free-download",
         "farming-simulator-25-free-download", "cuphead-free-download", "unknown-thing-free-download"]

# real Steam tag ids (IStoreService/GetTagList): 1702 Crafting, 7332 Base Building, 9 Strategy,
# 1662 Survival, 599 Simulation, 1695 Open World, 1666 Card Game, 4182 Singleplayer, 3871 2D, 1734 Fast-Paced
FACTORY = {"tags": {"7332": 1000, "1702": 900, "9": 600, "599": 500, "1695": 400}}
ITEMS = {
    "526870": {**FACTORY, "developers": ["Coffee Stain Studios"], "publishers": ["Coffee Stain Publishing"]},
    "1366540": {"tags": {"7332": 950, "1702": 850, "9": 700, "599": 400}, "developers": ["Youthcat Studio"],
                "publishers": ["Gamera Games"]},
    "427520": {"tags": {"7332": 900, "1702": 800, "9": 800, "4182": 300}, "developers": ["Wube Software LTD."],
               "publishers": ["Wube Software LTD."]},
    "2162800": {"tags": {"7332": 500, "9": 800, "1702": 300}, "developers": ["tobspr Games"],
                "publishers": ["tobspr Games"]},
    "367520": {"tags": {"3871": 1000, "1734": 600, "4182": 500}, "developers": ["Team Cherry"],
               "publishers": ["Team Cherry"]},
    "413150": {"tags": {"599": 900, "1662": 300, "4182": 600, "3871": 500}, "developers": ["ConcernedApe"],
               "publishers": ["ConcernedApe"]},
    "2300320": {"tags": {"599": 1000, "4182": 400}, "developers": ["GIANTS Software"],
                "publishers": ["GIANTS Software"]},
    "268910": {"tags": {"3871": 900, "1734": 800, "4182": 600}, "developers": ["Studio MDHR Entertainment Inc."],
               "publishers": ["Studio MDHR Entertainment Inc."]},
}
APPIDS = {"satisfactory": "526870", "dysonsphereprogram": "1366540", "factorio": "427520", "shapez2": "2162800",
          "hollowknight": "367520", "stardewvalley": "413150", "farmingsimulator25": "2300320", "cuphead": "268910"}


def catalog(tmp_path, *, items=True) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc._save_batch([(SITE + slug + "/", "2025-09-10T10:00:00+00:00") for slug in SLUGS])
    svc.search_games("")  # groups the pages
    if items:
        for key, appid in APPIDS.items():
            svc._set_game(key, art_appid=appid)
        svc._save_steam_items(ITEMS)
    return svc


# --- marks -----------------------------------------------------------------------------------------


def test_a_mark_is_set_cleared_and_shown_on_the_game_page(tmp_path):
    svc = catalog(tmp_path, items=False)
    assert svc.get_game("satisfactory")["mark"] == ""
    assert svc.marks() == {}
    assert svc.set_mark("satisfactory", "love") == {"key": "satisfactory", "mark": "love"}
    assert svc.get_game("satisfactory")["mark"] == "love"
    assert svc.set_mark("satisfactory", "like")["mark"] == "like"  # one mark per game: it replaces
    assert svc.marks() == {"satisfactory": "like"}
    assert svc.set_mark("satisfactory", "") == {"key": "satisfactory", "mark": ""}
    assert svc.marks() == {} and svc.get_game("satisfactory")["mark"] == ""


def test_marks_are_kept_across_a_restart(tmp_path):
    svc = catalog(tmp_path, items=False)
    svc.set_mark("satisfactory", "love")
    svc.set_mark("hollowknight", "like")
    again = CatalogService(tmp_path / "data")
    assert again.marks() == {"satisfactory": "love", "hollowknight": "like"}
    assert again.get_game("hollowknight")["mark"] == "like"


@pytest.mark.parametrize(("key", "mark"), [("satisfactory", "favourite"), ("satisfactory", None),
                                           ("nosuchgame", "love"), ("Bad Key", "like"), ("", "like")])
def test_bad_marks_and_unknown_games_are_refused(tmp_path, key, mark):
    svc = catalog(tmp_path, items=False)
    with pytest.raises(GameDockError):
        svc.set_mark(key, mark)
    assert svc.marks() == {}


def test_cards_of_search_games_carry_no_mark_field_change(tmp_path):
    # the grid's cards keep the contract shape; the mark lives on the game page and in marks()
    svc = catalog(tmp_path, items=False)
    svc.set_mark("factorio", "love")
    card = next(c for c in svc.search_games("factorio")["items"] if c["key"] == "factorio")
    assert "mark" not in card


# --- the recommender over fixture data -----------------------------------------------------------


def test_nothing_marked_gives_the_empty_state(tmp_path):
    svc = catalog(tmp_path)
    result = svc.recommend_games()
    assert result["items"] == [] and result["marked"] == 0
    assert result["scored"] == len(ITEMS)  # coverage: games with data to compare


def test_a_loved_factory_game_recommends_factory_games_with_their_reason(tmp_path):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    result = svc.recommend_games()
    keys = [item["key"] for item in result["items"]]
    assert keys[:3] == ["dysonsphereprogram", "factorio", "shapez2"]
    assert "satisfactory" not in keys  # already marked
    assert "hollowknight" not in keys and "cuphead" not in keys  # nothing in common
    first = result["items"][0]
    assert first["reason_key"] == "satisfactory" and first["reason_mark"] == "love"
    assert first["reason_title"] == svc.get_game("satisfactory")["title"]
    assert first["title"] and "cover_path" in first and first["score"] > 0
    assert result["marked"] == 1 and result["pending"] == 0


def test_me_encanta_weighs_more_than_me_gusta(tmp_path):
    svc = catalog(tmp_path)
    # Factorio and Stardew Valley are equally close to the game each one is closest to; the loved one weighs twice
    svc.set_mark("shapez2", "love")
    svc.set_mark("farmingsimulator25", "like")
    items = svc.recommend_games()["items"]
    by_key = {item["key"]: item for item in items}
    assert by_key["factorio"]["reason_key"] == "shapez2" and by_key["factorio"]["reason_mark"] == "love"
    assert by_key["stardewvalley"]["reason_key"] == "farmingsimulator25"
    assert by_key["stardewvalley"]["reason_mark"] == "like"
    assert by_key["factorio"]["score"] > by_key["stardewvalley"]["score"]
    # the list leads with the loved side and gives it two places of every three (recommend.share, parent's
    # review: by score alone the liked side came after every loved look-alike)
    assert [item["reason_mark"] for item in items[:3]] == ["love", "love", "like"]
    # the same pair with the marks swapped puts the loved side first
    svc.set_mark("shapez2", "like")
    svc.set_mark("farmingsimulator25", "love")
    items = svc.recommend_games()["items"]
    by_key = {item["key"]: item for item in items}
    assert items[0]["key"] == "stardewvalley" and items[0]["reason_mark"] == "love"
    assert by_key["stardewvalley"]["score"] > by_key["factorio"]["score"]


def test_installed_games_are_left_out(tmp_path):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    svc.set_library([{"id": "g1", "name": "Factorio", "source_key": "factorio", "source_entry_id": "",
                      "installed_label": ""},
                     # imported without a source key: matched by its name, like the library page does
                     {"id": "g2", "name": "Dyson Sphere Program (local)", "source_key": ""}])
    keys = [item["key"] for item in svc.recommend_games()["items"]]
    assert "factorio" not in keys and "dysonsphereprogram" not in keys
    assert keys[0] == "shapez2"


def test_a_marked_game_without_data_is_pending_not_an_error(tmp_path):
    svc = catalog(tmp_path)
    svc.set_mark("unknownthing", "love")  # no Steam app, no genres: nothing to compare yet
    result = svc.recommend_games()
    assert result["items"] == [] and result["marked"] == 1 and result["pending"] == 1


def test_genres_alone_compare_when_a_game_has_no_store_tags(tmp_path):
    svc = catalog(tmp_path, items=False)
    svc._set_game("satisfactory", genres='["Simuladores", "Acceso anticipado"]')
    svc._set_game("factorio", genres='["Simuladores", "Estrategia"]')
    svc._set_game("cuphead", genres='["Acción"]')
    svc.set_mark("satisfactory", "love")
    result = svc.recommend_games()
    assert [item["key"] for item in result["items"]] == ["factorio"]
    assert result["scored"] == 3


def test_recommendations_are_bounded(tmp_path):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    assert len(svc.recommend_games(limit=2)["items"]) == 2


def test_score_function_is_pure_and_explains_itself():
    marked = {"a": ("love", recommend.features(tags={"1": 100, "2": 50})),
              "b": ("like", recommend.features(tags={"3": 100}))}
    candidates = {"x": recommend.features(tags={"1": 90, "2": 60}), "y": recommend.features(tags={"3": 100}),
                  "z": recommend.features(tags={"9": 100})}
    ranked = recommend.rank(candidates, marked)
    assert [r["key"] for r in ranked] == ["x", "y"]
    assert ranked[0]["reason_key"] == "a" and ranked[1]["reason_key"] == "b"
    assert recommend.WEIGHTS["love"] > recommend.WEIGHTS["like"]


# --- contract -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["set_mark", "marks", "recommend_games", "enrich_recommendations"])
def test_the_fake_keeps_the_real_signature(name):
    assert inspect.signature(getattr(FakeCatalog, name)) == inspect.signature(getattr(CatalogService, name))


def test_a_best_seller_goes_first_among_nearly_as_alike_games():
    """Parent's review of #14: Satisfactory's first 15 look-alikes scored within 13 %; Factorio was fourth."""
    marked = {"m": ("love", recommend.features(tags={"1": 100, "2": 80}))}
    candidates = {"obscure": recommend.features(tags={"1": 100, "2": 75}, popularity=0.2),  # a hair more alike
                  "known": recommend.features(tags={"1": 100, "2": 60}, popularity=1.0)}  # the store's best seller
    assert [r["key"] for r in recommend.rank(candidates, marked)] == ["known", "obscure"]


def test_popularity_never_lifts_a_clearly_less_alike_game_nor_makes_a_candidate():
    marked = {"m": ("love", recommend.features(tags={"1": 100, "2": 80}))}
    candidates = {"alike": recommend.features(tags={"1": 100, "2": 80}),
                  "popular": recommend.features(tags={"1": 100, "3": 100}, popularity=1.0),
                  "stranger": recommend.features(tags={"9": 100}, popularity=1.0)}
    assert [r["key"] for r in recommend.rank(candidates, marked)] == ["alike", "popular"]
    assert recommend.rank({"alike": candidates["alike"]}, marked)[0]["score"] == 2.0  # unknown popularity: no change


@pytest.mark.parametrize(("given", "kept"), [(5, 1.0), (-1, 0.0), ("x", 0.0), (float("nan"), 0.0), (0.4, 0.4)])
def test_popularity_is_kept_between_zero_and_one(given, kept):
    assert recommend.features(tags={"1": 1}, popularity=given)["popularity"] == kept


def _shared_case(second_mark: str) -> list[str]:
    """Six games like "a" (loved) all score above three games like "b"; the order a1..a6, b1..b3 by score."""
    marked = {"a": ("love", recommend.features(tags={"1": 100})),
              "b": (second_mark, recommend.features(tags={"2": 100}))}
    candidates = {f"a{i}": recommend.features(tags={"1": 100, f"9{i}": 10 * i}) for i in range(1, 7)}
    candidates |= {f"b{i}": recommend.features(tags={"2": 100, f"8{i}": 10 * i}) for i in range(1, 4)}
    return [r["key"] for r in recommend.rank(candidates, marked)]


def test_each_marked_game_gets_a_share_of_the_list_by_its_mark():
    """Parent's review of #14: a loved game's look-alikes filled the visible rows, the first game like the
    liked one was 28th on the owner's catalog. Me encanta keeps twice the share of Me gusta."""
    assert _shared_case("like") == ["a1", "a2", "b1", "a3", "a4", "b2", "a5", "a6", "b3"]
    assert _shared_case("love") == ["a1", "b1", "a2", "b2", "a3", "b3", "a4", "a5", "a6"]


def test_sharing_keeps_the_order_inside_each_reason_and_alone():
    rows = [{"key": k, "score": s, "reason_key": "a", "reason_mark": "love"} for k, s in (("x", 3.0), ("y", 2.0))]
    assert recommend.share(rows, {"a": 2.0}) == rows  # one reason: unchanged
    assert recommend.share([], {"a": 2.0}) == []

