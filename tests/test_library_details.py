"""artwork.library_details / catalog_key_for (#12): which catalog game a library record is, and
what the game page shows of it. A small in-memory catalog with the real method shapes; no network."""

from __future__ import annotations

import threading

import pytest

from gamedock import artwork
from gamedock.catalog_media import ArtworkCancelled
from gamedock.errors import GameDockError


class Catalog:
    def __init__(self, pages: dict[str, dict], art: dict[str, dict] | None = None) -> None:
        self.pages = pages
        self.art = art or {}
        self.calls: list[tuple] = []

    def get_game(self, key: str) -> dict:
        self.calls.append(("get", key))
        if key not in self.pages:
            raise GameDockError("Juego no encontrado en el catálogo")
        return dict(self.pages[key])

    def game_art(self, key: str, *, hero: bool = False, screenshots: bool = False, cancel=None) -> dict:
        self.calls.append(("art", key, hero, screenshots))
        if cancel is not None and cancel.is_set():
            raise ArtworkCancelled("Cancelado")
        self.pages[key] = {**self.pages[key], **self.art.get(key, {})}
        return dict(self.pages[key])


def page(title: str, appid: str = "", **extra) -> dict:
    return {"key": "", "title": title, "art_appid": appid, "description": "", "screenshot_paths": [],
            "genres": [], "release_date": "", **extra}


@pytest.fixture
def shots(tmp_path):
    paths = []
    for index in range(7):
        path = tmp_path / f"shot{index}.jpg"
        path.write_bytes(b"x")
        paths.append(str(path))
    return paths


def test_the_records_source_key_wins():
    catalog = Catalog({"pentacore": page("Pentacore"), "satisfactory": page("Satisfactory")})
    record = {"name": "Satisfactory (local)", "source_key": "pentacore"}
    assert artwork.catalog_key_for(catalog, record) == "pentacore"


def test_a_local_record_matches_by_its_name_without_the_suffix():
    catalog = Catalog({"satisfactory": page("Satisfactory", "526870")})
    assert artwork.catalog_key_for(catalog, {"name": "Satisfactory (local)", "app_id": "526870"}) == "satisfactory"
    assert artwork.catalog_key_for(catalog, {"name": "Satisfactory (local)"}) == "satisfactory"


def test_the_same_name_for_another_steam_app_is_not_a_match():
    catalog = Catalog({"satisfactory": page("Satisfactory", "526870")})
    assert artwork.catalog_key_for(catalog, {"name": "Satisfactory", "art_appid": "111"}) == ""


def test_a_stale_source_key_falls_back_to_the_name_and_unknown_is_empty():
    catalog = Catalog({"satisfactory": page("Satisfactory")})
    assert artwork.catalog_key_for(catalog, {"name": "Satisfactory", "source_key": "gone"}) == "satisfactory"
    assert artwork.catalog_key_for(catalog, {"name": "Nothing Like It"}) == ""
    assert artwork.catalog_key_for(catalog, {"name": ""}) == ""
    assert artwork.library_details(catalog, {"name": "Nothing Like It"}, fetch=True) == {}
    assert not any(call[0] == "art" for call in catalog.calls)


def test_details_come_from_the_cache_and_keep_existing_files_only(shots):
    catalog = Catalog({"satisfactory": page(
        "Satisfactory", description=" Fábricas. ", genres=["Aventura", " ", "Indie"],
        release_date="10 SEP 2024", screenshot_paths=[*shots, "/nonexistent/shot.jpg"])})
    info = artwork.library_details(catalog, {"name": "Satisfactory (local)"})
    assert info == {"key": "satisfactory", "title": "Satisfactory", "description": "Fábricas.",
                    "screenshot_paths": shots[:6], "genres": ["Aventura", "Indie"],
                    "release_date": "10 SEP 2024"}
    assert artwork.page_complete(info)


def test_fetch_asks_the_catalog_for_steam_data_only_when_something_is_missing(shots):
    catalog = Catalog({"satisfactory": page("Satisfactory")},
                      art={"satisfactory": {"description": "Fábricas.", "screenshot_paths": shots[:2]}})
    local = artwork.library_details(catalog, {"name": "Satisfactory"})
    assert local["description"] == "" and not artwork.page_complete(local)
    assert not any(call[0] == "art" for call in catalog.calls)  # fetch=False never asks Steam
    info = artwork.library_details(catalog, {"name": "Satisfactory"}, fetch=True)
    assert info["description"] == "Fábricas." and info["screenshot_paths"] == shots[:2]
    assert ("art", "satisfactory", True, True) in catalog.calls
    catalog.calls.clear()
    artwork.library_details(catalog, {"name": "Satisfactory"}, fetch=True)
    assert not any(call[0] == "art" for call in catalog.calls)  # complete now: no second request


def test_cancellation_raises_cancelado():
    catalog = Catalog({"satisfactory": page("Satisfactory")})
    stop = threading.Event()
    stop.set()
    with pytest.raises(GameDockError, match="Cancelado"):
        artwork.library_details(catalog, {"name": "Satisfactory"}, fetch=True, cancel=stop)


def test_a_failed_fetch_keeps_what_the_cache_had(shots):
    class Failing(Catalog):
        def game_art(self, key, **_kw):
            raise GameDockError("Steam no responde")

    catalog = Failing({"satisfactory": page("Satisfactory", genres=["Indie"])})
    info = artwork.library_details(catalog, {"name": "Satisfactory"}, fetch=True)
    assert info["genres"] == ["Indie"] and info["description"] == ""
