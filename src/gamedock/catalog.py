"""CatalogService: public sitemap index, search, on-demand details, downloads, extraction."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import defusedxml.ElementTree as SafeET
from bs4 import BeautifulSoup
from defusedxml import DefusedXmlException

from . import archives, catalog_http, catalog_media, downloads
from .catalog_http import Cancelled
from .catalog_store import CatalogStore, entry_dict, job_dict, redact
from .downloads import classify
from .errors import GameDockError

__all__ = ["CatalogService", "GameDockError"]

SOURCE_URL = "https://repack-games.com/"
INDEX_URL = SOURCE_URL + "sitemap_index.xml"
SOURCE_HOSTS = frozenset({"repack-games.com", "www.repack-games.com"})
MAX_INDEX_BYTES = 2 * 1024 * 1024
MAX_SITEMAP_BYTES = 12 * 1024 * 1024
MAX_ARTICLE_BYTES = 3 * 1024 * 1024
MAX_URL_CHARS = 500
SITEMAP_BUDGET = 120.0  # seconds for one sitemap of up to MAX_SITEMAP_BYTES
MAX_LINKS = 40
MAX_LIMIT = 200
ROBOTS_TTL = 3600.0

_POST_SITEMAP = re.compile(r"^post-sitemap\d*\.xml$")


def title_from_slug(slug: str) -> str:
    """Readable label from a URL slug. It is a guess, so entries stay title_verified=False."""
    text = re.sub(r"-(?:free-)?download.*$", "", slug)
    text = re.sub(r"-vi\d+$", "", text)
    words = [w[:1].upper() + w[1:] for w in text.split("-") if w]
    return " ".join(words) or slug


def _slug(url: str) -> str:
    return urlsplit(url).path.strip("/").rsplit("/", 1)[-1]


def _entry_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:20]


def _search_key(*texts: str) -> str:
    return " ".join(t.casefold() for t in texts if t)


def _like(word: str) -> str:
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def _parse_xml(data: bytes, root_tag: str) -> list:
    """Parse bounded sitemap XML. The parser itself refuses any DTD, entity or external reference,
    whatever byte encoding the document declares (UTF-16 included)."""
    try:
        root = SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise GameDockError("XML con DTD o entidades rechazado") from exc
    except SafeET.ParseError as exc:
        raise GameDockError(f"XML no válido: {exc}") from exc
    if root.tag.rsplit("}", 1)[-1] != root_tag:
        raise GameDockError(f"Se esperaba <{root_tag}>")
    return list(root)


def _child_text(node, name: str) -> str:
    for child in node:
        if child.tag.rsplit("}", 1)[-1] == name:
            return (child.text or "").strip()
    return ""


class CatalogService:
    def __init__(self, data_dir: Path | str):
        self.data_dir = Path(data_dir).expanduser().absolute()
        self.root = self.data_dir / "catalog"
        self.store = CatalogStore(self.root)
        self.index_url = INDEX_URL
        self.allowed_hosts = set(SOURCE_HOSTS)
        self._robots: dict[str, tuple[float, RobotFileParser | None]] = {}
        self._robots_lock = threading.Lock()
        self._art_locks: dict[str, threading.Lock] = {}
        self._art_guard = threading.Lock()

    # ---- robots -------------------------------------------------------------------------

    def _check_robots(self, url: str, cancel=None) -> None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._robots_lock:
            cached = self._robots.get(origin)
        if cached is None or time.monotonic() - cached[0] > ROBOTS_TTL:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                body, _ = catalog_http.fetch_bytes(origin + "/robots.txt", 512 * 1024, cancel=cancel)
                parser.parse(body.decode("utf-8", "replace").splitlines())
            except catalog_http.HTTPStatusError as exc:
                if 400 <= exc.status < 500:
                    parser = None  # no robots file: everything is allowed
                else:
                    raise GameDockError(f"No se pudo leer robots.txt de {parts.hostname}") from exc
            with self._robots_lock:
                self._robots[origin] = cached = (time.monotonic(), parser)
        if cached[1] is not None and not cached[1].can_fetch("GameDock", url):
            raise GameDockError(f"robots.txt no permite leer {parts.path or '/'}")

    def _fetch_checked(self, url: str, limit: int, *, cancel=None, seconds=None) -> tuple[bytes, str]:
        self._check_robots(url, cancel)
        data, final = catalog_http.fetch_bytes(url, limit, cancel=cancel, seconds=seconds)
        if catalog_http.host_of(final) not in self.allowed_hosts:
            raise GameDockError("La respuesta salió del sitio de origen")
        return data, final

    # ---- index --------------------------------------------------------------------------

    def _post_sitemaps(self, data: bytes) -> tuple[list[str], list[str]]:
        urls: list[str] = []
        errors: list[str] = []
        for node in _parse_xml(data, "sitemapindex"):
            loc = _child_text(node, "loc")
            if len(loc) > MAX_URL_CHARS:
                errors.append("Sitemap con URL demasiado larga rechazado")
                continue
            parts = urlsplit(loc)
            if not _POST_SITEMAP.match(parts.path.rsplit("/", 1)[-1]):
                continue  # pages, categories and tags are not articles
            if parts.scheme not in ("http", "https") or (parts.hostname or "").lower() not in self.allowed_hosts:
                errors.append(f"Sitemap fuera del sitio rechazado: {parts.hostname or 'sin host'}")
            elif loc not in urls:
                urls.append(loc)
        return urls, errors

    def _page_records(self, data: bytes) -> list[tuple[str, str]]:
        records: dict[str, str] = {}
        for node in _parse_xml(data, "urlset"):
            loc = _child_text(node, "loc")
            if len(loc) > MAX_URL_CHARS:
                continue  # checked before urlsplit, which would copy an oversized string again
            parts = urlsplit(loc)
            if (
                parts.scheme in ("http", "https")
                and (parts.hostname or "").lower() in self.allowed_hosts
                and parts.username is None
                and not parts.query
                and not parts.fragment
                and parts.path.strip("/")
                and not parts.path.startswith("/search/")
            ):
                records.setdefault(loc, _clean(_child_text(node, "lastmod"), 40))
        return list(records.items())

    def _save_batch(self, records: list[tuple[str, str]]) -> None:
        rows = []
        for url, lastmod in records:
            slug = _slug(url)
            title = title_from_slug(slug)
            rows.append((_entry_id(url), url, title, lastmod, _search_key(title, slug)))
        with self.store.write() as conn:
            conn.executemany(
                "INSERT INTO entries (id, url, title, lastmod, search) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(url) DO UPDATE SET lastmod=excluded.lastmod",
                rows,
            )

    def sync_index(self, progress=None, cancel=None) -> dict:
        def report(done: int, total: int, message: str) -> None:
            if progress:
                progress({"phase": "index", "done": done, "total": total, "message": message})

        def cancelled() -> bool:
            return bool(cancel and cancel.is_set())

        try:
            data, _ = self._fetch_checked(self.index_url, MAX_INDEX_BYTES, cancel=cancel)
        except Cancelled:
            sitemaps, errors = [], ["Cancelado"]
        else:
            sitemaps, errors = self._post_sitemaps(data)
            if not sitemaps:
                errors.append("El índice no publica sitemaps de artículos")
        total, done = len(sitemaps), 0
        report(0, total, "Índice leído")
        for url in sitemaps:
            name = url.rsplit("/", 1)[-1]
            if cancelled():
                errors.append("Cancelado")
                break
            try:
                body, _ = self._fetch_checked(url, MAX_SITEMAP_BYTES, cancel=cancel, seconds=SITEMAP_BUDGET)
                self._save_batch(self._page_records(body))
            except Cancelled:
                errors.append("Cancelado")
                break
            except GameDockError as exc:
                errors.append(f"{name}: {exc}")
                report(done, total, f"Error en {name}")
                continue
            done += 1
            report(done, total, name)
        complete = not errors and done == total and total > 0
        with self.store.write() as conn:
            self.store.set_meta(conn, "complete", "1" if complete else "0")
            if done:
                self.store.set_meta(conn, "last_sync", datetime.now(UTC).isoformat(timespec="seconds"))
        return {
            "indexed": self._count(),
            "sitemaps_done": done,
            "sitemaps_total": total,
            "complete": complete,
            "errors": errors,
        }

    def _count(self) -> int:
        with self.store.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]

    def stats(self) -> dict:
        return {
            "indexed": self._count(),
            "last_sync": self.store.meta("last_sync"),
            "complete": self.store.meta("complete") == "1",
        }

    # ---- search and details -------------------------------------------------------------

    def search(self, query: str = "", limit: int = 80, offset: int = 0) -> dict:
        limit = max(1, min(int(limit), MAX_LIMIT))
        offset = max(0, int(offset))
        words = str(query).casefold().split()
        where = " AND ".join(["search LIKE ? ESCAPE '\\'"] * len(words)) or "1"
        args = [_like(w) for w in words]
        with self.store.connect() as conn:
            matched = conn.execute(f"SELECT COUNT(*) FROM entries WHERE {where}", args).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM entries WHERE {where} ORDER BY title COLLATE NOCASE, id LIMIT ? OFFSET ?",
                [*args, limit, offset],
            ).fetchall()
            indexed = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        nxt = offset + len(rows)
        return {
            "items": [entry_dict(r, self.root) for r in rows],
            "matched": matched,
            "indexed": indexed,
            "next_offset": nxt if nxt < matched else None,
        }

    def get_entry(self, entry_id: str) -> dict:
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM entries WHERE id=?", (str(entry_id),)).fetchone()
        if row is None:
            raise GameDockError("Entrada del catálogo no encontrada")
        return entry_dict(row, self.root)

    @staticmethod
    def _parse_article(data: bytes) -> tuple[str, list[dict]]:
        title, links, _description, _images = CatalogService._parse_page(data)
        return title, links

    @staticmethod
    def _parse_page(
        data: bytes, base_url: str = "", allowed_hosts=frozenset()
    ) -> tuple[str, list[dict], str, list[str]]:
        """(title, mirror links, description, image URLs) of one article page."""
        soup = BeautifulSoup(data.decode("utf-8", "replace"), "html.parser")
        article = soup.find("article")
        if article is None:
            raise GameDockError("La página no contiene un artículo")
        title = ""
        heading = article.find("h1") or soup.find("h1")  # live pages put the h1 before <article>
        if heading is not None:
            for junk in heading(["script", "style"]):
                junk.decompose()
            title = _clean(heading.get_text(), 200)
        links: list[dict] = []
        seen: set[str] = set()
        for anchor in article.select("a.gp-download-buttons, a.enjoy-css"):
            href = str(anchor.get("href") or "").strip()
            parts = urlsplit(href)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or href in seen
                or any(c in href for c in ("\r", "\n", "\x00", " "))
            ):
                continue
            seen.add(href)
            info = classify(href)
            links.append(
                {
                    "url": href,
                    "label": _clean(anchor.get_text(), 60) or "Download",
                    "host": info["host"],
                    "automatic": info["kind"] != "manual",
                }
            )
            if len(links) >= MAX_LINKS:
                break
        description, images = catalog_media.parse_media(soup, article, base_url, allowed_hosts)
        return title, links, description, images

    def details(self, entry_id: str, cancel=None) -> dict:
        entry = self.get_entry(entry_id)
        if catalog_http.host_of(entry["url"]) not in self.allowed_hosts:
            raise GameDockError("La entrada no pertenece al sitio de origen")
        try:
            data, final = self._fetch_checked(entry["url"], MAX_ARTICLE_BYTES, cancel=cancel)
        except Cancelled as exc:
            raise GameDockError("Cancelado") from exc
        title, links, description, images = self._parse_page(data, final, self.allowed_hosts)
        changed = images != entry["image_urls"]
        with self.store.write() as conn:
            fields = {"details_loaded": 1, "links": json.dumps(links), "description": description,
                      "image_urls": json.dumps(images), "media_loaded": 1}
            if title:
                fields.update(title=title, title_verified=1, search=_search_key(title, _slug(entry["url"])))
            if changed:  # other pictures than the cached ones: the cache no longer describes this page
                fields.update(cover_path="", screenshot_paths="[]", cover_tried=0, shots_tried=0)
            columns = ", ".join(f"{name}=?" for name in fields)
            conn.execute(f"UPDATE entries SET {columns} WHERE id=?", [*fields.values(), entry["id"]])
        if changed:
            catalog_media.remove_cache(self.root, entry["id"])
        return self.get_entry(entry["id"])

    # ---- artwork ------------------------------------------------------------------------------

    @contextmanager
    def _art_lock(self, entry_id: str, cancel):
        """One artwork operation per entry at a time; waiting for it stays cancellable."""
        with self._art_guard:
            lock = self._art_locks.setdefault(entry_id, threading.Lock())
        while not lock.acquire(timeout=0.1):
            self._art_check(cancel)
        try:
            yield
        finally:
            lock.release()

    @staticmethod
    def _art_check(cancel) -> None:
        if cancel is not None and cancel.is_set():
            raise catalog_media.ArtworkCancelled("Cancelado")

    def _fetch_image(self, url: str, stem: str, entry_id: str, cancel) -> str:
        """Download, validate and cache one image; returns its path relative to the catalog root."""
        if not catalog_media.usable_url(url, self.allowed_hosts):
            raise catalog_media.MediaError("La URL de la imagen no está permitida")
        self._art_check(cancel)
        data, _final = self._fetch_checked(url, catalog_media.MAX_BYTES, cancel=cancel)
        self._art_check(cancel)
        image, kind = catalog_media.decode_bounded(data)
        encoded, ext = catalog_media.encode(image, kind)
        return catalog_media.store(self.root, entry_id, stem, encoded, ext)

    def _try_image(self, url: str, stem: str, entry_id: str, cancel) -> str:
        """`_fetch_image`, but a missing or refused image is '' (cancellation always propagates)."""
        try:
            return self._fetch_image(url, stem, entry_id, cancel)
        except Cancelled as exc:
            raise catalog_media.ArtworkCancelled("Cancelado") from exc
        except (GameDockError, OSError):
            self._art_check(cancel)
            return ""

    def _media_row(self, entry_id: str):
        with self.store.connect() as conn:
            return conn.execute(
                "SELECT media_loaded, cover_path, cover_tried, screenshot_paths, shots_tried FROM entries WHERE id=?",
                (entry_id,),
            ).fetchone()

    def artwork(self, entry_id: str, *, screenshots: bool = False, cancel=None) -> dict:
        """Entry with a locally cached cover (and up to three screenshots on request).

        Loads the page details first only when needed. Missing, refused or oversized images are not an
        error: the paths stay empty and title/mirrors already stored are kept. Cached art is reused
        without any request. Only cancellation raises (ArtworkCancelled: a GameDockError and a Cancelled).
        """
        self._art_check(cancel)
        entry_id = self.get_entry(entry_id)["id"]
        with self._art_lock(entry_id, cancel):
            entry = self.get_entry(entry_id)
            if not entry["details_loaded"] or not self._media_row(entry_id)["media_loaded"]:
                try:
                    entry = self.details(entry_id, cancel)
                except GameDockError:
                    self._art_check(cancel)  # a cancelled details call is a cancellation, not a failure
                    raise
            urls = entry["image_urls"]
            row = self._media_row(entry_id)
            now = time.time()
            if urls and not entry["cover_path"] and now - row["cover_tried"] >= catalog_media.RETRY_SECONDS:
                relative = self._try_image(urls[0], "cover", entry_id, cancel)
                with self.store.write() as conn:
                    conn.execute("UPDATE entries SET cover_path=?, cover_tried=? WHERE id=?",
                                 (relative, 0 if relative else now, entry_id))
            shots = urls[1 : 1 + catalog_media.MAX_SHOTS]
            if (
                screenshots
                and shots
                and not entry["screenshot_paths"]
                and now - row["shots_tried"] >= catalog_media.RETRY_SECONDS
            ):
                saved: list[str] = []
                for index, url in enumerate(shots, 1):
                    relative = self._try_image(url, f"shot{index}", entry_id, cancel)
                    if relative:
                        saved.append(relative)
                with self.store.write() as conn:  # a cancelled run saves nothing and is simply redone
                    conn.execute("UPDATE entries SET screenshot_paths=?, shots_tried=? WHERE id=?",
                                 (json.dumps(saved), 0 if saved else now, entry_id))
            return self.get_entry(entry_id)

    # ---- download jobs ------------------------------------------------------------------

    def _job_dir(self, job_id: str) -> Path:
        return self.root / "jobs" / job_id

    def _update_job(self, job_id: str, **fields) -> None:
        columns = ", ".join(f"{name}=?" for name in fields)
        with self.store.write() as conn:
            conn.execute(f"UPDATE jobs SET {columns}, updated=? WHERE id=?", [*fields.values(), time.time(), job_id])

    def get_job(self, job_id: str) -> dict:
        self._reconcile()
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (str(job_id),)).fetchone()
        if row is None:
            raise GameDockError("Descarga no encontrada")
        return job_dict(row)

    def list_jobs(self) -> list[dict]:
        self._reconcile()
        with self.store.connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created DESC, rowid DESC").fetchall()
        return [job_dict(r) for r in rows]

    def _reconcile(self) -> None:
        """Fail active jobs whose owning process is gone, so they are never 'active' forever.

        Ownership is PID plus kernel start time: a live process keeps its jobs, a recycled PID does not.
        """

        def abandoned(conn) -> list[str]:
            rows = conn.execute(
                "SELECT id, owner_pid, owner_start FROM jobs WHERE status IN ('downloading', 'extracting')"
            ).fetchall()
            return [
                r["id"]
                for r in rows
                if not r["owner_start"] or downloads.process_start(r["owner_pid"]) != r["owner_start"]
            ]

        with self.store.connect() as conn:
            if not abandoned(conn):
                return
        with self.store.write() as conn:
            stale = abandoned(conn)
            for job_id in stale:
                conn.execute(
                    "UPDATE jobs SET status='failed', error=?, updated=? WHERE id=?",
                    ("Interrumpido: la aplicación se cerró antes de terminar", time.time(), job_id),
                )
        for job_id in stale:
            job_dir = self._job_dir(job_id)
            if not job_dir.is_dir() or job_dir.is_symlink():
                continue
            for child in job_dir.iterdir():
                if child.is_symlink():
                    continue
                if child.is_file() and child.name.endswith(".part"):
                    child.unlink(missing_ok=True)
                elif child.is_dir() and child.name.startswith(".staging-"):
                    shutil.rmtree(child, ignore_errors=True)

    def download(self, entry_id: str, link_url: str, progress=None, cancel=None) -> dict:
        entry = self.get_entry(entry_id)
        if not entry["details_loaded"]:
            raise GameDockError("Carga los detalles de la página antes de descargar")
        if link_url not in {link["url"] for link in entry["links"]}:
            raise GameDockError("El enlace no pertenece a los enlaces de esta página")
        if classify(link_url)["kind"] == "manual":
            raise GameDockError(f"{catalog_http.host_of(link_url)} es un enlace manual: ábrelo en el navegador")
        job_id = uuid.uuid4().hex
        job_dir = self._job_dir(job_id)
        job_dir.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        job_dir.mkdir(mode=0o700)
        now = time.time()
        with self.store.write() as conn:
            conn.execute(
                "INSERT INTO jobs (id, entry_id, title, source_url, mirror_url, status, owner_pid, owner_start,"
                " created, updated) VALUES (?, ?, ?, ?, ?, 'downloading', ?, ?, ?, ?)",
                (job_id, entry["id"], entry["title"], entry["url"], redact(link_url), os.getpid(),
                 downloads.process_start(os.getpid()), now, now),
            )

        def report(done: int, total: int | None, message: str) -> None:
            if progress:
                progress({"phase": "download", "done": done, "total": total, "message": message})

        saved = [0.0]

        def on_progress(done: int, total: int | None) -> None:
            if time.monotonic() - saved[0] >= 1.0 or done == total:
                saved[0] = time.monotonic()
                self._update_job(job_id, bytes_done=done, bytes_total=total)
            report(done, total, "Descargando")

        try:
            source = downloads.resolve(link_url, cancel)
            report(0, source.size, "Enlace resuelto")
            path, digest, size = downloads.transfer(source, job_dir, on_progress, cancel)
        except downloads.Cancelled:
            self._update_job(job_id, status="cancelled", error="Cancelado por el usuario")
            return self.get_job(job_id)
        except GameDockError as exc:
            self._update_job(job_id, status="failed", error=str(exc))
            raise
        except BaseException as exc:
            self._update_job(job_id, status="failed", error=f"Error inesperado: {type(exc).__name__}")
            raise
        self._update_job(
            job_id, status="downloaded", bytes_done=size, bytes_total=size, archive_path=str(path), sha256=digest,
            error="",
        )
        return self.get_job(job_id)

    # ---- extraction and registration ----------------------------------------------------

    def _owned_archive(self, job: dict) -> Path:
        job_dir = self._job_dir(job["id"])
        path = Path(job["archive_path"]) if job["archive_path"] else None
        if path is None or path.is_symlink() or not path.is_file():
            raise GameDockError("Esta descarga no tiene un archivo para extraer")
        if os.path.realpath(path.parent) != os.path.realpath(job_dir):
            raise GameDockError("El archivo no pertenece a esta descarga")
        return path

    def extract(self, job_id: str, progress=None, cancel=None) -> dict:
        job = self.get_job(job_id)
        if job["status"] in ("ready", "registered") and job["extracted_dir"]:
            return job
        if job["status"] in ("downloading", "extracting"):
            raise GameDockError("La descarga sigue en curso")
        archive = self._owned_archive(job)
        with self.store.write() as conn:  # claim the job atomically
            status = conn.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()["status"]
            if status in ("downloading", "extracting"):
                raise GameDockError("La extracción ya está en curso")
            conn.execute(
                "UPDATE jobs SET status='extracting', error='', owner_pid=?, owner_start=?, updated=? WHERE id=?",
                (os.getpid(), downloads.process_start(os.getpid()), time.time(), job_id),
            )
        job_dir = self._job_dir(job_id)
        try:
            # A crash after publication leaves this job's own tree without a ready row: adopt it
            # only when it is provably the one published here, else extract (which never clobbers).
            final = archives.adopt_published(archive, job_dir, cancel) or archives.extract_archive(
                archive, job_dir, progress, cancel
            )
            executables = archives.find_executables(final)
        except downloads.Cancelled:
            self._update_job(job_id, status="cancelled", error="Extracción cancelada")
            return self.get_job(job_id)
        except GameDockError as exc:
            self._update_job(job_id, status="failed", error=str(exc))
            raise
        except OSError as exc:
            message = f"Error de disco al extraer: {exc.strerror or exc}"
            self._update_job(job_id, status="failed", error=message)
            raise GameDockError(message) from exc
        except BaseException as exc:
            self._update_job(job_id, status="failed", error=f"Error inesperado: {type(exc).__name__}")
            raise
        self._update_job(
            job_id, status="ready", extracted_dir=str(final), executables=json.dumps(executables), error=""
        )
        archives.release_publication(job_dir)
        return self.get_job(job_id)

    def _owned_exe(self, job: dict, exe: str) -> Path:
        if job["status"] not in ("ready", "registered") or not job["extracted_dir"]:
            raise GameDockError("Extrae la descarga antes de agregarla a la biblioteca")
        root = os.path.realpath(self._job_dir(job["id"]) / "extracted")
        path = os.path.abspath(exe) if exe else ""
        if (
            exe not in job["executables"]
            or os.path.realpath(path) != path
            or not path.startswith(root + os.sep)
            or os.path.islink(path)
            or not os.path.isfile(path)
        ):
            raise GameDockError("El ejecutable no es uno de los descubiertos en esta descarga")
        return Path(path)

    def _cached_cover(self, entry_id: str) -> str:
        """The entry's validated cached cover, or '' (unknown entry, no art, deleted file)."""
        try:
            return self.get_entry(entry_id)["cover_path"]
        except GameDockError:
            return ""

    def register(self, job_id: str, exe: str, library) -> dict:
        job = self.get_job(job_id)
        path = self._owned_exe(job, str(exe))
        title = re.sub(r"\s*free download.*$", "", job["title"], flags=re.IGNORECASE).strip() or job["title"]
        name = title[:80] + (" (instalador)" if archives.is_installer(str(path)) else "")
        values = {"name": name, "exe": str(path)}
        cover = self._cached_cover(job["entry_id"])
        if cover:  # already downloaded and validated: referenced in place, nothing is fetched here
            values["cover_path"] = cover
        with self.store.write() as conn:
            row = conn.execute(
                "SELECT game_id FROM registrations WHERE job_id=? AND exe=?", (job_id, str(path))
            ).fetchone()
            if row is not None:
                try:
                    return library.get_game(row["game_id"])
                except GameDockError:
                    pass  # the registration was removed from the library: add it again
            game = library.add_game(values)
            conn.execute(
                "INSERT INTO registrations (job_id, exe, game_id) VALUES (?, ?, ?) "
                "ON CONFLICT(job_id, exe) DO UPDATE SET game_id=excluded.game_id",
                (job_id, str(path), game["id"]),
            )
            conn.execute(
                "UPDATE jobs SET status='registered', game_id=?, updated=? WHERE id=?",
                (game["id"], time.time(), job_id),
            )
        return game

    # ---- redesign contract: games grouped from pages (owner: meta child) -----------------
    # Shapes: docs/redesign-contract.md, "Catalog games". These stubs only fix the names.

    def search_games(self, query: str = "", *, sort: str = "recent", offset: int = 0,
                     limit: int = 60, filter: str = "all") -> dict:
        raise NotImplementedError("CatalogService.search_games: owned by the meta child")

    def get_game(self, key: str) -> dict:
        raise NotImplementedError("CatalogService.get_game: owned by the meta child")

    def game_details(self, key: str, entry_id: str | None = None, *, cancel=None) -> dict:
        raise NotImplementedError("CatalogService.game_details: owned by the meta child")

    def game_art(self, key: str, *, hero: bool = False, screenshots: bool = False,
                 cancel=None) -> dict:
        raise NotImplementedError("CatalogService.game_art: owned by the meta child")

    def set_library(self, games: list[dict]) -> None:
        raise NotImplementedError("CatalogService.set_library: owned by the meta child")

    def check_game_updates(self, games: list[dict]) -> list[dict]:
        raise NotImplementedError("CatalogService.check_game_updates: owned by the meta child")

    def index_age(self) -> float | None:
        raise NotImplementedError("CatalogService.index_age: owned by the meta child")
