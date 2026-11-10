"""Library artwork (owner: meta child; docs/redesign-contract.md, "Artwork").

``library_art`` caches cover, hero and logo for one library record (Steam art by ``art_appid`` or
``app_id``, else matched by title or by the record's catalog ``source_key``) and returns the
updated record. Missing art is not an error: the record comes back with empty paths.
"""
from __future__ import annotations


def library_art(service, game_id: str, *, cancel=None) -> dict:
    raise NotImplementedError("artwork.library_art: owned by the meta child")
