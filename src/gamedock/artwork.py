"""Library artwork (owner: meta child; docs/redesign-contract.md, "Artwork").

``library_art`` caches cover, hero and logo for one library record (Steam art by ``art_appid`` or
``app_id``, else the record's catalog ``source_key``, else matched by the record's name) and returns
the updated record. Missing art is not an error: the record comes back unchanged. Only the art
fields are written, through ``GameService.update_game``, and only where the record has none yet, so
a cover the owner chose (or the Satisfactory splash) is never replaced.
"""
from __future__ import annotations

from .catalog_media import ArtworkCancelled
from .errors import GameDockError

ART_FIELDS = ("cover_path", "hero_path", "logo_path")


def library_art(service, game_id: str, *, cancel=None) -> dict:
    from .catalog import CatalogService  # lazy: the library starts without the catalog machinery

    game = service.get_game(game_id)
    catalog = CatalogService(service.data_dir)
    appid = str(game.get("art_appid") or game.get("app_id") or "")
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
            steam = catalog.steam_art(appid or matched, cover=not (game.get("cover_path") or paths.get("cover_path")),
                                      hero=True, cancel=cancel)
            paths = {field: paths.get(field) or steam.get(field, "") for field in ART_FIELDS}
    except ArtworkCancelled as exc:
        raise GameDockError("Cancelado") from exc
    update = {field: path for field, path in paths.items() if path and not game.get(field)}
    if matched and not game.get("art_appid") and not game.get("app_id"):
        update["art_appid"] = matched
    if not update:
        return game
    return service.update_game(game_id, update)
