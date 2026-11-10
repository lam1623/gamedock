"""Update coordination (owner: updates child; docs/redesign-contract.md, ``UpdateReport``).

``check_all`` refreshes the catalog index when it is older than the configured age, checks for a
newer GameDock and lists installed catalog games with a newer release, honouring the settings.
Each part runs on its own: a failure becomes one line in ``errors`` and never hides the others.
Cancellation is the exception: it stops everything and raises ``GameDockError("Cancelado")``.
"""
from __future__ import annotations

import time
from typing import Any

from . import __version__, selfupdate
from .errors import GameDockError

GAME_KEYS = ("game_id", "name", "key", "entry_id", "current_label", "new_label")


def _reason(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return text or type(exc).__name__


def check_all(service, *, progress=None, cancel=None, catalog=None) -> dict:
    """The contract's ``UpdateReport`` for ``service`` (a ``GameService``).

    ``catalog=None`` builds ``CatalogService(service.data_dir)``, only when a catalog part is on.
    """
    def emit(phase: str, message: str, **extra: Any) -> None:
        if progress:
            progress({**extra, "phase": phase, "message": message})

    def forward(payload: dict) -> None:  # the catalog's own sync progress, renamed to our phase
        if progress:
            progress({**payload, "phase": "catalog", "message": str(payload.get("message", ""))})

    def check_cancel() -> None:
        if cancel is not None and cancel.is_set():
            raise GameDockError("Cancelado")

    def failed(part: str, exc: BaseException) -> str:
        check_cancel()  # a part that stopped because of the cancel is not a failure to report
        line = f"{part}: {_reason(exc)}"
        report["errors"].append(line)
        return _reason(exc)

    check_cancel()
    settings = service.settings()
    report: dict[str, Any] = {
        "checked_at": time.time(),
        "app": {"current": __version__, "latest": "", "available": False, "can_apply": False,
                "reason": "", "commits": []},
        "catalog": {"refreshed": False, "age_seconds": None, "error": ""},
        "games": [],
        "errors": [],
    }

    # ---- catalog: refresh the index when it is missing or too old -------------------------
    refresh = settings["auto_refresh_catalog"]
    if catalog is None and (refresh or settings["check_game_updates"]):
        try:
            from .catalog import CatalogService

            catalog = CatalogService(service.data_dir)
        except Exception as exc:  # noqa: BLE001 - one part never hides the others
            report["catalog"]["error"] = failed("Catálogo", exc)
    if catalog is not None:
        emit("catalog", "Comprobando el catálogo")
        try:
            age = catalog.index_age()
            report["catalog"]["age_seconds"] = None if age is None else int(age)
            max_age = settings["catalog_max_age_hours"] * 3600
            if refresh and (age is None or age > max_age):
                emit("catalog", "Actualizando el catálogo")
                result = catalog.sync_index(
                    progress=forward if progress else None, cancel=cancel, incremental=True,
                )
                check_cancel()
                problems = [str(e) for e in (result or {}).get("errors") or []]
                if problems or (result or {}).get("complete") is False:
                    raise GameDockError("; ".join(problems[:3]) or "Sincronización incompleta")
                report["catalog"]["refreshed"] = True
                after = catalog.index_age()
                report["catalog"]["age_seconds"] = None if after is None else int(after)
        except Exception as exc:  # noqa: BLE001
            if refresh:
                report["catalog"]["error"] = failed("Catálogo", exc)
            else:
                check_cancel()  # only the age was asked for; a stale age is not an error

    # ---- GameDock itself ------------------------------------------------------------------
    check_cancel()
    if settings["check_app_updates"]:
        emit("app", "Buscando actualizaciones de GameDock")
        try:
            report["app"] = selfupdate.check_app_update(cancel=cancel)
        except Exception as exc:  # noqa: BLE001
            report["app"]["reason"] = failed("GameDock", exc)
    else:
        report["app"]["reason"] = "La búsqueda de actualizaciones de GameDock está desactivada"

    # ---- installed catalog games ----------------------------------------------------------
    check_cancel()
    if settings["check_game_updates"] and catalog is not None:
        emit("games", "Buscando actualizaciones de juegos")
        try:
            items = catalog.check_game_updates(service.list_games())
            report["games"] = [
                {key: str(item.get(key, "") or "") for key in GAME_KEYS}
                for item in items or [] if isinstance(item, dict) and item.get("game_id")
            ]
        except Exception as exc:  # noqa: BLE001
            failed("Juegos", exc)

    check_cancel()
    emit("done", "Comprobación terminada")
    return report
