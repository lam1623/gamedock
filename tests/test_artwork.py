# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
"""Steam artwork for catalog games and library records, against a local server only.

The server stands in for store.steampowered.com (storesearch, appdetails) and the two Steam CDNs with
small recorded-shape JSON and images generated in memory. 127.0.0.1 counts as public only through
the `allow_loopback` fixture; every client is built with the local server as its only allowed host,
its own token bucket and its own cooldown, so no test reaches Steam or shares pacing state.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from test_catalog import allow_loopback  # noqa: F401  (fixture re-exported on purpose)
from test_catalog_media import raster

from gamedock import catalog, steam_store
from gamedock.artwork import library_art
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError
from gamedock.service import GameService
from gamedock.steam_store import SteamStore, TokenBucket

PORT = 18741  # the meta child's local test port (falls back to any free port when busy)
APPID = "526870"


class SteamSite:
    """Local stand-in for the Steam store and CDNs. routes: path -> bytes | (status, headers, body)."""

    def __init__(self):
        self.routes: dict = {}
        self.hits: list[str] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                site.hits.append(self.path)
                route = site.routes.get(self.path.split("?")[0], (404, {}, b"not found"))
                if callable(route):
                    route = route(self)
                if isinstance(route, bytes):
                    route = (200, {}, route)
                status, headers, body = route
                body = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                for key, value in {"Content-Type": "application/octet-stream", **headers}.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def api_hits(self, name: str) -> int:
        return sum(1 for h in self.hits if h.startswith(f"/api/{name}"))

    def cdn_hits(self) -> list[str]:
        return [h for h in self.hits if h.startswith("/cdn-")]


def search_json(*items: tuple[str, str]) -> bytes:
    return json.dumps({"total": len(items), "items": [
        {"type": "app", "name": name, "id": int(appid), "tiny_image": "", "metascore": "", "platforms": {}}
        for appid, name in items
    ]}).encode()


def details_json(appid: str, shots: list[str]) -> bytes:
    return json.dumps({appid: {"success": True, "data": {
        "name": "Satisfactory", "steam_appid": int(appid),
        "short_description": "Satisfactory es un juego de <b>construcción de fábricas</b> en primera persona "
                             "&quot;con&quot; exploración.",
        "genres": [{"id": "2", "description": "Estrategia"}, {"id": "28", "description": "Simuladores"}],
        "release_date": {"coming_soon": False, "date": "10 SEP 2024"},
        "screenshots": [{"id": i, "path_thumbnail": url, "path_full": url + "?full"} for i, url in enumerate(shots)],
    }}}).encode()


def png(width, height, color=0xFF3366AA) -> tuple:
    return (200, {"Content-Type": "image/png"}, raster(width, height, "PNG", color))


def jpg(width, height, color=0xFF22AA66) -> tuple:
    return (200, {"Content-Type": "image/jpeg"}, raster(width, height, "JPEG", color))


@pytest.fixture
def steam_site(allow_loopback):
    site = SteamSite()
    yield site
    site.close()


def local_steam(site: SteamSite) -> SteamStore:
    return SteamStore(store_base=site.base, cdn_bases=(f"{site.base}/cdn-a", f"{site.base}/cdn-b"),
                      allowed_hosts={"127.0.0.1"}, bucket=TokenBucket(1000, 1000),
                      cooldown=steam_store._Cooldown(), api_base=site.base, asset_base=f"{site.base}/assets",
                      cdn_bucket=TokenBucket(1000, 1000), cdn_cooldown=steam_store._Cooldown())


def full_satisfactory(site: SteamSite, shots: int = 8) -> None:
    site.routes["/api/storesearch/"] = search_json(("1", "Satisfactory Soundtrack"), (APPID, "Satisfactory"),
                                                   ("3", "Satisfactory Modeler"))
    urls = [f"{site.base}/shots/{i}.jpg" for i in range(shots)]
    site.routes["/api/appdetails"] = details_json(APPID, urls)
    for i in range(shots):
        site.routes[f"/shots/{i}.jpg"] = jpg(600, 338, 0xFF000000 + i)
    site.routes[f"/cdn-a/{APPID}/library_600x900.jpg"] = jpg(600, 900)
    site.routes[f"/cdn-a/{APPID}/library_hero.jpg"] = jpg(1920, 620)
    site.routes[f"/cdn-a/{APPID}/logo.png"] = png(640, 360)


def seeded_catalog(tmp_path, site: SteamSite, pages=(("satisfactory-free-download", "2025-09-10"),)) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc.allowed_hosts = {"127.0.0.1"}  # page fallbacks read the local server, never the real source
    svc.steam = local_steam(site)
    svc._save_batch([(f"{site.base}/{slug}/", lastmod) for slug, lastmod in pages])
    return svc


# ---- matching and pacing ------------------------------------------------------------------------


def items(*names: str) -> list[dict]:
    return [{"id": str(i + 1), "name": name} for i, name in enumerate(names)]


def test_match_prefers_the_exact_game_and_refuses_extras():
    found = steam_store.match(items("Satisfactory Soundtrack", "Satisfactory - Modeler", "Satisfactory"),
                              "Satisfactory")
    assert found["name"] == "Satisfactory"
    assert steam_store.match(items("Satisfactory Soundtrack", "Satisfactory Demo"), "Satisfactory") is None
    assert steam_store.match(items("Hollow Knight Soundtrack"), "Hollow Knight Soundtrack")["id"] == "1"
    assert steam_store.match(items("Senua’s Saga: Hellblade II"), "Senuas Saga Hellblade II")["id"] == "1"
    assert steam_store.match(items("DOOM Eternal Deluxe Edition"), "Doom Eternal")["id"] == "1"
    assert steam_store.match(items("Sonic Colors: Ultimate"), "Sonic Colors", "Ultimate")["id"] == "1"
    assert steam_store.match(items("DOOM Eternal", "DOOM"), "Doom")["name"] == "DOOM"
    assert steam_store.match(items("Doom Eternal"), "Doom") is None  # a longer title is another game
    assert steam_store.match(items("Command & Conquer™ Remastered Collection"),
                             "Command And Conquer Remastered Collection")["id"] == "1"
    assert steam_store.match([], "Anything") is None


def test_token_bucket_allows_a_burst_of_four_then_about_one_per_second():
    clock = [0.0]
    waits: list[float] = []

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    bucket = TokenBucket(1.0, 4, clock=lambda: clock[0], sleep=sleep)
    for _ in range(4):
        bucket.take()
    assert clock[0] == 0.0
    for _ in range(3):
        bucket.take()
    assert 2.9 <= clock[0] <= 3.1
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(steam_store.Cancelled):
        bucket.take(cancel)


def test_the_default_client_only_talks_to_steam_hosts():
    client = SteamStore(bucket=TokenBucket(1000, 1000), cooldown=steam_store._Cooldown())
    with pytest.raises(GameDockError):
        client._get("http://127.0.0.1:1/api/storesearch/", 100)
    assert client.requests == 0
    assert "store.steampowered.com" in client.allowed_hosts and "127.0.0.1" not in client.allowed_hosts


# ---- catalog games ------------------------------------------------------------------------------


def test_game_art_caches_steam_cover_hero_logo_metadata_and_six_screenshots(tmp_path, steam_site):
    full_satisfactory(steam_site)
    svc = seeded_catalog(tmp_path, steam_site)
    card = svc.game_art("satisfactory")
    assert card["art_appid"] == APPID and card["art_state"] == "cached"
    cover = Path(card["cover_path"])
    assert cover.parent == svc.root / "art" / f"steam-{APPID}" and cover.is_file()
    assert QImage(str(cover)).size().height() == 900
    assert card["hero_path"] == "" and card["screenshot_paths"] == []  # only asked for the cover
    assert steam_site.api_hits("appdetails") == 0
    page = svc.game_art("satisfactory", hero=True, screenshots=True)
    assert Path(page["hero_path"]).is_file() and Path(page["logo_path"]).is_file()
    assert len(page["screenshot_paths"]) == 6 and all(Path(p).is_file() for p in page["screenshot_paths"])
    assert page["description"] == ('Satisfactory es un juego de construcción de fábricas en primera persona '
                                   '"con" exploración.')
    assert page["genres"] == ["Estrategia", "Simuladores"] and page["release_date"] == "10 SEP 2024"
    assert svc.search_games("satis")["items"][0]["cover_path"] == card["cover_path"]
    before = list(steam_site.hits)
    again = svc.game_art("satisfactory", hero=True, screenshots=True)
    assert steam_site.hits == before  # everything cached: no request at all
    assert again["screenshot_paths"] == page["screenshot_paths"]
    assert steam_site.api_hits("storesearch") == 1 and steam_site.api_hits("appdetails") == 1
    assert sum(1 for h in steam_site.hits if h.startswith("/shots/")) == 6


def test_cover_falls_back_to_the_header_and_a_better_spelled_steam_name_is_used(tmp_path, steam_site):
    steam_site.routes["/api/storesearch/"] = search_json(("1245620", "Senua’s Saga: Hellblade II"))
    steam_site.routes["/cdn-a/1245620/header.jpg"] = jpg(460, 215)
    svc = seeded_catalog(tmp_path, steam_site, (("senuas-saga-hellblade-ii-v162837-free-download", "2024-12-03"),))
    card = svc.game_art("senuassagahellbladeii")
    assert card["cover_path"].endswith("steam-1245620/header.jpg")
    assert card["title"] == "Senua’s Saga: Hellblade II"
    assert svc.search_games("hellblade")["items"][0]["title"] == "Senua’s Saga: Hellblade II"
    # one mirror per file: its 404 is final; the store's item API (absent here) is asked in between
    assert steam_site.cdn_hits() == ["/cdn-a/1245620/library_600x900.jpg", "/cdn-a/1245620/header.jpg"]
    svc._save_batch([(f"{steam_site.base}/senuas-saga-hellblade-ii-v2-free-download/", "2025-01-01")])
    assert svc.get_game("senuassagahellbladeii")["title"] == "Senua’s Saga: Hellblade II"  # kept on regroup


def test_a_newer_app_without_plain_cdn_files_takes_the_appdetails_header(tmp_path, steam_site):
    steam_site.routes["/api/storesearch/"] = search_json(("3768760", "007 First Light"))
    hashed = f"{steam_site.base}/cdn-a/3768760/0123abcd/header.jpg"
    steam_site.routes["/api/appdetails"] = json.dumps({"3768760": {"success": True, "data": {
        "name": "007 First Light", "header_image": hashed + "?t=1", "short_description": "Bond.",
        "genres": [], "release_date": {"date": "27 MAR 2026"}, "screenshots": []}}}).encode()
    steam_site.routes["/cdn-a/3768760/0123abcd/header.jpg"] = jpg(460, 215)
    svc = seeded_catalog(tmp_path, steam_site, (("007-first-light-free-download", "2026-10-18"),))
    card = svc.game_art("007firstlight")
    assert card["cover_path"].endswith("steam-3768760/header.jpg") and card["art_state"] == "cached"
    plain = [h for h in steam_site.cdn_hits() if "0123abcd" not in h]
    assert len(plain) == 2  # library_600x900 and header on the first CDN, once (a 404 there is final)
    before = len(steam_site.hits)
    svc.game_art("007firstlight")
    assert len(steam_site.hits) == before
    lib = CatalogService(tmp_path / "data")
    lib.steam = svc.steam
    assert lib.steam_art("3768760")["cover_path"] == card["cover_path"]  # shared cache, no request
    assert len(steam_site.hits) == before


def test_no_match_is_cached_for_a_week_and_the_page_image_is_used(tmp_path, steam_site, monkeypatch):
    steam_site.routes["/api/storesearch/"] = search_json(("9", "Obscure Thing Soundtrack"))
    svc = seeded_catalog(tmp_path, steam_site, (("obscure-thing-tenoke-free-download", "2026-01-01"),))
    base = steam_site.base
    steam_site.routes["/obscure-thing-tenoke-free-download/"] = (
        200, {"Content-Type": "text/html"},
        f'<html><head><meta property="og:image" content="{base}/wp-content/uploads/obscure.jpg"></head>'
        "<body><h1>Obscure Thing Free Download</h1><article><p>x</p></article></body></html>")
    steam_site.routes["/wp-content/uploads/obscure.jpg"] = jpg(500, 300)
    card = svc.game_art("obscurething")
    assert card["art_appid"] == "" and card["art_state"] == "cached"
    assert "/art/" in card["cover_path"] and "steam-" not in card["cover_path"]
    svc.game_art("obscurething")
    assert steam_site.api_hits("storesearch") == 1  # negative cache
    real = time.time
    monkeypatch.setattr(catalog.time, "time", lambda: real() + 8 * 24 * 3600)
    svc.game_art("obscurething")
    assert steam_site.api_hits("storesearch") == 2  # a week later Steam is asked again


def test_missing_everywhere_reads_missing_with_empty_paths(tmp_path, steam_site):
    steam_site.routes["/api/storesearch/"] = search_json()
    svc = seeded_catalog(tmp_path, steam_site, (("nothing-here-free-download", "2026-01-01"),))
    page = svc.game_art("nothinghere", hero=True, screenshots=True)
    assert page["art_state"] == "missing"
    assert page["cover_path"] == page["hero_path"] == page["logo_path"] == "" and page["screenshot_paths"] == []
    assert svc.search_games("nothing")["items"][0]["art_state"] == "missing"


@pytest.mark.parametrize("status", [429, 503])
def test_a_429_or_5xx_starts_a_cooldown_with_no_further_request(tmp_path, steam_site, monkeypatch, status):
    steam_site.routes["/api/storesearch/"] = (status, {}, b"slow down")
    svc = seeded_catalog(tmp_path, steam_site, (("cool-game-free-download", "2026-01-01"),
                                                ("other-game-free-download", "2026-01-02")))
    card = svc.game_art("coolgame")
    assert card["art_state"] == "unknown" and card["cover_path"] == ""
    assert steam_site.api_hits("storesearch") == 1
    steam_site.routes["/api/storesearch/"] = search_json(("5", "Other Game"))
    svc.game_art("othergame")  # another game, same process: still cooling down
    assert steam_site.api_hits("storesearch") == 1
    svc.steam.cooldown.clear()
    monkeypatch.setattr(catalog.catalog_media, "RETRY_SECONDS", 0.0)
    svc.game_art("othergame")
    assert steam_site.api_hits("storesearch") == 2


def test_hostile_images_and_redirects_off_steam_store_nothing(tmp_path, steam_site):
    port = steam_site.server.server_address[1]
    steam_site.routes["/api/storesearch/"] = search_json((APPID, "Satisfactory"))
    steam_site.routes[f"/cdn-a/{APPID}/library_600x900.jpg"] = (200, {}, b"<html>not an image</html>")
    steam_site.routes[f"/cdn-a/{APPID}/library_hero.jpg"] = (
        302, {"Location": f"http://localhost:{port}/elsewhere.jpg"}, b"")
    steam_site.routes["/elsewhere.jpg"] = jpg(100, 100)
    steam_site.routes[f"/cdn-a/{APPID}/logo.png"] = (200, {}, b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    svc = seeded_catalog(tmp_path, steam_site)
    page = svc.game_art("satisfactory", hero=True)
    assert page["cover_path"] == page["hero_path"] == page["logo_path"] == ""
    art = svc.root / "art" / f"steam-{APPID}"
    assert not art.exists() or not any(art.iterdir())


def test_cancel_before_start_raises_and_sends_nothing(tmp_path, steam_site):
    full_satisfactory(steam_site)
    svc = seeded_catalog(tmp_path, steam_site)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GameDockError):
        svc.game_art("satisfactory", cancel=cancel)
    assert steam_site.hits == []


# ---- library records ----------------------------------------------------------------------------


@pytest.fixture
def library(tmp_path, steam_site, monkeypatch):
    client = local_steam(steam_site)
    monkeypatch.setattr(steam_store, "SteamStore", lambda **_kw: client)
    service = GameService(tmp_path / "data")
    exe = tmp_path / "game" / "Game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    return service, exe


def test_library_art_by_app_id_fills_only_empty_art_fields(library, steam_site, tmp_path):
    service, exe = library
    full_satisfactory(steam_site)
    splash = tmp_path / "splash.png"
    splash.write_bytes(raster(64, 64))
    game = service.add_game({"name": "Satisfactory (local)", "exe": str(exe), "app_id": APPID,
                             "cover_path": str(splash)})
    updated = service.game_art(game["id"])
    assert updated["cover_path"] == str(splash)  # the owner's cover is kept
    assert updated["hero_path"].endswith(f"steam-{APPID}/hero.jpg") and Path(updated["logo_path"]).is_file()
    assert updated["art_appid"] == "" and updated["app_id"] == APPID
    assert service.get_game(game["id"])["hero_path"] == updated["hero_path"]
    assert steam_site.api_hits("storesearch") == 0  # the id was known: no title search
    keys = set(updated) - {"hero_path", "logo_path"}
    assert {k: updated[k] for k in keys} == {k: game[k] for k in keys}  # nothing else changed


def test_library_art_by_source_key_then_by_name(library, steam_site):
    service, exe = library
    full_satisfactory(steam_site)
    CatalogService(service.data_dir)._save_batch([(f"{steam_site.base}/satisfactory-free-download/", "2025-09-10")])
    from_catalog = service.add_game({"name": "Whatever", "exe": str(exe), "source_key": "satisfactory"})
    first = library_art(service, from_catalog["id"])
    assert first["cover_path"].endswith(f"steam-{APPID}/cover.jpg") and first["hero_path"]
    assert first["art_appid"] == APPID
    by_name = service.add_game({"name": "Satisfactory (instalador)", "exe": str(exe)})
    second = library_art(service, by_name["id"])
    assert second["art_appid"] == APPID and second["cover_path"] == first["cover_path"]
    assert steam_site.api_hits("storesearch") == 1  # the title match is cached for both


def test_library_art_without_a_match_returns_the_record_unchanged(library, steam_site):
    service, exe = library
    steam_site.routes["/api/storesearch/"] = search_json(("7", "Something Else"))
    game = service.add_game({"name": "My Homebrew", "exe": str(exe)})
    assert library_art(service, game["id"]) == service.get_game(game["id"])
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GameDockError, match="Cancelado"):
        library_art(service, game["id"], cancel=cancel)


def test_library_art_replaces_a_landscape_cover_with_the_portrait_one(library, steam_site, tmp_path):
    service, exe = library
    full_satisfactory(steam_site)
    splash = tmp_path / "Splash.png"
    splash.write_bytes(raster(640, 360))  # the imported Satisfactory splash is landscape
    game = service.add_game({"name": "Satisfactory (local)", "exe": str(exe), "app_id": APPID,
                             "cover_path": str(splash)})
    updated = service.game_art(game["id"])
    assert updated["cover_path"].endswith(f"steam-{APPID}/cover.jpg")  # a 2:3 card can use it
    assert updated["hero_path"] and updated["logo_path"]
    assert splash.is_file()  # the old file is never deleted


def test_library_art_keeps_a_landscape_cover_when_steam_has_only_a_landscape_header(library, steam_site,
                                                                                    tmp_path):
    service, exe = library
    steam_site.routes["/cdn-a/1245620/header.jpg"] = jpg(460, 215)  # no library_600x900.jpg anywhere
    splash = tmp_path / "Splash.png"
    splash.write_bytes(raster(640, 360))
    game = service.add_game({"name": "Hellblade", "exe": str(exe), "app_id": "1245620",
                             "cover_path": str(splash)})
    assert service.game_art(game["id"])["cover_path"] == str(splash)  # no landscape-for-landscape swap
