"""Library artwork (owner: meta child; docs/redesign-contract.md, "Artwork").

``library_art`` caches cover, hero and logo for one library record (Steam art by ``art_appid`` or
``app_id``, else the record's catalog ``source_key``, else matched by the record's name) and returns
the updated record. Missing art is not an error: the record comes back unchanged. Only the art
fields are written, through ``GameService.update_game``, and only where the record has none yet, so
a cover the owner chose is never replaced. The one exception is a landscape "cover" (wider than
``LANDSCAPE``, such as the Satisfactory splash a record was imported with): it cannot fill a 2:3 card,
so a portrait Steam cover replaces it when one exists.
"""
from __future__ import annotations

from pathlib import Path

from .catalog_media import ArtworkCancelled
from .errors import GameDockError

ART_FIELDS = ("cover_path", "hero_path", "logo_path")
LANDSCAPE = 1.15  # same threshold as the UI: wider than this is a header or splash, not a 2:3 cover


def _landscape(path: str) -> bool:
    """True when ``path`` is an image clearly wider than tall (read from its header only)."""
    if not path or not Path(path).is_file():
        return False
    from PySide6.QtGui import QImageReader  # header read only; nothing is decoded

    size = QImageReader(path).size()
    return size.isValid() and size.height() > 0 and size.width() / size.height() > LANDSCAPE


def library_art(service, game_id: str, *, cancel=None) -> dict:
    from .catalog import CatalogService  # lazy: the library starts without the catalog machinery

    game = service.get_game(game_id)
    catalog = CatalogService(service.data_dir)
    appid = str(game.get("art_appid") or game.get("app_id") or "")
    # a landscape cover counts as no cover: it is replaced by a portrait one when Steam has it
    own_cover = "" if _landscape(game.get("cover_path", "")) else game.get("cover_path", "")
    paths: dict[str, str] = {}
    matched = ""
    try:
        if not appid and game.get("source_key"):
            try:
                page = catalog.game_art(game["source_key"], hero=True, cancel=cancel)
            except ArtworkCancelled:
                raise
            except GameDockError:  # the catalog no longer has that game: fall back to the name
                page = {}
            paths = {field: page.get(field, "") for field in ART_FIELDS}
            matched = page.get("art_appid", "")
        if not appid and not any(paths.values()) and not matched:
            matched = catalog.steam_appid_for(game.get("name", ""), cancel=cancel)
        if appid or matched:
            steam = catalog.steam_art(appid or matched, cover=not (own_cover or paths.get("cover_path")),
                                      hero=True, cancel=cancel)
            paths = {field: paths.get(field) or steam.get(field, "") for field in ART_FIELDS}
    except ArtworkCancelled as exc:
        raise GameDockError("Cancelado") from exc
    current = {**game, "cover_path": own_cover}
    update = {field: path for field, path in paths.items() if path and not current.get(field)}
    if update.get("cover_path") and game.get("cover_path") and _landscape(update["cover_path"]):
        update.pop("cover_path")  # a landscape cover is only replaced by a portrait one
    if matched and not game.get("art_appid") and not game.get("app_id"):
        update["art_appid"] = matched
    if not update:
        return game
    return service.update_game(game_id, update)


# ---- the library game page (#12): what the catalog knows about a record's game ---------------

PAGE_FIELDS = ("description", "screenshot_paths", "genres", "release_date")


def _record_appid(game: dict) -> str:
    return str(game.get("art_appid") or game.get("app_id") or "").strip()


def catalog_key_for(catalog, game: dict) -> str:
    """The catalog game a library record is, or "" (local reads only: ``get_game`` never fetches).

    The record's own ``source_key`` wins; else the key of its name ("Satisfactory (local)" is
    ``satisfactory``), refused when the record and the catalog game name different Steam apps.
    """
    from . import catalog_titles

    source = str(game.get("source_key") or "").strip()
    if source:
        try:
            catalog.get_game(source)
        except GameDockError:
            pass
        else:
            return source
    name = str(game.get("name") or "").strip()
    key = catalog_titles.parse_title(name)["key"] if name else ""
    if not key or key == source:
        return ""
    try:
        page = catalog.get_game(key)
    except GameDockError:
        return ""
    appid, page_appid = _record_appid(game), str(page.get("art_appid") or "")
    if appid and page_appid and appid != page_appid:
        return ""  # same words, another game
    return key


def _page_info(key: str, page: dict) -> dict:
    shots = [p for p in page.get("screenshot_paths") or [] if isinstance(p, str) and p
             and Path(p).is_file()]
    genres = [g for g in page.get("genres") or [] if isinstance(g, str) and g.strip()]
    return {"key": key, "title": str(page.get("title") or ""),
            "description": str(page.get("description") or "").strip(), "screenshot_paths": shots[:6],
            "genres": genres, "release_date": str(page.get("release_date") or "").strip()}


def page_complete(info: dict) -> bool:
    """True when nothing more can come from Steam for this page (description and screenshots)."""
    return bool(info.get("description")) and bool(info.get("screenshot_paths"))


def library_details(catalog, game: dict, *, fetch: bool = False, cancel=None) -> dict:
    """Description, screenshots, genres and release date of a record's matched catalog game.

    Returns ``{"key", "title", "description", "screenshot_paths", "genres", "release_date"}``, or
    ``{}`` when the record matches no catalog game (the page then shows none of it). ``fetch=False``
    reads the catalog's cache only; ``fetch=True`` lets the catalog cache Steam's description and
    screenshots once (``CatalogService.game_art``: bounded, rate limited, remembered in its
    database), so a second call costs no request. Runs in a worker; only cancellation raises.
    """
    key = catalog_key_for(catalog, game)
    if not key:
        return {}
    info = _page_info(key, catalog.get_game(key))
    if fetch and not page_complete(info):
        try:
            info = _page_info(key, catalog.game_art(key, hero=True, screenshots=True, cancel=cancel))
        except ArtworkCancelled as exc:
            raise GameDockError("Cancelado") from exc
        except GameDockError:
            if cancel is not None and cancel.is_set():
                raise
    return info
