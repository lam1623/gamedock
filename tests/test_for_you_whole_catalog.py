# ruff: noqa: F811  (fixtures re-exported from test_catalog_facets / test_catalog are used as arguments)
"""#20: "Para ti" over the whole classified catalog, ranked once and kept until what it compares changes.

The classification (#19) describes every matched app through GetItems, and that answer carries each tag's vote
weight: the data "Para ti" (#14) compares. A catalog classified by an earlier build kept only Steam's tag order
(strongest first); its games compare by that order until the next pass stores the weights. The local server of
test_catalog_facets stands in for Steam; no public host is contacted.
"""
from __future__ import annotations

import json
import threading
import time

import pytest
from test_catalog import allow_loopback  # noqa: F401
from test_catalog_facets import FACETS, service, steam  # noqa: F401
from test_likes import APPIDS, ITEMS, catalog

from gamedock import recommend
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError


def counted_rank(monkeypatch, delay: float = 0.0) -> list[int]:
    calls: list[int] = []
    real = recommend.rank

    def rank(*args, **kwargs):
        calls.append(1)
        if delay:
            time.sleep(delay)
        return real(*args, **kwargs)

    monkeypatch.setattr(recommend, "rank", rank)
    return calls


def keys(result) -> list[str]:
    return [item["key"] for item in result["items"]]


# ---- the data: weights from the classification, Steam's order before it kept them ---------------------


def test_the_classification_keeps_each_tag_weight_for_para_ti(tmp_path, steam):
    svc = service(tmp_path, steam)
    svc.classify()
    assert len(steam.items) == 1  # one GetItems request described every matched app: nothing more is asked
    with svc.store.connect() as conn:
        items = {r["appid"]: r for r in conn.execute("SELECT appid, tags, developers FROM steam_items")}
    assert set(items) == {str(appid) for appid in FACETS}
    assert json.loads(items["526870"]["tags"]) == {"7332": 1000.0, "1695": 999.0, "599": 998.0, "21": 997.0,
                                                   "1685": 996.0}
    assert json.loads(items["526870"]["developers"]) == ["Coffee Stain Studios"]
    svc.set_mark("satisfactory", "love")
    result = svc.recommend_games()
    assert result["scored"] == len(FACETS)  # every classified game is compared, with no enrichment run
    assert result["pending"] == 0
    assert keys(result)[:2] == ["factorio", "coffeeshopsimulator"]  # base building and simulation, then simulation
    assert "satisfactory" not in keys(result) and "grimdawn" not in keys(result)  # marked; nothing in common


def facets_without_weights(svc: CatalogService, apps: dict[str, dict]) -> None:
    """What a build before #20 stored for described apps: Steam's tag ids in its order, no weights."""
    rows = []
    for appid, item in apps.items():
        order = sorted(item["tags"], key=lambda tag: -item["tags"][tag])  # Steam lists the strongest first
        rows.append((int(appid), f",{','.join(order)},", item["developers"][0], json.dumps(item["developers"])))
    with svc.store.write() as conn:
        conn.executemany("INSERT INTO steam_facets (appid, tags, developer, developers, tried) VALUES (?, ?, ?, ?, 1)",
                         rows)


def test_a_catalog_classified_before_the_weights_compares_every_game_by_steam_order(tmp_path):
    svc = catalog(tmp_path, items=False)
    for key, appid in APPIDS.items():
        svc._set_game(key, art_appid=appid)
    facets_without_weights(svc, ITEMS)
    svc.set_mark("satisfactory", "love")
    result = svc.recommend_games()
    assert result["scored"] == len(ITEMS) and result["pending"] == 0
    assert keys(result)[:3] == ["dysonsphereprogram", "factorio", "shapez2"]  # as with the weights
    assert result["items"][0]["reason_key"] == "satisfactory"


def test_steam_order_gives_the_strongest_tag_the_most_weight():
    assert recommend.order_weights(["7332", "1702", "9"]) == {"7332": 3.0, "1702": 2.0, "9": 1.0}
    assert recommend.order_weights([]) == {}


def test_stored_weights_win_over_the_tag_order(tmp_path):
    svc = catalog(tmp_path)  # every app described with its weights
    # Dyson Sphere Program's facets in the reverse order: read instead of the weights, it would fall to third
    with svc.store.write() as conn:
        conn.execute("INSERT INTO steam_facets (appid, tags, tried) VALUES (1366540, ',599,9,1702,7332,', 1)")
    svc.set_mark("satisfactory", "love")
    assert keys(svc.recommend_games())[:3] == ["dysonsphereprogram", "factorio", "shapez2"]


# ---- ranked once, kept until what it compares changes -------------------------------------------------


