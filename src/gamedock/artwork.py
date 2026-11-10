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
