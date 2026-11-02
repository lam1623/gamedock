"""SQLite persistence. Every operation opens and closes its own connection."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import GameDockError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    game_id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
"""


class Storage:
    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "gamedock.db"
        with self._connect():
            pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        try:
            with closing(sqlite3.connect(self.db_path, timeout=30)) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(_SCHEMA)
                with conn:
                    yield conn
        except sqlite3.Error as exc:
            raise GameDockError(f"Error de base de datos: {exc}") from exc

    def insert_game(self, game_id: str, data: dict[str, Any]) -> None:
        with self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO games (id, data) VALUES (?, ?)", (game_id, json.dumps(data))
                )
            except sqlite3.IntegrityError as exc:
                raise GameDockError(f"El juego {game_id} ya existe") from exc

    def get_game(self, game_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT data FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            raise GameDockError(f"El juego {game_id} no existe")
        return json.loads(row[0])

    def list_games(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT data FROM games ORDER BY seq").fetchall()
        return [json.loads(r[0]) for r in rows]

    def update_game(self, game_id: str, values: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT data FROM games WHERE id = ?", (game_id,)).fetchone()
            if row is None:
                raise GameDockError(f"El juego {game_id} no existe")
            data = {**json.loads(row[0]), **values}
            conn.execute("UPDATE games SET data = ? WHERE id = ?", (json.dumps(data), game_id))
        return data

    def delete_game(self, game_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
            conn.execute("DELETE FROM runs WHERE game_id = ?", (game_id,))

    def get_run(self, game_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT data FROM runs WHERE game_id = ?", (game_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_run(self, game_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """Merge ``values`` into the run record, creating it when absent."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT data FROM runs WHERE game_id = ?", (game_id,)).fetchone()
            data = {**(json.loads(row[0]) if row else {}), **values}
            conn.execute(
                "INSERT INTO runs (game_id, data) VALUES (?, ?) "
                "ON CONFLICT(game_id) DO UPDATE SET data = excluded.data",
                (game_id, json.dumps(data)),
            )
        return data

    def replace_run(
        self, game_id: str, run: dict[str, Any], game_values: dict[str, Any]
    ) -> None:
        """Atomically install a new run record and merge ``game_values`` into the game."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT data FROM games WHERE id = ?", (game_id,)).fetchone()
            if row is None:
                raise GameDockError(f"El juego {game_id} no existe")
            conn.execute(
                "INSERT INTO runs (game_id, data) VALUES (?, ?) "
                "ON CONFLICT(game_id) DO UPDATE SET data = excluded.data",
                (game_id, json.dumps(run)),
            )
            game = {**json.loads(row[0]), **game_values}
            conn.execute("UPDATE games SET data = ? WHERE id = ?", (json.dumps(game), game_id))

    def update_owned(
        self, game_id: str, generation: str | None, run_values: dict[str, Any],
        game_values: dict[str, Any] | None = None, states: tuple[str, ...] | None = None,
    ) -> bool:
        """Compare-and-set: merge only while the run still belongs to ``generation``.

        Returns False (and writes nothing) when another launch generation owns the record
        or its state is not one of ``states``.
        """
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT data FROM runs WHERE game_id = ?", (game_id,)).fetchone()
            if row is None:
                return False
            run = json.loads(row[0])
            if run.get("generation") != generation:
                return False
            if states is not None and run.get("state") not in states:
                return False
            conn.execute(
                "UPDATE runs SET data = ? WHERE game_id = ?",
                (json.dumps({**run, **run_values}), game_id),
            )
            if game_values:
                grow = conn.execute("SELECT data FROM games WHERE id = ?", (game_id,)).fetchone()
                if grow is not None:
                    game = {**json.loads(grow[0]), **game_values}
                    conn.execute(
                        "UPDATE games SET data = ? WHERE id = ?", (json.dumps(game), game_id)
                    )
        return True
