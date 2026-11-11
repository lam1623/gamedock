"""Persistent user settings (docs/redesign-contract.md, "Settings keys and defaults").

One JSON file under the data directory, written atomically. Unknown keys and wrong types are
refused, so a typo in the UI or the CLI can never store a setting nothing reads.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .errors import GameDockError

DEFAULTS: dict[str, Any] = {
    "language": "es",
    "auto_install": True,
    "create_shortcut": True,
    "check_app_updates": True,
    "auto_apply_app_updates": False,
    "check_game_updates": True,
    "auto_refresh_catalog": True,
    "catalog_max_age_hours": 12,
    # #13: the runner every game on "auto" runs with ("<backend>:<folder>", as records store it);
    # "" keeps the first usable runner discovery finds
    "default_runtime_id": "",
}
_LANGUAGES = ("es", "en")
_MAX_AGE_HOURS = (1, 24 * 30)
_RUNTIME_ID = re.compile(r"^(flatpak|native):(?!\.\.?$)[^/\x00-\x1f]+$")


def default_data_dir(home: Path | str | None = None) -> Path:
    """The data directory GameService uses: XDG_DATA_HOME (else ~/.local/share) / gamedock.

    With an explicit ``home`` (a seam for tests and probes) it is ``home/.local/share/gamedock``.
    """
    if home is not None:
        return Path(home) / ".local/share" / "gamedock"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(base).expanduser().absolute() / "gamedock"


def _check(key: str, value: Any) -> Any:
    if key not in DEFAULTS:
        raise GameDockError(f"Ajuste desconocido: {key}")
    if key == "default_runtime_id":
        if not isinstance(value, str) or (value and not _RUNTIME_ID.match(value)):
            raise GameDockError(f"Runner por defecto no válido: {value!r}")
        return value
    if key == "language":
        if value not in _LANGUAGES:
            raise GameDockError(f"Idioma no válido: {value}")
        return value
    if key == "catalog_max_age_hours":
        low, high = _MAX_AGE_HOURS
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise GameDockError(f"catalog_max_age_hours debe ser un entero entre {low} y {high}")
        return value
    if not isinstance(value, bool):
        raise GameDockError(f"{key} debe ser verdadero o falso")
    return value


class Settings:
    def __init__(self, data_dir: Path | str) -> None:
        self.path = Path(data_dir) / "settings.json"

    def get(self) -> dict[str, Any]:
        """Defaults overlaid with every stored value that is still valid."""
        values = dict(DEFAULTS)
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return values
        if isinstance(stored, dict):
            for key, value in stored.items():
                try:
                    values[key] = _check(key, value)
                except GameDockError:
                    continue  # a value from another version: keep the default
        return values

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(changes, dict):
            raise GameDockError("Ajustes no válidos")
        values = self.get()
        for key, value in changes.items():
            values[key] = _check(key, value)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(values, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return values
