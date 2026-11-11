# ruff: noqa: F811  (fixtures re-exported from test_catalog / test_artwork are used as arguments)
"""Covers and screenshots appear fast (#15), against local servers and the contract fakes only.

Measured on the owner's catalog (docs/redesign-artspeed-handoff.md): every Steam request waited on one
1-per-second bucket, a new app spent four CDN 404s and an appdetails call to end on a landscape header the
card refuses, and the page's screenshots came one after another. These tests pin the fixes: CDN images on
their own bounded pace, a 404 that moves to the next file instead of the next mirror, the portrait cover
of new apps read from the store's batch item API, parallel screenshots, and a grid that asks for more
visible cards at once, prefetches the next screen and leaves the store to an open game page.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from fakes_redesign import FakeCatalog  # noqa: F401  (imported for the harness below)
from PySide6.QtGui import QImage
from test_artwork import (  # noqa: F401  (fixtures re-exported on purpose)
    APPID,
    allow_loopback,
    jpg,
    search_json,
    seeded_catalog,
    steam_site,
)
from test_redesign_ui import Harness, open_catalog

from gamedock import catalog_media, steam_store
from gamedock.steam_store import SteamStore, TokenBucket
from gamedock.ui import catalog_games, covers

NEW_APP = "3768760"
OTHER_APP = "4423270"
ITEMS_PATH = "/IStoreBrowseService/GetItems/v1/"


class CountingBucket(TokenBucket):
    def __init__(self):
        super().__init__(1000, 1000)
        self.taken = 0
        self.reserves: list[int] = []

    def take(self, cancel=None, reserve=0):
        self.taken += 1
        self.reserves.append(reserve)
        return super().take(cancel, reserve)


def client(site, **kw) -> SteamStore:
    args = dict(store_base=site.base, cdn_bases=(f"{site.base}/cdn-a", f"{site.base}/cdn-b"),
                api_base=site.base, asset_base=f"{site.base}/assets", allowed_hosts={"127.0.0.1"},
                bucket=TokenBucket(1000, 1000), cooldown=steam_store._Cooldown(),
                cdn_bucket=TokenBucket(1000, 1000), cdn_cooldown=steam_store._Cooldown())
    args.update(kw)
    return SteamStore(**args)


def item(appid: str, *, portrait: bool = True, name: str = "Game") -> dict:
    assets = {"asset_url_format": f"steam/apps/{appid}/${{FILENAME}}?t=7",
              "header": f"h{appid}/header.jpg", "library_hero": f"r{appid}/library_hero.jpg"}
    if portrait:
        assets.update(library_capsule=f"c{appid}/library_capsule.jpg",
                      library_capsule_2x=f"c{appid}/library_capsule_2x.jpg")
    return {"item_type": 0, "id": int(appid), "appid": int(appid), "success": 1, "type": 0, "name": name,
            "assets": assets}


def items_json(*entries: dict) -> bytes:
    return json.dumps({"response": {"store_items": list(entries)}}).encode()


def asked_ids(path: str) -> list[str]:
    query = parse_qs(urlsplit(path).query)
    body = json.loads(unquote(query["input_json"][0]))
    return [str(entry["appid"]) for entry in body["ids"]]


# ---- the Steam client ---------------------------------------------------------------------------


def test_cdn_images_pace_on_their_own_bucket_and_the_store_keeps_its_pace(steam_site):
    store_bucket, cdn_bucket = CountingBucket(), CountingBucket()
    steam = client(steam_site, bucket=store_bucket, cdn_bucket=cdn_bucket)
    steam_site.routes["/api/storesearch/"] = search_json((APPID, "Satisfactory"))
    steam_site.routes[f"/cdn-a/{APPID}/library_600x900.jpg"] = jpg(600, 900)
    assert steam.image(APPID, ["library_600x900.jpg"]) is not None
    assert (store_bucket.taken, cdn_bucket.taken) == (0, 1)
    steam.search("Satisfactory")
    assert (store_bucket.taken, cdn_bucket.taken) == (1, 1)
    assert steam_store.RATE == 1.0 and steam_store.BURST == 4  # the store's politeness is unchanged


def test_a_404_moves_to_the_next_file_and_only_a_dead_mirror_moves_to_the_next_cdn(steam_site):
    steam_site.routes[f"/cdn-a/{APPID}/header.jpg"] = jpg(460, 215)
    steam = client(steam_site)
    assert steam.image(APPID, ["library_600x900.jpg", "header.jpg"]) is not None
    assert steam_site.cdn_hits() == [f"/cdn-a/{APPID}/library_600x900.jpg", f"/cdn-a/{APPID}/header.jpg"]
    steam_site.hits.clear()
    steam_site.routes[f"/cdn-b/{APPID}/library_600x900.jpg"] = jpg(600, 900)
    dead = client(steam_site, cdn_bases=("http://127.0.0.1:9/cdn-x", f"{steam_site.base}/cdn-b"))
    assert dead.image(APPID, ["library_600x900.jpg"]) is not None  # refused connection: next mirror
    assert steam_site.cdn_hits() == [f"/cdn-b/{APPID}/library_600x900.jpg"]


def test_items_reads_the_hashed_portrait_hero_and_header_of_many_apps_in_one_request(steam_site):
    steam_site.routes[ITEMS_PATH] = items_json(item(NEW_APP), item(OTHER_APP, portrait=False))
    steam = client(steam_site)
    found = steam.items([NEW_APP, OTHER_APP])
    assert len(steam_site.hits) == 1 and asked_ids(steam_site.hits[0]) == [NEW_APP, OTHER_APP]
    assert found[NEW_APP]["cover"] == f"{steam_site.base}/assets/steam/apps/{NEW_APP}/c{NEW_APP}/library_capsule_2x.jpg?t=7"
    assert found[NEW_APP]["hero"].endswith(f"/r{NEW_APP}/library_hero.jpg?t=7")
    assert found[OTHER_APP]["cover"] == "" and found[OTHER_APP]["header"].endswith(f"/h{OTHER_APP}/header.jpg?t=7")
    assert steam.items([]) == {}
    with pytest.raises(steam_store.GameDockError):
        steam.items(["not-an-id"])


def test_items_refuses_asset_urls_off_steam(steam_site):
    hostile = item(NEW_APP)
    hostile["assets"]["asset_url_format"] = "//evil.example/${FILENAME}"
    steam_site.routes[ITEMS_PATH] = items_json(hostile)
    steam = client(steam_site, asset_base="https://evil.example")
    assert steam.items([NEW_APP])[NEW_APP] == {"cover": "", "hero": "", "header": ""}


# ---- catalog games ------------------------------------------------------------------------------


def new_app_site(site, appid: str = NEW_APP, name: str = "007 First Light") -> None:
    site.routes["/api/storesearch/"] = search_json((appid, name))
    site.routes[ITEMS_PATH] = items_json(item(appid, name=name))
    site.routes[f"/assets/steam/apps/{appid}/c{appid}/library_capsule_2x.jpg"] = jpg(600, 900)
    site.routes[f"/assets/steam/apps/{appid}/r{appid}/library_hero.jpg"] = jpg(1920, 620)


def fast_catalog(tmp_path, site, pages):
    svc = seeded_catalog(tmp_path, site, pages)
    svc.steam = client(site)
    return svc


def test_a_new_app_takes_its_portrait_cover_from_the_store_items_not_a_landscape_header(tmp_path, steam_site):
    new_app_site(steam_site)
    svc = fast_catalog(tmp_path, steam_site, (("007-first-light-free-download", "2026-10-18"),))
    card = svc.game_art("007firstlight")
    cover = Path(card["cover_path"])
    assert cover.name == "portrait.jpg" and QImage(str(cover)).height() > QImage(str(cover)).width()
    assert steam_site.api_hits("appdetails") == 0
    plain = [h for h in steam_site.cdn_hits() if h.startswith("/cdn-")]
    assert plain == [f"/cdn-a/{NEW_APP}/library_600x900.jpg"]  # one 404, on one mirror
    before = len(steam_site.hits)
    assert svc.game_art("007firstlight")["cover_path"] == card["cover_path"]
    assert len(steam_site.hits) == before  # cached: no request
    page = svc.game_art("007firstlight", hero=True)
    assert Path(page["hero_path"]).is_file()  # the hashed hero, after the plain name 404s


def test_store_items_are_asked_once_for_every_app_waiting_on_a_portrait(tmp_path, steam_site):
    new_app_site(steam_site)
    steam_site.routes[ITEMS_PATH] = items_json(item(NEW_APP), item(OTHER_APP))
    steam_site.routes[f"/assets/steam/apps/{OTHER_APP}/c{OTHER_APP}/library_capsule_2x.jpg"] = jpg(600, 900)
    svc = fast_catalog(tmp_path, steam_site, (("007-first-light-free-download", "2026-10-18"),
                                              ("takeover-2-free-download", "2026-10-17")))
    svc._ensure_games()
    with svc.store.write() as conn:  # Takeover 2 was matched and its plain cover is known missing
        conn.execute("UPDATE games SET art_appid=?, art_state='matched' WHERE key='takeover2'", (OTHER_APP,))
        conn.execute("INSERT INTO steam_images (appid, stem, state, tried) VALUES (?, 'cover', 'missing', ?)",
                     (OTHER_APP, time.time()))
    svc.game_art("007firstlight")
    calls = [h for h in steam_site.hits if h.startswith(ITEMS_PATH)]
    assert len(calls) == 1 and set(asked_ids(calls[0])) == {NEW_APP, OTHER_APP}
    other = svc.game_art("takeover2")
    assert Path(other["cover_path"]).name == "portrait.jpg"
    assert len([h for h in steam_site.hits if h.startswith(ITEMS_PATH)]) == 1  # answered by the batch


def test_a_cached_landscape_cover_gives_way_to_the_portrait(tmp_path, steam_site):
    new_app_site(steam_site)
    svc = fast_catalog(tmp_path, steam_site, (("007-first-light-free-download", "2026-10-18"),))
    svc._ensure_games()
    image, kind = catalog_media.decode_bounded(jpg(460, 215)[2])
    encoded, ext = catalog_media.encode(image, kind)
    old = catalog_media.store(svc.root, f"steam-{NEW_APP}", "cover", encoded, ext)  # an older build's header
    with svc.store.write() as conn:
        conn.execute("UPDATE games SET art_appid=?, art_state='matched', cover_path=? WHERE key='007firstlight'",
                     (NEW_APP, old))
        conn.execute("INSERT INTO steam_images (appid, stem, state, tried) VALUES (?, 'cover', 'missing', ?)",
                     (NEW_APP, time.time()))
    card = svc.game_art("007firstlight")
    assert Path(card["cover_path"]).name == "portrait.jpg"
    assert steam_site.api_hits("storesearch") == 0


def test_a_page_downloads_its_screenshots_in_parallel(tmp_path, steam_site):
    from test_artwork import details_json, full_satisfactory

    full_satisfactory(steam_site)
    steam_site.routes[f"/cdn-a/{APPID}/library_600x900.jpg"] = jpg(600, 900)
    state = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def slow_shot(color):
        def route(_handler):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.3)
            with lock:
                state["now"] -= 1
            return jpg(600, 338, color)
        return route

    urls = [f"{steam_site.base}/shots/{i}.jpg" for i in range(6)]
    steam_site.routes["/api/appdetails"] = details_json(APPID, urls)
    for i in range(6):
        steam_site.routes[f"/shots/{i}.jpg"] = slow_shot(0xFF000000 + i)
    svc = fast_catalog(tmp_path, steam_site, (("satisfactory-free-download", "2025-09-10"),))
    start = time.monotonic()
    page = svc.game_art("satisfactory", hero=True, screenshots=True)
    took = time.monotonic() - start
    assert len(page["screenshot_paths"]) == 6 and page["hero_path"] and page["logo_path"]
    assert state["peak"] >= 3  # several screenshots in flight at once, not one after another
    assert took < 6 * 0.3 + 2.0  # generous: the suite may run on a loaded machine


# ---- the catalog grid ---------------------------------------------------------------------------


def coverless(h: Harness) -> None:
    for game in h.catalog._games.values():
        game.update(cover_path="", art_state="unknown")


def visible_keys(panel) -> list[str]:
    return [panel.grid.item(r).data(covers.KEY_ROLE) for r in panel.grid.visible_rows()]


@pytest.fixture
def harness(qtbot, tmp_path):
    made: list[Harness] = []

    def build(**kwargs) -> Harness:
        made.append(Harness(qtbot, tmp_path / f"h{len(made)}", **kwargs))
        return made[-1]

    yield build
    for item_ in made:
        item_.window.close()


def gated_art(h: Harness):
    gate = threading.Event()
    lock = threading.Lock()
    state = {"running": 0, "peak": 0, "keys": [], "page": []}
    original = h.catalog.game_art

    def game_art(key, *, hero=False, screenshots=False, cancel=None):
        with lock:
            if hero:
                state["page"].append(key)
            else:
                state["running"] += 1
                state["peak"] = max(state["peak"], state["running"])
                state["keys"].append(key)
        try:
            if not hero:
                deadline = time.monotonic() + 3
                while not gate.wait(0.02) and time.monotonic() < deadline:
                    if cancel is not None and cancel.is_set():
                        raise steam_store.GameDockError("Cancelado")
            return original(key, hero=hero, screenshots=screenshots, cancel=cancel)
        finally:
            if not hero:
                with lock:
                    state["running"] -= 1

    h.catalog.game_art = game_art
    return gate, state


def test_the_grid_asks_several_visible_cards_at_once_then_prefetches_the_next_screen(harness, qtbot):
    h = harness(catalog_count=80, size=(1440, 900))
    coverless(h)
    gate, state = gated_art(h)
    panel = open_catalog(qtbot, h)
    visible = visible_keys(panel)
    qtbot.waitUntil(lambda: state["running"] >= min(catalog_games.ART_RUNNING, len(visible)), timeout=3000)
    assert 3 <= catalog_games.ART_RUNNING <= 6 and state["peak"] <= catalog_games.ART_RUNNING
    assert set(state["keys"]) <= set(visible)  # the visible cards go first
    gate.set()
    qtbot.waitUntil(lambda: not panel.art_running() and not panel.art_queue(), timeout=5000)
    asked = state["keys"]
    assert set(visible) <= set(asked)
    beyond = [k for k in asked if k not in visible]
    assert beyond and len(beyond) <= len(visible)  # one more screen, prefetched
    order = {k: i for i, k in enumerate(asked)}
    # visible cards are started first (worker threads may enter a few places out of order)
    assert max(order[k] for k in visible) < min(order[k] for k in beyond) + catalog_games.ART_RUNNING


def test_a_game_page_stops_the_running_card_art_and_the_grid_resumes_after(harness, qtbot):
    h = harness(catalog_count=80, size=(1440, 900))
    coverless(h)
    gate, state = gated_art(h)
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: state["running"] >= catalog_games.ART_RUNNING, timeout=3000)
    interrupted = set(panel.art_running())
    panel.show_game(visible_keys(panel)[-1])
    started = len(state["keys"])
    # the running card art is cancelled (its requests would delay the page's), without the gate opening
    qtbot.waitUntil(lambda: bool(state["page"]) and not panel.art_running(), timeout=3000)
    assert not gate.is_set()
    qtbot.wait(200)
    assert len(state["keys"]) == started  # no new card art while the page is open
    gate.set()
    panel.show_browse()
    qtbot.waitUntil(lambda: interrupted <= set(state["keys"][started:]), timeout=5000)  # asked again


def test_cached_covers_decoded_off_screen_are_painted_when_scrolled_into_view(harness, qtbot):
    h = harness(catalog_count=80, size=(1440, 900))
    panel = open_catalog(qtbot, h)
    qtbot.waitUntil(lambda: not panel.images.active_count, timeout=5000)
    bar = panel.grid.verticalScrollBar()
    bar.setValue(bar.value() + panel.grid.viewport().height())

    def painted() -> bool:
        rows = panel.grid.visible_rows()
        cards = [panel._cards[panel.grid.item(r).data(covers.KEY_ROLE)] for r in rows]
        return bool(rows) and all(panel.grid.item(r).data(covers.ART_ROLE) is not None
                                  for r, card in zip(rows, cards, strict=True) if card["cover_path"])

    qtbot.waitUntil(painted, timeout=2000)


def test_screenshots_are_stored_as_they_arrive_while_a_slow_one_is_still_coming(tmp_path, steam_site):
    from test_artwork import details_json, full_satisfactory

    full_satisfactory(steam_site)
    release = threading.Event()

    def stuck(_handler):
        release.wait(5)
        return jpg(600, 338, 0xFF112233)

    urls = [f"{steam_site.base}/shots/{i}.jpg" for i in range(6)]
    steam_site.routes["/api/appdetails"] = details_json(APPID, urls)
    steam_site.routes["/shots/2.jpg"] = stuck  # one CDN answer that takes its time
    svc = fast_catalog(tmp_path, steam_site, (("satisfactory-free-download", "2025-09-10"),))
    result: dict = {}
    worker = threading.Thread(target=lambda: result.update(svc.game_art("satisfactory", hero=True, screenshots=True)))
    worker.start()
    try:
        deadline = time.monotonic() + 4
        partial: dict = {}
        while time.monotonic() < deadline:
            partial = svc.get_game("satisfactory")
            if len(partial["screenshot_paths"]) >= 5 and partial["hero_path"] and partial["description"]:
                break
            time.sleep(0.05)
        assert worker.is_alive()  # game_art still waits for the slow screenshot
        assert len(partial["screenshot_paths"]) == 5 and partial["cover_path"] and partial["hero_path"]
        assert partial["description"].startswith("Satisfactory es un juego")
    finally:
        release.set()
        worker.join(10)
    assert len(result["screenshot_paths"]) == 6
    assert [Path(p).name for p in result["screenshot_paths"]] == [f"shot{i}.jpg" for i in range(1, 7)]


def test_an_open_page_shows_cached_art_before_its_steam_call_returns(harness, qtbot):
    h = harness(catalog_count=12, size=(1440, 900))
    key = "game0"
    shots = list(h.catalog._games[key]["screenshot_paths"])
    h.catalog._games[key]["screenshot_paths"] = []
    gate = threading.Event()
    original, details = h.catalog.game_art, h.catalog.game_details

    def game_art(k, *, hero=False, screenshots=False, cancel=None):
        if hero:
            time.sleep(0.3)  # after the page's first local read
            h.catalog._games[k]["screenshot_paths"] = shots  # stored by the catalog, the call goes on
            gate.wait(5)
        return original(k, hero=hero, screenshots=screenshots, cancel=cancel)

    def game_details(k, entry_id=None, *, cancel=None):
        gate.wait(5)  # the page's details read would show them too: hold it
        return details(k, entry_id, cancel=cancel)

    h.catalog.game_art = game_art
    h.catalog.game_details = game_details
    panel = open_catalog(qtbot, h)
    try:
        panel.show_game(key)
        page = panel.game_page
        qtbot.waitUntil(lambda: page.shot_buttons[0].isVisibleTo(page)
                        and not page.shot_buttons[0].icon().isNull(), timeout=2000)
        assert not gate.is_set()
    finally:
        gate.set()


def test_background_takes_leave_tokens_for_the_page_at_the_same_sustained_rate():
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds

    bucket = TokenBucket(1.0, 4, clock=lambda: clock[0], sleep=sleep)
    bucket.take(reserve=2)
    bucket.take(reserve=2)
    assert clock[0] == 0.0
    bucket.take(reserve=2)  # only two tokens left: the background waits for a third
    assert 0.9 <= clock[0] <= 1.1
    start = clock[0]
    bucket.take()
    bucket.take()  # the page's search and appdetails: no wait
    assert clock[0] == start
    huge = TokenBucket(1.0, 1, clock=lambda: clock[0], sleep=sleep)
    huge.take(reserve=5)  # a reserve the burst cannot hold never blocks forever
    assert clock[0] == start


def test_card_art_is_background_and_page_art_is_not(tmp_path, steam_site):
    from test_artwork import full_satisfactory

    full_satisfactory(steam_site)
    bucket = CountingBucket()
    svc = fast_catalog(tmp_path, steam_site, (("satisfactory-free-download", "2025-09-10"),))
    svc.steam = client(steam_site, bucket=bucket)
    svc.game_art("satisfactory")
    assert bucket.reserves == [steam_store.BACKGROUND_RESERVE]  # the card's title search
    assert not steam_store.in_background()
    svc.game_art("satisfactory", hero=True, screenshots=True)
    assert bucket.reserves[1:] == [0]  # the page's appdetails



# ---- full-size screenshots on open --------------------------------------------------------------


def test_full_screenshot_url_follows_appdetails_path_full():
    thumb = ("https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/108600/e0dd/"
             "ss_e0dd.600x338.jpg?t=1794338497")
    assert steam_store.full_screenshot_url(thumb) == thumb.replace(".600x338.", ".1920x1080.")
    assert steam_store.full_screenshot_url(thumb.split("?")[0]).endswith("ss_e0dd.1920x1080.jpg")
    assert steam_store.full_screenshot_url("https://shared.akamai.steamstatic.com/x/header.jpg") == ""
    assert steam_store.full_screenshot_url("") == ""


def test_game_screenshot_caches_the_full_size_file_of_a_shown_screenshot(tmp_path, steam_site):
    from test_artwork import details_json, full_satisfactory

    full_satisfactory(steam_site)
    thumbs = [f"{steam_site.base}/shots/ss_{i}abc.600x338.jpg?t=1" for i in range(3)]
    steam_site.routes["/api/appdetails"] = details_json(APPID, thumbs)
    for i in range(3):
        steam_site.routes[f"/shots/ss_{i}abc.600x338.jpg"] = jpg(600, 338, 0xFF000000 + i)
        steam_site.routes[f"/shots/ss_{i}abc.1920x1080.jpg"] = jpg(1920, 1080, 0xFF000000 + i)
    steam_site.routes["/shots/ss_0abc.600x338.jpg"] = (404, {}, b"gone")  # the strip shows shots 2 and 3
    svc = fast_catalog(tmp_path, steam_site, (("satisfactory-free-download", "2025-09-10"),))
    page = svc.game_art("satisfactory", hero=True, screenshots=True)
    assert [Path(p).name for p in page["screenshot_paths"]] == ["shot2.jpg", "shot3.jpg"]
    full = svc.game_screenshot("satisfactory", 0)  # the first SHOWN one is Steam's second
    assert Path(full).name == "full2.jpg" and QImage(full).width() == catalog_media.MAX_EDGE
    assert any(h.startswith("/shots/ss_1abc.1920x1080.jpg") for h in steam_site.hits)
    before = len(steam_site.hits)
    assert svc.game_screenshot("satisfactory", 0) == full and len(steam_site.hits) == before
    assert svc.game_screenshot("satisfactory", 5) == "" and svc.game_screenshot("satisfactory", -1) == ""


def test_the_shot_view_shows_the_thumbnail_then_the_full_size_picture(harness, qtbot, tmp_path):
    from fakes_redesign import write_png
    from PySide6.QtWidgets import QLabel, QPushButton, QWidget

    h = harness(catalog_count=3, size=(1440, 900))
    big = write_png(tmp_path / "full" / "big.png", 1280, 720, (10, 20, 30), (200, 210, 220))
    gate = threading.Event()

    def game_screenshot(key, index, *, cancel=None):
        gate.wait(5)
        return str(big)

    h.catalog.game_screenshot = game_screenshot
    panel = open_catalog(qtbot, h)
    panel.show_game("game1")
    shot = panel.game_page.findChild(QPushButton, "catalogShot0")
    qtbot.waitUntil(shot.isVisible, timeout=3000)
    shot.click()
    qtbot.waitUntil(lambda: h.window.findChild(QWidget, "shotDialog") is not None, timeout=2000)
    view = h.window.findChild(QWidget, "shotDialog").findChild(QLabel, "shotView")
    qtbot.waitUntil(lambda: str(view.property("shotSource")).endswith("shot0.png"), timeout=3000)
    gate.set()
    qtbot.waitUntil(lambda: view.property("shotSource") == str(big), timeout=3000)



def test_the_fake_keeps_the_real_game_screenshot_signature():
    import inspect

    from gamedock.catalog import CatalogService

    assert inspect.signature(FakeCatalog.game_screenshot) == inspect.signature(CatalogService.game_screenshot)
