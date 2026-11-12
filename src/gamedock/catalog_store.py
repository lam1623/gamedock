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
    search TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    image_urls TEXT NOT NULL DEFAULT '[]',
    media_loaded INTEGER NOT NULL DEFAULT 0,
    cover_path TEXT NOT NULL DEFAULT '',
    cover_tried REAL NOT NULL DEFAULT 0,
    screenshot_paths TEXT NOT NULL DEFAULT '[]',
    shots_tried REAL NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS games (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    search TEXT NOT NULL,
    latest_entry TEXT NOT NULL,
    latest_label TEXT NOT NULL DEFAULT '',
    lastmod TEXT NOT NULL DEFAULT '',
    versions INTEGER NOT NULL DEFAULT 0,
    cover_path TEXT NOT NULL DEFAULT '',
    hero_path TEXT NOT NULL DEFAULT '',
    logo_path TEXT NOT NULL DEFAULT '',
    screenshot_paths TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '[]',
    release_date TEXT NOT NULL DEFAULT '',
    art_appid TEXT NOT NULL DEFAULT '',
    art_name TEXT NOT NULL DEFAULT '',
    art_state TEXT NOT NULL DEFAULT 'unknown',
    art_tried REAL NOT NULL DEFAULT 0,
    meta_loaded INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS games_recent ON games (lastmod DESC, key);
CREATE INDEX IF NOT EXISTS games_az ON games (title COLLATE NOCASE, key);
CREATE TABLE IF NOT EXISTS sitemaps (
    url TEXT PRIMARY KEY,
    lastmod TEXT NOT NULL DEFAULT '',
    synced REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS steam_matches (
    key TEXT PRIMARY KEY,
    appid TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    tried REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS steam_images (
    appid TEXT NOT NULL,
    stem TEXT NOT NULL,
    state TEXT NOT NULL,
    tried REAL NOT NULL,
    PRIMARY KEY (appid, stem)
);
CREATE TABLE IF NOT EXISTS steam_assets (
    appid TEXT PRIMARY KEY,
    cover TEXT NOT NULL DEFAULT '',
    hero TEXT NOT NULL DEFAULT '',
    header TEXT NOT NULL DEFAULT '',
    tried REAL NOT NULL DEFAULT 0
);
-- #14: the reader's mark per catalog game ("like" = Me gusta, "love" = Me encanta)
CREATE TABLE IF NOT EXISTS marks (
    key TEXT PRIMARY KEY,
    mark TEXT NOT NULL,
    updated REAL NOT NULL DEFAULT 0
);
-- #14: what Steam's item API says about an app (store tags with their weights, developers, publishers)
CREATE TABLE IF NOT EXISTS steam_items (
    appid TEXT PRIMARY KEY,
    tags TEXT NOT NULL DEFAULT '{}',
    developers TEXT NOT NULL DEFAULT '[]',
    publishers TEXT NOT NULL DEFAULT '[]',
    tried REAL NOT NULL DEFAULT 0
);
-- #14: marked apps whose look-alikes were already asked of the store (one query per app and week)
CREATE TABLE IF NOT EXISTS steam_similar (
    appid TEXT PRIMARY KEY,
    found INTEGER NOT NULL DEFAULT 0,
    tried REAL NOT NULL DEFAULT 0
);
-- #14: a look-alike's best place (0 = first) in the store's best sellers for a marked game's tags
CREATE TABLE IF NOT EXISTS steam_rank (
    appid TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    tried REAL NOT NULL DEFAULT 0
);
-- #19: every released game on Steam from the weekly store pass: the map catalog titles are matched against
-- (key: catalog_titles.game_key of the name; pkey: parse_title's key when it differs; released: first
-- release, unix time, 0 unknown; reviews: the evidence between two apps of one name)
CREATE TABLE IF NOT EXISTS steam_apps (
    appid INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    key TEXT NOT NULL,
    pkey TEXT NOT NULL DEFAULT '',
    released INTEGER NOT NULL DEFAULT 0,
    reviews INTEGER NOT NULL DEFAULT 0,
    seen REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS steam_apps_key ON steam_apps (key);
CREATE INDEX IF NOT EXISTS steam_apps_pkey ON steam_apps (pkey) WHERE pkey != '';
-- #19: the facets of the apps catalog games are matched to (tags: ",19,21,..," in Steam's order)
CREATE TABLE IF NOT EXISTS steam_facets (
    appid INTEGER PRIMARY KEY,
    tags TEXT NOT NULL DEFAULT '',
    developer TEXT NOT NULL DEFAULT '',
    developers TEXT NOT NULL DEFAULT '[]',
    released INTEGER NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0,
    percent INTEGER NOT NULL DEFAULT 0,
    reviews INTEGER NOT NULL DEFAULT 0,
    tried REAL NOT NULL DEFAULT 0
);
"""

# Columns added after the first release. A database created by an older build lacks them; they are
# added in place with defaults, so indexed pages, details and download jobs are never rebuilt.
MEDIA_COLUMNS = {
    "description": "TEXT NOT NULL DEFAULT ''",
    "image_urls": "TEXT NOT NULL DEFAULT '[]'",
    "media_loaded": "INTEGER NOT NULL DEFAULT 0",
    "cover_path": "TEXT NOT NULL DEFAULT ''",
    "cover_tried": "REAL NOT NULL DEFAULT 0",
    "screenshot_paths": "TEXT NOT NULL DEFAULT '[]'",
    "shots_tried": "REAL NOT NULL DEFAULT 0",
}
# Redesign: each page's parsed game (catalog_titles). Filled lazily by CatalogService on the first
# grouped query (never here: the UI may build the service on the GUI thread); `parsed` holds the
# parser version that produced the row, so a parser change re-parses on the next grouped query.
GAME_COLUMNS = {
    "game_key": "TEXT NOT NULL DEFAULT ''",
    "game_title": "TEXT NOT NULL DEFAULT ''",
    "version": "TEXT NOT NULL DEFAULT ''",
    "edition": "TEXT NOT NULL DEFAULT ''",
    "grp": "TEXT NOT NULL DEFAULT ''",
    "build": "TEXT NOT NULL DEFAULT ''",
    "label": "TEXT NOT NULL DEFAULT ''",
    "vsort": "TEXT NOT NULL DEFAULT ''",
    "parsed": "INTEGER NOT NULL DEFAULT 0",
    # newest-first sort text of the page inside its game, set when the game is regrouped
    "rank_key": "TEXT NOT NULL DEFAULT ''",
}
# Columns the games table gained after it was first created.
GAMES_TABLE_COLUMNS = {
    "shot_urls": "TEXT NOT NULL DEFAULT '[]'",
    "header_url": "TEXT NOT NULL DEFAULT ''",
}


class CatalogStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "catalog.sqlite3"
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    @staticmethod
    def _migrate(conn) -> None:
        """Add the columns an older database lacks (metadata only, no row is rewritten).

        Idempotent and safe across processes."""
        for table, columns in (("entries", {**MEDIA_COLUMNS, **GAME_COLUMNS}), ("games", GAMES_TABLE_COLUMNS)):
            have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name in have:
                    continue
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc):  # another process migrated first
                        raise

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


def _json_list(text: str) -> list:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def owned_art(root: Path | None, relative: str) -> str:
    """Absolute path of a cached image, or "" unless it is a real, regular, non-link file under art/.

    The database stores paths relative to the catalog root; a tampered row (absolute path, `..`,
    another folder) or a deleted/replaced file simply reads as "no cached art".
    """
    if root is None or not relative or not isinstance(relative, str):
        return ""
    parts = Path(relative).parts
    if Path(relative).is_absolute() or len(parts) != 3 or parts[0] != "art" or ".." in parts:
        return ""
    path = Path(root) / relative
    try:
        if path.is_symlink() or not path.is_file() or path.parent.is_symlink():
            return ""
    except OSError:
        return ""
    return str(path)


def entry_dict(row: sqlite3.Row, root: Path | None = None) -> dict:
    return {
        "id": row["id"],
        "url": row["url"],
        "title": row["title"],
        "title_verified": bool(row["title_verified"]),
        "lastmod": row["lastmod"],
        "details_loaded": bool(row["details_loaded"]),
        "links": json.loads(row["links"]),
        "description": row["description"],
        "image_urls": [u for u in _json_list(row["image_urls"]) if isinstance(u, str)],
        "cover_path": owned_art(root, row["cover_path"]),
        "screenshot_paths": [
            p for p in (owned_art(root, r) for r in _json_list(row["screenshot_paths"])) if p
        ],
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
