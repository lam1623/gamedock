"""SQLite persistence for the catalog and the download jobs. Fresh connection per call."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    title_verified INTEGER NOT NULL DEFAULT 0,
    lastmod TEXT NOT NULL DEFAULT '',
    details_loaded INTEGER NOT NULL DEFAULT 0,
    links TEXT NOT NULL DEFAULT '[]',
    search TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_order ON entries (title COLLATE NOCASE, id);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    mirror_url TEXT NOT NULL,
    status TEXT NOT NULL,
    bytes_done INTEGER NOT NULL DEFAULT 0,
    bytes_total INTEGER,
    archive_path TEXT NOT NULL DEFAULT '',
    extracted_dir TEXT NOT NULL DEFAULT '',
    executables TEXT NOT NULL DEFAULT '[]',
    game_id TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    owner_pid INTEGER NOT NULL DEFAULT 0,
    owner_start TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS registrations (
    job_id TEXT NOT NULL,
    exe TEXT NOT NULL,
    game_id TEXT NOT NULL,
    PRIMARY KEY (job_id, exe)
);
"""


class CatalogStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "catalog.sqlite3"
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self):
        """One explicit write transaction; rolls back on any error."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def meta(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, conn, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def entry_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "url": row["url"],
        "title": row["title"],
        "title_verified": bool(row["title_verified"]),
        "lastmod": row["lastmod"],
        "details_loaded": bool(row["details_loaded"]),
        "links": json.loads(row["links"]),
    }


def redact(url: str) -> str:
    """URL without query or fragment: those may carry tokens and must never reach the UI or logs."""
    from urllib.parse import urlsplit

    return urlsplit(url)._replace(query="", fragment="").geturl()


def job_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "entry_id": row["entry_id"],
        "title": row["title"],
        "source_url": row["source_url"],
        "mirror_url": row["mirror_url"],
        "status": row["status"],
        "bytes_done": row["bytes_done"],
        "bytes_total": row["bytes_total"],
        "archive_path": row["archive_path"],
        "extracted_dir": row["extracted_dir"],
        "executables": json.loads(row["executables"]),
        "game_id": row["game_id"],
        "sha256": row["sha256"],
        "error": row["error"],
    }