def test_para_ti_is_ranked_once_until_what_it_compares_changes(tmp_path, monkeypatch):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    calls = counted_rank(monkeypatch)
    first = svc.recommend_games(limit=5)
    assert svc.recommend_games(limit=3)["items"] == first["items"][:3]
    assert len(calls) == 1  # opening "Para ti" again ranks nothing
    svc.set_mark("factorio", "like")
    svc.recommend_games()
    assert len(calls) == 2  # a mark changed
    svc.set_library([{"source_key": "dysonsphereprogram", "name": "Dyson Sphere Program"}])
    assert "dysonsphereprogram" not in keys(svc.recommend_games())
    assert len(calls) == 3  # the library changed
    svc._save_steam_items({"2300320": {"tags": {"7332": 10.0}}})
    svc.recommend_games()
    assert len(calls) == 4  # Steam data changed
    other = CatalogService(tmp_path / "data")  # another service of the catalog (the update check's refresh)
    with other.store.write() as conn:
        conn.execute("INSERT INTO steam_facets (appid, tags, tried) VALUES (268910, ',3871,', 5)")
    svc.recommend_games()
    assert len(calls) == 5  # what another service stored is seen too


def test_covers_found_while_browsing_do_not_rank_again(tmp_path, monkeypatch):
    """Found in the live check on a copy of his data: every cover fetched for a classified game records its Steam
    app on the game (and a store search can record a match), which changed the kept ranking's stamp, so opening
    "Para ti" ranked again (0.7 s) right after the background preparation. Neither changes what is compared."""
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    calls = counted_rank(monkeypatch)
    first = svc.recommend_games()
    svc._set_game("unknownthing", art_appid="999999")  # the cover pipeline after a store search
    with svc.store.write() as conn:
        conn.execute("INSERT INTO steam_matches (key, appid, name, tried) VALUES ('unknownthing', '999999',"
                     " 'Unknown Thing', 1)")
    assert svc.recommend_games()["items"] == first["items"]
    assert len(calls) == 1


def test_two_callers_at_once_share_one_ranking(tmp_path, monkeypatch):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    calls = counted_rank(monkeypatch, delay=0.3)
    results: list[dict] = []
    threads = [threading.Thread(target=lambda: results.append(svc.recommend_games())) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert len(calls) == 1  # the background preparation and the opened "Para ti" do not rank twice
    assert len(results) == 2 and results[0]["items"] == results[1]["items"]


def test_a_cancelled_ranking_stops_and_leaves_nothing_half_done(tmp_path):
    svc = catalog(tmp_path)
    svc.set_mark("satisfactory", "love")
    stop = threading.Event()
    stop.set()
    with pytest.raises(GameDockError):
        svc.recommend_games(cancel=stop)
    assert keys(svc.recommend_games())[:1] == ["dysonsphereprogram"]  # the next caller ranks normally


def test_the_ranking_checks_for_cancel_while_it_runs():
    stop = threading.Event()
    seen = []

    class Watch:
        def is_set(self) -> bool:
            seen.append(1)
            return len(seen) > 1  # set once the ranking has started

    item = recommend.features(tags={"7332": 1.0})
    candidates = {f"g{i}": item for i in range(5000)}
    with pytest.raises(recommend.Cancelled):
        recommend.rank(candidates, {"m": ("love", item)}, cancel=Watch())
    assert 1 < len(seen) < 5000  # checked now and then, not once per game
    assert recommend.rank(candidates, {"m": ("love", item)}, 2, cancel=stop)  # an unset event changes nothing


# ---- the share of each mark with the whole catalog -------------------------------------------------------


def test_a_mark_left_only_barely_alike_games_takes_no_turns():
    """#20 on a copy of his catalog: with three loved Battlefields, a liked Battlefield 4 was left only games 0.25-0.29
    alike to it (its real look-alikes count for the loved ones, which weigh twice), such as the RTS 8-Bit Invaders,
    and its share of the list put them 8th, 16th, 24th... A liked game of another genre keeps its share."""
    feat = recommend.features
    marked = {"a": ("love", feat(tags={"1": 100})),
              "b": ("like", feat(tags={"1": 100, "3": 40})),  # like "a": its look-alikes are a's
              "c": ("like", feat(tags={"7": 100}))}  # another genre
    candidates = {f"a{i}": feat(tags={"1": 100, f"9{i}": 10 * i}) for i in range(1, 7)}
    candidates |= {f"c{i}": feat(tags={"7": 100, f"6{i}": 10 * i}) for i in range(1, 3)}
    candidates["w"] = feat(tags={"3": 100, "8": 100})  # 0.26 alike to "b", nothing to the others
    ranked = [r["key"] for r in recommend.rank(candidates, marked)]
    assert ranked == ["a1", "a2", "c1", "a3", "a4", "c2", "a5", "a6", "w"]  # "w" by its score, after the rest


def test_alike_enough_counts_every_mark_a_game_resembles():
    """Guard for the rule above: a game somewhat like all three loved games (0.41 each) scores above one quite like a
    single one (0.61) and keeps its place in its mark's turns; judged by its single best mark it would stop them and
    send both after the liked game's look-alikes."""
    feat = recommend.features
    loved = {k: ("love", feat(tags={"1": 100, t: 100})) for k, t in (("x", "2"), ("y", "3"), ("z", "4"))}
    marked = {**loved, "s": ("like", feat(tags={"5": 100}))}
    candidates = {"wide": feat(tags={"1": 100, "6": 140}),  # 0.41 to x, y and z
                  "single": feat(tags={"2": 100, "7": 60}),  # 0.61 to x only
                  "s1": feat(tags={"5": 100, "8": 10}), "s2": feat(tags={"5": 100, "8": 20})}
    assert [r["key"] for r in recommend.rank(candidates, marked)] == ["wide", "single", "s1", "s2"]
