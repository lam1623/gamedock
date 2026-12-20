"""CatalogService: public sitemap index, search, on-demand details, downloads, extraction."""

from __future__ import annotations

import bisect
import calendar
import hashlib
import itertools
import json
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import defusedxml.ElementTree as SafeET
from bs4 import BeautifulSoup
from defusedxml import DefusedXmlException

from . import (
    archives,
    catalog_http,
    catalog_media,
    catalog_titles,
    downloads,
    recommend,
    steam_store,
)
from .catalog_http import Cancelled
from .catalog_store import CatalogStore, entry_dict, job_dict, owned_art, redact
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


_UTF8_BOM = b"\xef\xbb\xbf"
_ASCII_SPACE = b" \t\r\n"


def _xml_start(data: bytes) -> bytes:
    """The document from its first markup byte. XML 1.0 allows the declaration only at byte 0, but
    WordPress sites can print whitespace before their sitemaps (repack-games.com sends 14 spaces, #22).
    Only ASCII whitespace that precedes a '<' is dropped, after an optional UTF-8 BOM that is kept; any
    other prefix, UTF-16 included, reaches the parser unchanged."""
    bom = _UTF8_BOM if data.startswith(_UTF8_BOM) else b""
    body = data[len(bom):]
    stripped = body.lstrip(_ASCII_SPACE)
    if len(stripped) == len(body) or not stripped.startswith(b"<"):
        return data
    return bom + stripped


def _parse_xml(data: bytes, root_tag: str) -> list:
    """Parse bounded sitemap XML. The parser itself refuses any DTD, entity or external reference,
    whatever byte encoding the document declares (UTF-16 included)."""
    try:
        root = SafeET.fromstring(_xml_start(data), forbid_dtd=True, forbid_entities=True, forbid_external=True)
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


# ---- redesign: games grouped from pages ----------------------------------------------------

_GAME_FIELDS = ("game_key", "game_title", "version", "edition", "grp", "build", "label", "vsort", "parsed")
_CHUNK = 500  # SQL host parameters per IN (...) list
SORTS = ("recent", "az", "newest", "oldest", "rating", "developer")
FACET_SORTS = frozenset({"newest", "oldest", "rating", "developer"})  # #19: their cards carry the sorted value
FILTERS = ("all", "installed", "updates")
MAX_GAME_LIMIT = 200
MAX_KEY_CHARS = 300
NEGATIVE_SECONDS = 7 * 24 * 3600.0  # Steam has no match for a title: ask again after a week
PARALLEL_ART = 4  # Steam images of one game fetched at once (cover, hero + logo, screenshots)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
# recommended mirror: direct HTTP over Pixeldrain over MediaFire, else the first manual link
_LINK_RANK = {"direct": 0, "pixeldrain": 1, "mediafire": 2}
# recommend_version reads at most this many version pages older than the newest per call (parent's
# assumption for #8, the owner did not set it: about five seconds of page reads)
RECOMMEND_PAGES = 5
# #14 enrich_recommendations bounds: marked games per run, GetItems requests per run (50 apps each), store
# queries per marked app and week (measured: Satisfactory's two queries find 100+ catalog look-alikes)
ENRICH_MARKS = 10
ENRICH_BATCHES = 4
ENRICH_QUERIES = 2
# #19: genre, year, tags, rating and developer from one paged pass of Steam's store (measured 2026-11-11,
# docs/evidence/2026-11-11-facets/). The store is paged again at most once a week; in between, new catalog
# titles are matched against the stored map.
FACET_PASS_SECONDS = 7 * 24 * 3600.0
# The «Género» menu (parent's reading, his to change): Steam's genres without the non-genres Indie, Early
# Access and Free to Play, then the sub-genres and themes his catalog's matched games carry most (measured
# counts over 22,045 games; a tag inside a kept one, such as Psychological Horror under Horror, left out).
# Names: Steam's own (tagdata/populartags), used until the store's list is stored.
GENRE_NAMES = {
    "19": ("Acción", "Action"), "21": ("Aventura", "Adventure"), "122": ("Rol", "RPG"),
    "9": ("Estrategia", "Strategy"), "599": ("Simulación", "Simulation"), "597": ("Casuales", "Casual"),
    "701": ("Deportes", "Sports"), "699": ("Carreras", "Racing"), "128": ("Multijugador masivo", "Massively Multiplayer"),
    "3834": ("Exploración", "Exploration"), "1684": ("Fantasía", "Fantasy"), "1664": ("Puzles", "Puzzle"),
    "1667": ("Terror", "Horror"), "4085": ("Anime", "Anime"), "3942": ("Ciencia ficción", "Sci-fi"),
    "1695": ("Mundo abierto", "Open World"), "1773": ("Arcade", "Arcade"), "1774": ("Disparos", "Shooter"),
    "12472": ("Gestión", "Management"), "3810": ("Sandbox", "Sandbox"),
}
GENRES = tuple(GENRE_NAMES)
FILTER_TAGS = 20  # chosen tags per search, at most
_JOB_LOCKS: dict[str, threading.Lock] = {}
_JOB_GUARD = threading.Lock()
_JOB_STATUS: dict[str, dict] = {}  # the last progress of the classification running on each database


def _set_job_status(path: Path, info: dict | None) -> None:
    with _JOB_GUARD:
        if info is None:
            _JOB_STATUS.pop(str(path), None)
        else:
            _JOB_STATUS[str(path)] = dict(info)


def _job_lock(path: Path) -> threading.Lock:
    """One classification at a time per catalog database in this process (the window and the update check
    each build their own CatalogService)."""
    with _JOB_GUARD:
        return _JOB_LOCKS.setdefault(str(path), threading.Lock())


def _year(released) -> int:
    return time.gmtime(released).tm_year if isinstance(released, int) and released > 0 else 0


def _decade_bounds(decade: str) -> tuple[int, int]:
    start = int(decade)
    return calendar.timegm((start, 1, 1, 0, 0, 0)), calendar.timegm((start + 10, 1, 1, 0, 0, 0))


def _tag_ids(text) -> list[str]:
    return [t for t in str(text or "").split(",") if t]


def _game_columns(title: str, url: str, verified: bool) -> dict:
    """The parsed-game columns of one stored page (catalog_titles), in _GAME_FIELDS order."""
    parsed = catalog_titles.parse_entry(title, url, verified)
    key = parsed["key"] or "page" + _entry_id(url)
    return {
        "game_key": key,
        "game_title": parsed["game"] or title,
        "version": parsed["version"],
        "edition": parsed["edition"],
        "grp": parsed["group"],
        "build": parsed["build"],
        "label": catalog_titles.label_of(parsed),
        "vsort": catalog_titles.version_sort(parsed["version"], parsed["build"]),
        "parsed": catalog_titles.PARSER_VERSION,
    }


# Bump when the ordering of pages inside a game changes: stored games regroup on the next grouped call.
# 3: dated evidence orders the schemes (#16): a v42.22.2 page no longer drops below builds re-dated in a batch.
# 4: release names read for what they are (#17, catalog_titles.release_identities): days written as builds are dates,
#    bare counters join their dotted family. No parsed column changes, so the pages are not re-parsed.
# 5: release names only dates and the build clock decide (#18, _identities): day-shaped Steam builds, YYYYMMDD days,
#    decimal-style versions.
GROUPING_VERSION = 5

# Evidence a re-date cannot fake (#16, measured on the owner's catalog of 2026-11-11). The site re-dates pages in
# batches: whole-site ones put thousands of pages on one sitemap-lastmod minute (12,758 on 2026-09-06 07:11; an
# ordinary minute holds 2, the 99.9th percentile 21), and per-game ones walk one game's pages a few seconds apart
# (Project Zomboid: 13 pages from 10:48:40 to 10:49:18). A lastmod in either is not a release date.
SITE_BATCH_PAGES = 30  # pages on one lastmod minute, catalog-wide, that make it a site batch
GAME_BATCH_PAGES = 3  # pages of one game, each within GAME_BATCH_SECONDS of the previous, that make a game batch
GAME_BATCH_SECONDS = 600
# Steam build numbers are one clock for every game: the catalog's own build pages with a trustworthy lastmod date
# each 100,000-build bucket (its 25th percentile, buckets of 10+ pages, fitted monotone). Median error 5 days.
CLOCK_BUCKET = 100_000
CLOCK_PAGES = 10
# A build page posted more than this after its build's clock date is a re-date or an in-place update; measured on
# ten such pages (headings read): six still held the old build, four had been updated in place.
CLOCK_LATE = 60 * 86400
# #18: a day-shaped build posted more than YEAR after the day it spells, near its clock date, is a Steam build; a
# YYYYMMDD build posted within DAY_LATE of its day, long before its clock date, is a day. The 0xdeadcode group names
# its builds by day (#17: 502 of its 507 day-shaped builds), so the clock never overrules its days.
YEAR = 365 * 86400
DAY_LATE = 60 * 86400
DAY_GROUPS = frozenset({"0xdeadcode", "0xdeadc0de"})


def _grouping_stamp() -> str:
    return f"{catalog_titles.PARSER_VERSION}:{GROUPING_VERSION}"


def _stamp(lastmod: str) -> int | None:
    """Seconds since the epoch of a sitemap lastmod (naive: UTC), or None when it is not a date."""
    try:
        moment = datetime.fromisoformat(lastmod or "")
    except ValueError:
        return None
    return int((moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp())


def _order_evidence(conn) -> tuple[frozenset, tuple[list[int], list[float]]]:
    """(site-batch minutes, build clock) of the whole catalog, for _rank_keys."""
    batches = frozenset(row[0] for row in conn.execute(
        "SELECT substr(lastmod, 1, 16) AS minute FROM entries GROUP BY minute HAVING COUNT(*) >= ?",
        (SITE_BATCH_PAGES,)))
    buckets: dict[int, list[int]] = {}
    for build, lastmod in conn.execute("SELECT build, lastmod FROM entries WHERE length(build) >= 7"):
        stamp = _stamp(lastmod)
        # a "build" that is a day (Remnant 2's 23042024) is no Steam build number: it never feeds the clock
        if build.isdigit() and stamp is not None and lastmod[:16] not in batches \
                and catalog_titles.release_identity("", build, lastmod)[0] == "build":
            buckets.setdefault(int(build) // CLOCK_BUCKET, []).append(stamp)
    blocks: list[list] = []  # pool adjacent violators: [stamp sum, pages, buckets]
    points = sorted((bucket, sorted(v)[len(v) // 4], len(v)) for bucket, v in buckets.items() if len(v) >= CLOCK_PAGES)
    for _bucket, stamp, pages in points:
        blocks.append([stamp * pages, pages, 1])
        while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
            total, pages, count = blocks.pop()
            blocks[-1] = [blocks[-1][0] + total, blocks[-1][1] + pages, blocks[-1][2] + count]
    return batches, ([p[0] for p in points], [total / pages for total, pages, count in blocks for _ in range(count)])


def _clock_date(clock, build: str) -> int | None:
    """The build clock's date for a Steam build number, or None outside the numbers the catalog dates (a 'build'
    that is really a date, 29022024, or another store's number)."""
    numbers, dates = clock
    if not numbers or not build.isdigit() or len(build) < 7:
        return None
    bucket = int(build) // CLOCK_BUCKET
    if not numbers[0] <= bucket <= numbers[-1]:
        return None
    return int(dates[bisect.bisect_left(numbers, bucket)])


def _version_date(value: str) -> int | None:
    """The day a date-named release carries in its own name (its "date" identity: 20250503, 20260415a)."""
    try:
        return int(datetime.strptime(value[:8], "%Y%m%d").replace(tzinfo=UTC).timestamp())
    except ValueError:
        return None


def _stale(row) -> bool:
    """True when the page's real heading was read and names the same build as its URL slug: the page still holds
    that old build. (The site also updates pages in place under the old slug, Project Zomboid's v42.22.2: their
    heading names the new release, so a late lastmod there is the update's own date.)"""
    if not row["title_verified"]:
        return False
    return catalog_titles.parse_title(catalog_titles.slug_text(row["url"]), from_slug=True)["build"] == row["build"]


def _updated_in_place(row) -> bool:
    """True when the page's real heading was read and names another release than its URL slug: the site updated
    the page in place (Project Zomboid's build-23177452 page now holds v42.22.2), so its lastmod is the date of
    the release it holds, proven by the heading, not a re-date."""
    if not row["title_verified"]:
        return False
    slug = catalog_titles.parse_title(catalog_titles.slug_text(row["url"]), from_slug=True)
    return (catalog_titles.release_identity(slug["version"], slug["build"])
            != catalog_titles.release_identity(row["version"], row["build"]))


def _identities(rows, trusted: set, clock) -> list[tuple[str, str]]:
    """Release identity of every page of ONE game (catalog_titles.release_identities), plus the readings only its
    dated pages and the build clock can decide (#18, measured on the owner's catalog of 2026-11-11):

    - a day-shaped "build" (DDMMYYYY) posted, in no re-date batch, within CLOCK_LATE of the clock's date for that
      Steam build number and more than a year after the day it spells is that Steam build (Aooni's "Build 18112020",
      posted 2025-05-27; the clock dates build 18,112,020 to 2025-04-19). Never on a page of the 0xdeadcode group,
      which names its builds by day: Handball 17's "17112016" is 17 Nov 2016, six days after its release, though
      the clock fits too;
    - a "build" shaped YYYYMMDD posted, in no batch, 0 to 60 days after that day while the clock dates the number (if
      at all) more than CLOCK_LATE after the post is that day (The Troop's "Build 20241125", posted 2024-12-04; the
      clock dates build 20,241,125 to 2025-10): a page cannot name a Steam build that did not exist yet;
    - two-part versions whose dates follow the decimals read as decimals (catalog_titles.decimal_identities).
    """
    identities = catalog_titles.release_identities([(r["version"], r["build"], r["lastmod"]) for r in rows])
    identities = catalog_titles.decimal_identities(
        identities, [(r["version"], r["lastmod"] if r["id"] in trusted else "") for r in rows])
    for index, (row, (scheme, value)) in enumerate(zip(rows, identities, strict=True)):
        build, posted = row["build"], _stamp(row["lastmod"])
        if row["id"] not in trusted or not build or posted is None:
            continue
        clock_date = _clock_date(clock, build)
        if scheme == "date" and clock_date is not None and abs(posted - clock_date) <= CLOCK_LATE \
                and posted - (_version_date(value) or posted) > YEAR \
                and not DAY_GROUPS.intersection(row["grp"].casefold().split("-")):
            identities[index] = ("build", build.zfill(12))
        elif scheme == "build":
            day = catalog_titles.release_identity(build, "")
            when = _version_date(day[1]) if day[0] == "date" else None
            if when is not None and 0 <= posted - when <= DAY_LATE \
                    and (clock_date is None or clock_date > posted + CLOCK_LATE):
                identities[index] = day
    return identities


def _rank_keys(rows, batches=frozenset(), clock=((), ())) -> dict[str, str]:
    """Newest-first sort text for every page of ONE game (descending string order = newest first).

    Inside one scheme (builds, dotted versions...) release identity decides, never the lastmod: the site re-dates
    old pages. Across schemes, dated evidence decides: a date-named release's own day (v20250503); else a page's
    lastmod when it is in no re-date batch (site-wide minute or game run, see SITE_BATCH_PAGES), capped near its
    build's clock date once its heading proved it an old build page (_stale); else for a build page its date on the
    build clock. A release is
    placed at the earliest evidence of itself and every higher release of its scheme (a late date on an old page,
    a re-date no batch revealed, cannot lift it), and releases above every dated one at the latest evidence below
    them. That keeps the value order inside the scheme and makes the order total, with one exception: a release
    with no evidence of its own whose pages have not changed since before a proven date of a lower release (a
    date-named release's day, or a page the heading proved updated in place) is placed at its own last change,
    because a lastmod is always at or after its content: Project Zomboid's "v43.15.3", unchanged since a batch of
    2026-04-25, cannot be newer than v42.22.2, posted in place on 2026-11-10 (Steam news has no 43.x: the release
    group mislabelled it). Ties (no evidence at all) fall back to ranking whole schemes: the one most pages use
    first, then the scheme of the most recently dated page. Pages naming no release come last. Release identities
    come from _identities (rows need the entries columns id, url, lastmod, version, build, grp, title_verified).
    """
    stamps = {r["id"]: _stamp(r["lastmod"]) for r in rows}
    dated = sorted((s, i) for i, s in stamps.items() if s is not None)
    in_batch: set[str] = set()
    run: list[str] = []
    for index, (stamp, entry) in enumerate(dated):
        if run and stamp - dated[index - 1][0] > GAME_BATCH_SECONDS:
            in_batch.update(run if len(run) >= GAME_BATCH_PAGES else ())
            run = []
        run.append(entry)
    in_batch.update(run if len(run) >= GAME_BATCH_PAGES else ())
    # a lastmod in no re-date batch: the page's post date
    trusted = {r["id"] for r in rows
               if stamps[r["id"]] is not None and r["lastmod"][:16] not in batches and r["id"] not in in_batch}
    identity = dict(zip((r["id"] for r in rows), _identities(rows, trusted, clock), strict=True))
    evidence: dict[str, int] = {}
    proven: set[str] = set()  # evidence that is the release's own date beyond doubt
    for row in rows:
        entry, stamp = row["id"], stamps[row["id"]]
        scheme = identity[entry][0]
        date = (_version_date(identity[entry][1]) if scheme == "date"
                else _clock_date(clock, row["build"]) if scheme == "build" else None)
        if scheme == "date" and date is not None:  # the release's own day, in its name
            evidence[entry] = date
            proven.add(entry)
        elif stamp is not None and _updated_in_place(row):  # the heading proves the page now holds this release
            evidence[entry] = stamp
            proven.add(entry)
        elif entry in trusted and stamp is not None:
            # a heading that names the slug's own build proves an old page: its late lastmod is a re-date
            evidence[entry] = min(stamp, date + CLOCK_LATE) if date is not None and _stale(row) else stamp
        elif date is not None:
            evidence[entry] = date
    stats: dict[str, list] = {}
    for row in rows:
        scheme = identity[row["id"]][0]
        if scheme:
            count, newest = stats.get(scheme, (0, ""))
            stats[scheme] = (count + 1, max(newest, row["lastmod"]))
    order = sorted(stats, key=lambda scheme: (stats[scheme][0], stats[scheme][1], scheme), reverse=True)
    rank = {scheme: len(order) - index for index, scheme in enumerate(order)}
    keys: dict[str, str] = {}
    for scheme in order:
        pages = sorted((r for r in rows if identity[r["id"]][0] == scheme), key=lambda r: identity[r["id"]][1])
        releases = [(value, list(group)) for value, group in
                    itertools.groupby(pages, key=lambda r: identity[r["id"]][1])]  # one release, maybe several pages
        dates = [min((evidence[r["id"]] for r in group if r["id"] in evidence), default=None)
                 for _value, group in releases]
        ceiling: list[int | None] = [None] * len(releases)  # the earliest evidence of this or any higher release
        for index in range(len(releases) - 1, -1, -1):
            above = ceiling[index + 1] if index + 1 < len(releases) else None
            ceiling[index] = min((d for d in (dates[index], above) if d is not None), default=None)
        floor, floor_proven = 0, False  # the latest evidence of the lower releases, and whether it is proven
        for (value, group), date, cap in zip(releases, dates, ceiling, strict=True):
            # an undated release sits as low as the releases around it allow, above every dated one at the floor
            when = floor if cap is None else cap if date is not None else min(floor, cap)
            if date is None and floor_proven:
                # ...but never after its own last change when a lower release's date is proven (a mislabel)
                changed = max((stamps[r["id"]] for r in group if stamps[r["id"]] is not None), default=None)
                if changed is not None and changed < when:
                    when = changed
            if date is not None and date >= floor:
                own = any(r["id"] in proven and evidence[r["id"]] == date for r in group)
                floor_proven = own if date > floor else floor_proven or own
            floor = max(floor, date or 0)
            for row in group:
                # ' ' sorts below '.', '0'-'9' and 'a'-'z': a shorter value ("1") is older than its extension
                keys[row["id"]] = f"1 {when:012d} {rank[scheme]} {value} {row['lastmod']} {row['id']}"
    for row in rows:
        keys.setdefault(row["id"], f"0 {row['lastmod']} {row['id']}")
    return keys


def _newer(a, b) -> bool:
    """True when page `a` is a strictly newer release than page `b` of the same game (rows with rank_key).

    The same release twice (a re-dated copy) is never newer. Two releases follow the game's own order
    (_rank_keys); a page naming no release compares by lastmod alone.
    """
    release_a = catalog_titles.release_identity(a["version"], a["build"])
    release_b = catalog_titles.release_identity(b["version"], b["build"])
    if not release_a[0] or not release_b[0]:
        return a["lastmod"] > b["lastmod"]
    return release_a != release_b and a["rank_key"] > b["rank_key"]


def _iso_date(lastmod: str) -> str:
    return lastmod[:10] if _ISO_DATE.match(lastmod or "") else ""


def _json_strings(text: str) -> list[str]:
    try:
        value = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _json_list_of_dicts(text: str) -> list[dict]:
    try:
        value = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _version_link(link: dict) -> dict:
    info = classify(link["url"])
    return {**link, "kind": "manual" if info["kind"] == "manual" else "auto", "host": info["host"]}


def _parallel(work, items: list) -> list:
    """``[work(item) for item in items]`` on up to PARALLEL_ART threads; the first error is raised once
    every started item has finished (so a cancellation never leaves a writer behind)."""
    if len(items) <= 1:
        return [work(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(PARALLEL_ART, len(items)), thread_name_prefix="gamedock-art") as pool:
        futures = [pool.submit(work, item) for item in items]
        results, error = [], None
        for future in futures:
            try:
                results.append(future.result())
            except BaseException as exc:  # noqa: BLE001 - re-raised below, after the others finished
                error = error or exc
    if error is not None:
        raise error
    return results


def _recommended(links: list[dict]) -> str:
    ranked = sorted(
        (link for link in links if classify(link["url"])["kind"] in _LINK_RANK),
        key=lambda link: _LINK_RANK[classify(link["url"])["kind"]],
    )
    if ranked:
        return ranked[0]["url"]
    manual = [link for link in links if link.get("kind") == "manual"]
    return manual[0]["url"] if manual else ""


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
        self._assets_lock = threading.Lock()
        self.steam = steam_store.SteamStore()
        self._games_lock = threading.Lock()
        self._games_ready = False
        self._library: list[dict] = []
        # #20: "Para ti" ranked once and kept until what it compares changes; one ranking at a time
        self._for_you_lock = threading.Lock()
        self._for_you_cache: tuple[tuple, dict] | None = None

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
        rows, errors = self._post_sitemap_rows(data)
        return [url for url, _lastmod in rows], errors

    def _post_sitemap_rows(self, data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
        """(article sitemap URL, its <lastmod> or ''), errors. Lastmod drives the incremental sync."""
        rows: dict[str, str] = {}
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
            elif loc not in rows:
                rows[loc] = _clean(_child_text(node, "lastmod"), 40)
        return list(rows.items()), errors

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
            game = _game_columns(title, url, False)
            rows.append((_entry_id(url), url, title, lastmod, _search_key(title, slug), *game.values()))
        names = ", ".join(_GAME_FIELDS)
        marks = ", ".join("?" * len(_GAME_FIELDS))
        with self.store.write() as conn:
            conn.executemany(
                f"INSERT INTO entries (id, url, title, lastmod, search, {names}) VALUES (?, ?, ?, ?, ?, {marks}) "
                "ON CONFLICT(url) DO UPDATE SET lastmod=excluded.lastmod",
                rows,
            )
            if self._grouped(conn):  # already grouped: new and changed pages join their game now
                keys: set[str] = set()
                urls = [url for url, _lastmod in records]
                for start in range(0, len(urls), _CHUNK):
                    part = urls[start:start + _CHUNK]
                    keys.update(r[0] for r in conn.execute(
                        f"SELECT game_key FROM entries WHERE url IN ({','.join('?' * len(part))})", part))
                self._regroup(conn, keys)

    def sync_index(self, progress=None, cancel=None, *, incremental: bool = False) -> dict:
        """Index every article sitemap; `incremental` skips sitemaps whose index lastmod did not change.

        `changed_sitemaps` counts the sitemaps that are new, changed or carry no lastmod (in both modes).
        A sitemap is remembered as synced only after its pages were saved, so a failed one is read again.
        """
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
            sitemaps, errors = self._post_sitemap_rows(data)
            if not sitemaps:
                errors.append("El índice no publica sitemaps de artículos")
        with self.store.connect() as conn:
            known = {r["url"]: (r["lastmod"], r["synced"]) for r in conn.execute("SELECT * FROM sitemaps")}
        total, done, changed = len(sitemaps), 0, 0
        report(0, total, "Índice leído")
        for url, lastmod in sitemaps:
            name = url.rsplit("/", 1)[-1]
            stored, synced = known.get(url, ("", 0.0))
            unchanged = bool(lastmod) and lastmod == stored and synced > 0
            changed += not unchanged
            if incremental and unchanged:
                done += 1
                report(done, total, f"{name} sin cambios")
                continue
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
            with self.store.write() as conn:
                conn.execute(
                    "INSERT INTO sitemaps (url, lastmod, synced) VALUES (?, ?, ?) ON CONFLICT(url) DO UPDATE"
                    " SET lastmod=excluded.lastmod, synced=excluded.synced", (url, lastmod, time.time()))
            done += 1
            report(done, total, name)
        complete = not errors and done == total and total > 0
        with self.store.write() as conn:
            self.store.set_meta(conn, "complete", "1" if complete else "0")
            if done:
                self.store.set_meta(conn, "last_sync", datetime.now(UTC).isoformat(timespec="seconds"))
            if complete:
                self.store.set_meta(conn, "complete_at", repr(time.time()))
        summary = {
            "indexed": self._count(),
            "sitemaps_done": done,
            "sitemaps_total": total,
            "complete": complete,
            "errors": errors,
            "changed_sitemaps": changed,
        }
        # #19: the automatic (updates.check_all) and the manual refresh both pass here: once the catalog was
        # classified, each refresh pages the store when the week is over and matches new titles locally
        if self.store.meta("facets_started") and "Cancelado" not in errors:
            try:
                summary["facets"] = self.classify(progress=progress, cancel=cancel)
            except GameDockError as exc:  # cancelled: the pages done are kept for the next run
                summary["facets"] = {"errors": [str(exc)]}
        return summary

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
        if title:  # the real heading may name another game than the slug guessed
            self._reparse(entry["id"])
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
    # Shapes: docs/redesign-contract.md, "Catalog games". Pages are grouped by the key that
    # catalog_titles parses from their title; the `games` table holds one row per key (its latest page,
    # page count and artwork). Grouping is filled lazily by the first grouped call, never in __init__.

    def _grouped(self, conn) -> bool:
        row = conn.execute("SELECT value FROM meta WHERE key='games_parser'").fetchone()
        return row is not None and row["value"] == _grouping_stamp()

    def _ensure_games(self) -> None:
        """Parse every page not parsed by the current parser and rebuild the games (once per service)."""
        if self._games_ready:
            return
        with self._games_lock:
            if self._games_ready:
                return
            version = catalog_titles.PARSER_VERSION
            with self.store.connect() as conn:
                stale = conn.execute("SELECT 1 FROM entries WHERE parsed != ? LIMIT 1", (version,)).fetchone()
                ready = self._grouped(conn) and stale is None
            if not ready:
                with self.store.write() as conn:
                    rows = conn.execute(
                        "SELECT id, url, title, title_verified FROM entries WHERE parsed != ?", (version,)
                    ).fetchall()
                    columns = ", ".join(f"{name}=?" for name in _GAME_FIELDS)
                    conn.executemany(
                        f"UPDATE entries SET {columns} WHERE id=?",
                        [(*_game_columns(r["title"], r["url"], bool(r["title_verified"])).values(), r["id"])
                         for r in rows],
                    )
                    conn.execute("CREATE INDEX IF NOT EXISTS entries_game ON entries (game_key)")
                    self._regroup(conn, None)
                    self.store.set_meta(conn, "games_parser", _grouping_stamp())
            self._games_ready = True

    def _regroup(self, conn, keys) -> None:
        """Recompute the games rows of `keys` (None: every key) from their pages; artwork is kept."""
        select = "SELECT id, url, game_key, game_title, title_verified, lastmod, version, build, grp, label FROM entries"
        if keys is None:
            rows = conn.execute(select).fetchall()
        else:
            keys = sorted(set(keys))
            rows = []
            for start in range(0, len(keys), _CHUNK):
                part = keys[start:start + _CHUNK]
                rows += conn.execute(f"{select} WHERE game_key IN ({','.join('?' * len(part))})", part).fetchall()
        groups: dict[str, list] = {}
        for row in rows:
            groups.setdefault(row["game_key"], []).append(row)
        batches, clock = _order_evidence(conn)
        values = []
        ranks: list[tuple[str, str]] = []
        for key, items in groups.items():
            rank = _rank_keys(items, batches, clock)
            ranks.extend((value, entry) for entry, value in rank.items())
            latest = max(items, key=lambda r: rank[r["id"]])
            verified = [r for r in items if r["title_verified"]]
            title = max(verified, key=lambda r: rank[r["id"]])["game_title"] if verified else latest["game_title"]
            values.append((key, title, _search_key(title, key), latest["id"], latest["label"], latest["lastmod"],
                           len(items)))
        conn.executemany(
            "INSERT INTO games (key, title, search, latest_entry, latest_label, lastmod, versions) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
            "title=CASE WHEN games.art_name != '' THEN games.art_name ELSE excluded.title END, "
            "search=excluded.search || CASE WHEN games.art_name != '' THEN ' ' || lower(games.art_name) "
            "ELSE '' END, latest_entry=excluded.latest_entry, latest_label=excluded.latest_label, "
            "lastmod=excluded.lastmod, versions=excluded.versions",
            values,
        )
        conn.executemany("UPDATE entries SET rank_key=? WHERE id=?", ranks)
        if keys is None:
            conn.execute("DELETE FROM games WHERE key NOT IN (SELECT game_key FROM entries)")
        else:
            conn.executemany("DELETE FROM games WHERE key=?", [(k,) for k in keys if k not in groups])

    def _reparse(self, entry_id: str) -> None:
        """Re-parse one page after its real heading was read; its old and new games are regrouped."""
        with self.store.write() as conn:
            row = conn.execute(
                "SELECT id, url, title, title_verified, game_key FROM entries WHERE id=?", (entry_id,)
            ).fetchone()
            if row is None:
                return
            game = _game_columns(row["title"], row["url"], bool(row["title_verified"]))
            columns = ", ".join(f"{name}=?" for name in game)
            conn.execute(f"UPDATE entries SET {columns} WHERE id=?", [*game.values(), entry_id])
            if self._grouped(conn):
                self._regroup(conn, {row["game_key"], game["game_key"]} - {""})

    @staticmethod
    def _check_key(key) -> str:
        if not isinstance(key, str) or not key or len(key) > MAX_KEY_CHARS or catalog_titles.game_key(key) != key:
            raise GameDockError("Juego no encontrado en el catálogo")
        return key

    def _update_items(self, records) -> list[dict]:
        """Library records whose catalog game has a page newer than the installed one (contract shape)."""
        wanted = [
            r for r in (records or [])
            if isinstance(r, dict) and isinstance(r.get("source_key"), str) and r.get("source_key")
            and isinstance(r.get("source_entry_id"), str) and r.get("source_entry_id")
        ]
        if not wanted:
            return []
        self._ensure_games()
        keys = sorted({r["source_key"] for r in wanted})
        with self.store.connect() as conn:
            games = {}
            for start in range(0, len(keys), _CHUNK):
                part = keys[start:start + _CHUNK]
                for row in conn.execute(
                    f"SELECT key, title, latest_entry FROM games WHERE key IN ({','.join('?' * len(part))})", part
                ):
                    games[row["key"]] = row
            ids = sorted({g["latest_entry"] for g in games.values()} | {r["source_entry_id"] for r in wanted})
            pages = {}
            for start in range(0, len(ids), _CHUNK):
                part = ids[start:start + _CHUNK]
                for row in conn.execute(
                    f"SELECT id, lastmod, version, build, label, rank_key FROM entries "
                    f"WHERE id IN ({','.join('?' * len(part))})",
                    part,
                ):
                    pages[row["id"]] = row
        items = []
        for record in wanted:
            game = games.get(record["source_key"])
            if game is None:
                continue
            latest = pages.get(game["latest_entry"])
            installed = pages.get(record["source_entry_id"])
            if latest is None or installed is None or latest["id"] == installed["id"]:
                continue
            if not _newer(latest, installed):  # a re-dated same or older release is never an update
                continue
            items.append({
                "game_id": str(record.get("id") or ""),
                "name": str(record.get("name") or game["title"]),
                "key": game["key"],
                "entry_id": latest["id"],
                "current_label": str(record.get("installed_label") or installed["label"]
                                     or _iso_date(installed["lastmod"])),
                "new_label": latest["label"] or _iso_date(latest["lastmod"]),
            })
        return items

    def _library_state(self) -> dict[str, tuple[str, bool]]:
        """key -> (installed library game id, update available) from the records given to set_library."""
        library = self._library
        updates = {item["key"] for item in self._update_items(library)}
        state: dict[str, tuple[str, bool]] = {}
        for record in library:
            key = record.get("source_key")
            if isinstance(key, str) and key and key not in state:
                state[key] = (str(record.get("id") or ""), key in updates)
        return state

    _CARD_SELECT = (
        "SELECT g.*, (SELECT e.cover_path FROM entries e WHERE e.game_key = g.key AND e.cover_path != '' "
        "ORDER BY e.lastmod DESC LIMIT 1) AS page_cover FROM games g"
    )
    # #19: a game's Steam facets (its art app, else its match; see classify)
    _FACET_FROM = (
        " FROM games g LEFT JOIN steam_matches sm ON sm.key = g.key AND sm.appid != ''"
        " LEFT JOIN steam_facets sf ON sf.appid = COALESCE(NULLIF(g.art_appid, ''), sm.appid)"
    )
    _FACET_CARD_SELECT = (
        "SELECT g.*, (SELECT e.cover_path FROM entries e WHERE e.game_key = g.key AND e.cover_path != '' "
        "ORDER BY e.lastmod DESC LIMIT 1) AS page_cover, sf.appid AS f_appid, sf.tags AS f_tags,"
        " sf.developer AS f_developer, sf.developers AS f_developers, sf.released AS f_released,"
        " sf.score AS f_score, sf.percent AS f_percent, sf.reviews AS f_reviews" + _FACET_FROM
    )
    _ORDERS = {
        "recent": "g.lastmod DESC, g.key",
        "az": "g.title COLLATE NOCASE, g.key",
        # unknown values last, then the title
        "newest": "COALESCE(sf.released, 0) = 0, sf.released DESC, g.title COLLATE NOCASE, g.key",
        "oldest": "COALESCE(sf.released, 0) = 0, sf.released, g.title COLLATE NOCASE, g.key",
        "rating": "COALESCE(sf.reviews, 0) = 0, sf.score DESC, sf.reviews DESC, g.title COLLATE NOCASE, g.key",
        "developer": "COALESCE(sf.developer, '') = '', sf.developer COLLATE NOCASE, g.title COLLATE NOCASE, g.key",
    }

    def _card(self, row, state: dict, facets: bool = False) -> dict:
        cover = owned_art(self.root, row["cover_path"]) or owned_art(self.root, row["page_cover"] or "")
        installed, update = state.get(row["key"], ("", False))
        card = {
            "key": row["key"],
            "title": row["title"],
            "latest_label": row["latest_label"],
            "latest_date": _iso_date(row["lastmod"]),
            "versions": row["versions"],
            "cover_path": cover,
            "art_state": "cached" if cover else ("missing" if row["art_state"] == "missing" else "unknown"),
            "installed_game_id": installed,
            "update_available": update,
        }
        if facets:  # #19: the values the release, rating and developer sorts order by
            reviews, score = row["f_reviews"] or 0, row["f_score"] or 0
            card.update(year=_year(row["f_released"]), developer=row["f_developer"] or "",
                        rating={"score": score, "percent": row["f_percent"] or 0, "reviews": reviews}
                        if reviews or score else None)
        return card

    def _game_where(self, query: str, filter: str, state: dict) -> tuple[list[str], list] | None:
        """WHERE clauses for the search words and the library filter; None when the filter leaves nothing."""
        words = str(query).casefold().split()
        clauses = ["g.search LIKE ? ESCAPE '\\'"] * len(words)
        args: list = [_like(w) for w in words]
        if filter != "all":
            keys = [k for k, (_gid, update) in state.items() if filter == "installed" or update]
            if not keys:
                return None
            clauses.append(f"g.key IN ({','.join('?' * len(keys))})")
            args += keys
        return clauses, args

    @staticmethod
    def _check_facets(genre, decade, tags) -> tuple[str, str, list[str]]:
        genre, decade = str(genre or ""), str(decade or "")
        if genre not in ("", "none", *GENRES):
            raise GameDockError(f"Género no válido: {genre}")
        if decade not in ("", "none") and not (decade.isdigit() and len(decade) == 4 and int(decade) % 10 == 0):
            raise GameDockError(f"Década no válida: {decade}")
        if isinstance(tags, str) or not isinstance(tags, (list, tuple, set, frozenset)):
            raise GameDockError("Etiquetas no válidas")
        chosen = list(dict.fromkeys(str(t) for t in tags))
        if len(chosen) > FILTER_TAGS or not all(t.isdigit() and len(t) <= 10 for t in chosen):
            raise GameDockError("Etiquetas no válidas")
        return genre, decade, chosen

    @staticmethod
    def _facet_where(genre: str, decade: str, tags: list[str]) -> tuple[list[str], list]:
        clauses: list[str] = []
        args: list = []
        if genre == "none":
            clauses.append("NOT (" + " OR ".join(["COALESCE(sf.tags, '') LIKE ?"] * len(GENRES)) + ")")
            args += [f"%,{g},%" for g in GENRES]
        elif genre:
            clauses.append("sf.tags LIKE ?")
            args.append(f"%,{genre},%")
        if decade == "none":
            clauses.append("COALESCE(sf.released, 0) = 0")
        elif decade:
            clauses.append("sf.released >= ? AND sf.released < ?")
            args += list(_decade_bounds(decade))
        for tag in tags:
            clauses.append("sf.tags LIKE ?")
            args.append(f"%,{tag},%")
        return clauses, args

    def search_games(self, query: str = "", *, sort: str = "recent", offset: int = 0,
                     limit: int = 60, filter: str = "all", genre: str = "", decade: str = "",
                     tags=()) -> dict:
        """Catalog games for a search, filter and sort (contract "Catalog games"). #19: ``genre`` is a tag id
        of GENRES or "none" (Sin clasificar: no menu genre), ``decade`` "1990", "2020"... or "none" (no year),
        ``tags`` tag ids a game must all carry; sorts "newest"/"oldest" (first release), "rating" (review
        score, then count) and "developer" (A-Z, then title) list games without that value last."""
        if sort not in SORTS:
            raise GameDockError(f"Orden no válido: {sort}")
        if filter not in FILTERS:
            raise GameDockError(f"Filtro no válido: {filter}")
        genre, decade, tags = self._check_facets(genre, decade, tags)
        limit = max(1, min(int(limit), MAX_GAME_LIMIT))
        offset = max(0, int(offset))
        self._ensure_games()
        state = self._library_state()
        where_args = self._game_where(query, filter, state)
        if where_args is None:
            return {"total": 0, "items": []}
        clauses, args = where_args
        facet_clauses, facet_args = self._facet_where(genre, decade, tags)
        where = " AND ".join(clauses + facet_clauses) or "1"
        args = args + facet_args
        with self.store.connect() as conn:
            source = self._FACET_FROM if facet_clauses else " FROM games g"
            total = conn.execute(f"SELECT COUNT(*){source} WHERE {where}", args).fetchone()[0]
            rows = conn.execute(
                f"{self._FACET_CARD_SELECT} WHERE {where} ORDER BY {self._ORDERS[sort]} LIMIT ? OFFSET ?",
                [*args, limit, offset]).fetchall()
        shown = sort in FACET_SORTS
        return {"total": total, "items": [self._card(r, state, shown) for r in rows]}

    def _tag_names(self) -> dict[str, tuple[str, str]]:
        """{tagid: (Spanish, English)}: the store's names once a pass stored them, GENRE_NAMES before."""
        names = dict(GENRE_NAMES)
        try:
            spanish = json.loads(self.store.meta("steam_tags_es") or "{}")
            english = json.loads(self.store.meta("steam_tags_en") or "{}")
        except ValueError:
            return names
        if isinstance(spanish, dict) and isinstance(english, dict):
            for tag in set(spanish) | set(english):
                es, en = str(spanish.get(tag) or english.get(tag) or ""), str(english.get(tag) or spanish.get(tag) or "")
                if es and en:
                    names[tag] = (es, en)
        return names

    def facets(self, query: str = "", *, filter: str = "all", genre: str = "", decade: str = "",
               tags=()) -> dict:
        """Per-entry counts of the «Género», «Año» and «Etiquetas» choices for a search (local only).

        Each choice's counts follow the search, the library filter and the OTHER choices (a decade chosen
        narrows the genre counts, not the decade ones); tag counts follow every choice, the chosen tags
        included, so each says how many games stay when it is added. Returns {"total", "genres": [{"id",
        "es", "en", "count"}] most games first, "decades": [{"id", "count"}] newest first, "tags": [{"id", "es",
        "en", "count"}] most games first, "unclassified": {"genre", "decade"} (Sin clasificar: no menu genre;
        no year), "any": {"genre", "decade"} («Todos»)}. Entries without games are left out.
        """
        if filter not in FILTERS:
            raise GameDockError(f"Filtro no válido: {filter}")
        genre, decade, chosen = self._check_facets(genre, decade, tags)
        self._ensure_games()
        empty = {"total": 0, "genres": [], "decades": [], "tags": [], "unclassified": {"genre": 0, "decade": 0},
                 "any": {"genre": 0, "decade": 0}}
        where_args = self._game_where(query, filter, self._library_state())
        if where_args is None:
            return empty
        clauses, args = where_args
        with self.store.connect() as conn:
            rows = conn.execute(f"SELECT sf.tags, sf.released{self._FACET_FROM} WHERE {' AND '.join(clauses) or '1'}",
                                args).fetchall()
        menu = set(GENRES)
        wanted = set(chosen)
        genre_counts: dict[str, int] = {}
        decade_counts: dict[str, int] = {}
        tag_counts: dict[str, int] = {}
        loose = {"genre": 0, "decade": 0}
        every = {"genre": 0, "decade": 0}  # «Todos»: the games each choice offers before it is made
        total = 0
        for row in rows:
            ids = _tag_ids(row["tags"])
            have = set(ids)
            year = _year(row["released"])
            own_decade = str(year // 10 * 10) if year else "none"
            genres = [t for t in ids if t in menu]
            in_genre = not genre or (genre == "none" and not genres) or genre in have
            in_decade = not decade or decade == own_decade
            in_tags = wanted <= have
            if in_decade and in_tags:
                every["genre"] += 1
                for tag in genres:
                    genre_counts[tag] = genre_counts.get(tag, 0) + 1
                loose["genre"] += not genres
            if in_genre and in_tags:
                every["decade"] += 1
                if year:
                    decade_counts[own_decade] = decade_counts.get(own_decade, 0) + 1
                else:
                    loose["decade"] += 1
            if in_genre and in_decade and in_tags:
                total += 1
                for tag in ids:
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1
        names = self._tag_names()
        order = {g: i for i, g in enumerate(GENRES)}

        def entry(tag: str, count: int) -> dict:
            es, en = names.get(tag, ("", ""))
            return {"id": tag, "es": es, "en": en, "count": count}

        return {
            "total": total,
            "genres": sorted((entry(g, n) for g, n in genre_counts.items()), key=lambda e: (-e["count"], order[e["id"]])),
            "decades": [{"id": d, "count": decade_counts[d]} for d in sorted(decade_counts, reverse=True)],
            "tags": sorted((entry(t, n) for t, n in tag_counts.items() if t in names or t in wanted),
                           key=lambda e: (-e["count"], e["es"].casefold())),
            "unclassified": loose,
            "any": every,
        }

    def _version(self, row) -> dict:
        links = [
            _version_link(link) for link in _json_list_of_dicts(row["links"])
            if isinstance(link.get("url"), str)
        ]
        return {
            "entry_id": row["id"],
            "url": row["url"],
            "label": row["label"],
            "version": row["version"],
            "edition": row["edition"],
            "group": row["grp"],
            "date": _iso_date(row["lastmod"]),
            "details_loaded": bool(row["details_loaded"]),
            "links": links,
            "recommended_link": _recommended(links),
        }

    def get_game(self, key: str) -> dict:
        """One game with every version (newest first) and its cached artwork. Local only: no network."""
        key = self._check_key(key)
        self._ensure_games()
        with self.store.connect() as conn:
            game = conn.execute(f"{self._FACET_CARD_SELECT} WHERE g.key=?", (key,)).fetchone()
            if game is None:
                raise GameDockError("Juego no encontrado en el catálogo")
            pages = conn.execute(
                "SELECT * FROM entries WHERE game_key=? ORDER BY rank_key DESC, id DESC", (key,)
            ).fetchall()
        page = self._card(game, self._library_state(), facets=True)
        description = game["description"] or next((p["description"] for p in pages if p["description"]), "")
        shots = [s for s in (owned_art(self.root, r) for r in _json_strings(game["screenshot_paths"])) if s]
        if not shots:
            for row in pages:
                shots = [s for s in (owned_art(self.root, r) for r in _json_strings(row["screenshot_paths"])) if s]
                if shots:
                    break
        names = self._tag_names()
        page.update({
            "description": description,
            "hero_path": owned_art(self.root, game["hero_path"]),
            "logo_path": owned_art(self.root, game["logo_path"]),
            "screenshot_paths": shots,
            "art_appid": game["art_appid"],
            "genres": _json_strings(game["genres"]),
            "release_date": game["release_date"],
            "versions": [self._version(row) for row in pages],
            "mark": self._mark(key),
            # #19: from the stored facets, so the page shows them before its details are read
            "genre_tags": [{"id": t, "es": names[t][0], "en": names[t][1]}
                           for t in _tag_ids(game["f_tags"]) if t in GENRE_NAMES],
            "developers": _json_strings(game["f_developers"] or "[]"),
        })
        return page

    def game_details(self, key: str, entry_id: str | None = None, *, cancel=None) -> dict:
        """Load one version's page (links, media, real heading) through details(); nothing is downloaded.

        `entry_id` None loads the latest version. Returns the game page; when the real heading moves the
        page to another game, the page of the game that now holds it is returned.
        """
        game = self.get_game(key)
        versions = game["versions"]
        target = entry_id if entry_id is not None else (versions[0]["entry_id"] if versions else "")
        if target not in {v["entry_id"] for v in versions}:
            raise GameDockError("La versión no pertenece a este juego")
        if cancel is not None and cancel.is_set():
            raise GameDockError("Cancelado")
        self.details(target, cancel)
        with self.store.connect() as conn:
            row = conn.execute("SELECT game_key FROM entries WHERE id=?", (target,)).fetchone()
        return self.get_game(row["game_key"] if row is not None else key)

    def recommend_version(self, key: str, *, cancel=None) -> dict:
        """The version "Recomendada" marks: the newest one whose links include an automatic one.

        Versions are checked newest first. A version whose page was never read is loaded through
        details() (the newest one always, at most RECOMMEND_PAGES older ones per call); cached pages
        cost no read. The walk stops at the first automatic version, or at the first unread page
        once the bound is spent. Nothing is downloaded. Returns {"key", "entry_id", "link",
        "checked", "loaded", "page"}: ``entry_id``/``link`` are "" when no checked version installs
        by itself, ``checked`` counts versions examined, ``loaded`` pages read, ``page`` the game page.
        """
        key = self._check_key(key)
        seen: set[str] = set()
        read: set[str] = set()
        checked = beyond = 0
        while True:
            page = self.get_game(key)
            version = next((v for v in page["versions"] if v["entry_id"] not in seen), None)
            if version is None:
                break
            entry = version["entry_id"]
            if not version["details_loaded"] and entry not in read:
                newest = not seen
                if not newest and beyond >= RECOMMEND_PAGES:
                    break  # the bound is spent; this and older versions stay unread
                if cancel is not None and cancel.is_set():
                    raise GameDockError("Cancelado")
                self.details(entry, cancel)
                read.add(entry)
                beyond += 0 if newest else 1
                with self.store.connect() as conn:
                    row = conn.execute("SELECT game_key FROM entries WHERE id=?", (entry,)).fetchone()
                if row is None or row["game_key"] != key:
                    seen.add(entry)  # its real heading moved it to another game
                continue  # re-read the game: its versions now carry this page's links
            seen.add(entry)
            checked += 1
            if any(link.get("kind") == "auto" for link in version["links"]):
                return {"key": key, "entry_id": entry, "link": version["recommended_link"],
                        "checked": checked, "loaded": len(read), "page": page}
        return {"key": key, "entry_id": "", "link": "", "checked": checked, "loaded": len(read),
                "page": self.get_game(key)}

    # ---- artwork for games (Steam store, then the page's own image) ---------------------------

    def _steam_match(self, title: str, cancel, edition: str = "") -> dict | None:
        """{"id", "name"} of the store item for this title, cached: found forever, not found for a week.

        Transient failures (network, Steam cooldown) raise GameDockError and are not cached.
        """
        key = catalog_titles.game_key(title)
        if not key:
            return None
        with self.store.connect() as conn:
            row = conn.execute("SELECT appid, name, tried FROM steam_matches WHERE key=?", (key,)).fetchone()
        if row is not None:
            if row["appid"]:
                return {"id": row["appid"], "name": row["name"]}
            if time.time() - row["tried"] < NEGATIVE_SECONDS:
                return None
        try:
            found = steam_store.match(self.steam.search(title, cancel), title, edition)
        except Cancelled as exc:
            raise catalog_media.ArtworkCancelled("Cancelado") from exc
        with self.store.write() as conn:
            conn.execute(
                "INSERT INTO steam_matches (key, appid, name, tried) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE"
                " SET appid=excluded.appid, name=excluded.name, tried=excluded.tried",
                (key, found["id"] if found else "", found["name"] if found else "", time.time()),
            )
        return found

    def _steam_stem(self, appid: str, stem: str) -> str:
        """The cached art/steam-<appid>/<stem>.(jpg|png) relative path, or ''."""
        for ext in ("jpg", "png"):
            relative = f"art/steam-{appid}/{stem}.{ext}"
            if owned_art(self.root, relative):
                return relative
        return ""

    def _steam_images(self, appid: str, wanted: dict, cancel, on_stored=None) -> dict[str, str]:
        """Cache Steam images under art/steam-<appid>/ (stem -> sources); stem -> relative path.

        A source is a CDN file name (tried on every CDN) or a full Steam image URL. Already cached files
        are reused without a request. Sources every CDN refuses (403/404) or that fail validation are not
        asked for again for a week; a network failure or a cooldown for RETRY_SECONDS. Several stems are
        fetched at once; `on_stored(stem, relative)` runs as each new file is published.
        """
        appid = steam_store.valid_appid(appid)
        out: dict[str, str] = {}
        now = time.time()
        with self.store.connect() as conn:
            tried = {r["stem"]: (r["state"], r["tried"]) for r in conn.execute(
                "SELECT stem, state, tried FROM steam_images WHERE appid=?", (appid,))}
        jobs: list[tuple[str, list[str], str]] = []
        for stem, sources in wanted.items():
            sources = [sources] if isinstance(sources, str) else list(sources)
            cached = self._steam_stem(appid, stem)
            if cached:
                out[stem] = cached
                continue
            mark = stem if all("://" not in src for src in sources) else f"{stem}-url"
            state, when = tried.get(mark, ("", 0.0))
            wait = NEGATIVE_SECONDS if state == "missing" else catalog_media.RETRY_SECONDS
            if when and now - when < wait:
                continue
            jobs.append((stem, sources, mark))

        def fetch(job: tuple[str, list[str], str]) -> tuple[str, str, tuple | None]:
            stem, sources, mark = job
            self._art_check(cancel)
            try:
                data = self.steam.image(appid, sources, cancel)
            except Cancelled as exc:
                raise catalog_media.ArtworkCancelled("Cancelado") from exc
            except GameDockError:
                self._art_check(cancel)
                return stem, "", (appid, mark, "failed", now)
            if data is None:
                return stem, "", (appid, mark, "missing", now)
            try:
                image, kind = catalog_media.decode_bounded(data)
                encoded, ext = catalog_media.encode(image, kind)
                relative = catalog_media.store(self.root, f"steam-{appid}", stem, encoded, ext)
            except (GameDockError, OSError):
                return stem, "", (appid, mark, "missing", now)
            if on_stored is not None:
                on_stored(stem, relative)
            return stem, relative, None

        marks: list[tuple] = []
        for stem, relative, failed in _parallel(fetch, jobs):  # screenshots arrive together, not in turn
            if relative:
                out[stem] = relative
            if failed:
                marks.append(failed)
        if marks:
            with self.store.write() as conn:
                conn.executemany(
                    "INSERT INTO steam_images (appid, stem, state, tried) VALUES (?, ?, ?, ?) ON CONFLICT(appid, stem)"
                    " DO UPDATE SET state=excluded.state, tried=excluded.tried", marks)
        return out

    def _appdetails(self, appid: str, cancel) -> dict | None:
        """Steam appdetails, or None on a transient failure (only cancellation raises)."""
        try:
            return self.steam.appdetails(appid, cancel)
        except Cancelled as exc:
            raise catalog_media.ArtworkCancelled("Cancelado") from exc
        except GameDockError:
            self._art_check(cancel)
            return None

    def _tried_recently(self, appid: str, mark: str) -> bool:
        with self.store.connect() as conn:
            row = conn.execute("SELECT state, tried FROM steam_images WHERE appid=? AND stem=?", (appid, mark)).fetchone()
        if row is None:
            return False
        wait = NEGATIVE_SECONDS if row["state"] == "missing" else catalog_media.RETRY_SECONDS
        return time.time() - row["tried"] < wait

    def _assets_row(self, appid: str) -> dict | None:
        with self.store.connect() as conn:
            row = conn.execute("SELECT cover, hero, header, tried FROM steam_assets WHERE appid=?", (appid,)).fetchone()
        if row is None or time.time() - row["tried"] >= NEGATIVE_SECONDS:
            return None
        return {"cover": row["cover"], "hero": row["hero"], "header": row["header"]}

    def _steam_assets(self, appid: str, cancel) -> dict:
        """{"cover", "hero", "header"} image URLs the store names for this app ('' each when none or unknown).

        One GetItems request answers this app and every other app whose plain cover file is known to be
        missing (the ones that need the store's hashed paths), at most MAX_ITEMS. Answers are kept a week;
        a refused request (4xx) too, a transient failure for RETRY_SECONDS. Only cancellation raises.
        """
        empty = {"cover": "", "hero": "", "header": ""}
        cached = self._assets_row(appid)
        if cached is not None:
            return cached
        ask = getattr(self.steam, "items", None)
        if ask is None:
            return empty
        while not self._assets_lock.acquire(timeout=0.1):  # one batch at a time; the others read its answer
            self._art_check(cancel)
        try:
            cached = self._assets_row(appid)
            if cached is not None:
                return cached
            now = time.time()
            with self.store.connect() as conn:
                others = [r["appid"] for r in conn.execute(
                    "SELECT DISTINCT i.appid FROM steam_images i WHERE i.stem='cover' AND i.state='missing'"
                    " AND i.appid != ? AND NOT EXISTS (SELECT 1 FROM steam_assets a WHERE a.appid = i.appid"
                    " AND a.tried > ?) ORDER BY i.tried DESC LIMIT ?",
                    (appid, now - NEGATIVE_SECONDS, steam_store.MAX_ITEMS - 1))]
            batch = [appid] + [a for a in others if a.isdigit()]
            self._art_check(cancel)
            try:
                found = ask(batch, cancel)
                stamp = now
            except Cancelled as exc:
                raise catalog_media.ArtworkCancelled("Cancelado") from exc
            except catalog_http.HTTPStatusError:
                self._art_check(cancel)
                found, stamp = {}, now  # refused: not asked again for a week
            except GameDockError:
                self._art_check(cancel)
                found, batch = {}, [appid]
                stamp = now - NEGATIVE_SECONDS + catalog_media.RETRY_SECONDS  # transient: retry soon
            rows = [(a, *(str((found.get(a) or {}).get(k) or "") for k in ("cover", "hero", "header")), stamp)
                    for a in batch]
            with self.store.write() as conn:
                conn.executemany(
                    "INSERT INTO steam_assets (appid, cover, hero, header, tried) VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT(appid) DO UPDATE SET cover=excluded.cover, hero=excluded.hero,"
                    " header=excluded.header, tried=excluded.tried", rows)
            return {**empty, **{k: v for k, v in (found.get(appid) or {}).items() if k in empty}}
        finally:
            self._assets_lock.release()

    def _portrait(self, relative: str) -> bool:
        aspect = catalog_media.aspect(self.root / relative) if relative else None
        return aspect is not None and aspect <= catalog_media.LANDSCAPE

    def _steam_portrait(self, appid: str, cancel) -> str:
        """The cached 2:3 cover of a Steam app (relative path), fetched when needed; '' when it has none.

        The plain ``library_600x900.jpg`` first (one CDN request, older apps), then the hashed library
        capsule the store's item API names (newer apps keep their art only there).
        """
        stored = self._steam_stem(appid, "portrait")
        if stored:
            return stored
        plain = self._steam_images(appid, {"cover": steam_store.PORTRAIT}, cancel).get("cover", "")
        if plain and self._portrait(plain):
            return plain
        url = self._steam_assets(appid, cancel).get("cover", "")
        return self._steam_images(appid, {"portrait": [url]}, cancel).get("portrait", "") if url else ""

    def _steam_header(self, appid: str, header_url: str, cancel) -> str:
        """The landscape store header (relative path) for an app without a 2:3 cover, or ''."""
        legacy = self._steam_stem(appid, "cover")  # an older build stored the header as the cover
        if legacy:
            return legacy
        assets = self._steam_assets(appid, cancel)
        if any(assets.values()):  # the store named the app's art: its header URL is the right one
            url = assets.get("header", "")
            return self._steam_images(appid, {"header": [url]}, cancel).get("header", "") if url else ""
        plain = self._steam_images(appid, {"header": steam_store.HEADER}, cancel).get("header", "")
        if plain:
            return plain
        if not header_url and not self._tried_recently(appid, "header-url"):
            meta = self._appdetails(appid, cancel)  # without the item API only appdetails names it
            header_url = (meta or {}).get("header_image", "")
            if meta is not None and not header_url:
                with self.store.write() as conn:
                    conn.execute(
                        "INSERT INTO steam_images (appid, stem, state, tried) VALUES (?, 'header-url', 'missing', ?)"
                        " ON CONFLICT(appid, stem) DO UPDATE SET state=excluded.state, tried=excluded.tried",
                        (appid, time.time()))
        if not header_url:
            return ""
        return self._steam_images(appid, {"header": [header_url]}, cancel).get("header", "")

    def _steam_hero(self, appid: str, cancel) -> dict[str, str]:
        """{"hero", "logo"} cached relative paths: plain names first, the store's hashed hero after."""
        paths = self._steam_images(appid, {"hero": steam_store.HERO, "logo": steam_store.LOGO}, cancel)
        if "hero" not in paths:
            url = self._steam_assets(appid, cancel).get("hero", "")
            if url:
                paths.update(self._steam_images(appid, {"hero": [url]}, cancel))
        return paths

    def steam_art(self, appid: str, *, cover: bool = True, hero: bool = False, cancel=None) -> dict:
        """Absolute cached paths {"cover_path", "hero_path", "logo_path"} for a Steam app (library records).

        The cover is the 2:3 one when Steam has it, else the landscape header. Missing art is '' (never
        an error); only cancellation raises.
        """
        appid = steam_store.valid_appid(appid)
        self._art_check(cancel)
        with self._art_lock(f"steam-{appid}", cancel):
            tasks = []
            if cover:
                tasks.append(lambda: {"cover": self._steam_portrait(appid, cancel)
                                      or self._steam_header(appid, "", cancel)})
            if hero:
                tasks.append(lambda: self._steam_hero(appid, cancel))
            paths: dict[str, str] = {}
            for part in _parallel(lambda task: task(), tasks):
                paths.update(part)
        return {f"{stem}_path": owned_art(self.root, paths.get(stem, "")) for stem in ("cover", "hero", "logo")}

    def steam_appid_for(self, title: str, *, cancel=None) -> str:
        """The Steam app id matched for a free title ('' when none or Steam is unreachable)."""
        self._art_check(cancel)
        name = catalog_titles.parse_title(title)["game"] or title
        try:
            found = self._steam_match(name, cancel)
        except catalog_media.ArtworkCancelled:
            raise
        except GameDockError:
            self._art_check(cancel)
            return ""
        return found["id"] if found else ""

    def _set_game(self, key: str, **fields) -> None:
        columns = ", ".join(f"{name}=?" for name in fields)
        with self.store.write() as conn:
            conn.execute(f"UPDATE games SET {columns} WHERE key=?", [*fields.values(), key])

    def game_art(self, key: str, *, hero: bool = False, screenshots: bool = False,
                 cancel=None) -> dict:
        """The game page with cached artwork: Steam (matched by title) first, then the page's own image.

        `hero` also caches the hero, the logo and the Spanish description, genres and release date;
        `screenshots` caches up to six screenshot thumbnails. Never raises for missing art (empty paths,
        `art_state="missing"` once Steam had no match and the page no image); only cancellation raises.
        """
        key = self._check_key(key)
        self._art_check(cancel)
        self._ensure_games()
        if not (hero or screenshots):  # a card: it leaves store tokens for an open page
            with steam_store.background():
                return self._game_art(key, hero=hero, screenshots=screenshots, cancel=cancel)
        return self._game_art(key, hero=hero, screenshots=screenshots, cancel=cancel)

    def _game_art(self, key: str, *, hero: bool, screenshots: bool, cancel) -> dict:
        with self._art_lock(f"game:{key}", cancel):
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM games WHERE key=?", (key,)).fetchone()
            if row is None:
                raise GameDockError("Juego no encontrado en el catálogo")
            now = time.time()
            appid = row["art_appid"]
            waiting = (row["art_state"] == "missing" and now - row["art_tried"] < NEGATIVE_SECONDS) or (
                row["art_state"] == "unknown" and now - row["art_tried"] < catalog_media.RETRY_SECONDS)
            if not appid and not waiting:
                try:
                    found = self._steam_match(row["title"], cancel)
                except catalog_media.ArtworkCancelled:
                    raise
                except GameDockError:  # network or Steam cooldown: try again later, keep what exists
                    self._art_check(cancel)
                    self._set_game(key, art_tried=now)
                else:
                    if found:
                        appid = found["id"]
                        fields = {"art_appid": appid, "art_state": "matched", "art_tried": 0.0}
                        if catalog_titles.game_key(found["name"]) == key:  # same game, better spelling
                            fields.update(art_name=found["name"], title=found["name"],
                                          search=_search_key(found["name"], key, row["title"]))
                        self._set_game(key, **fields)
                    else:
                        self._set_game(key, art_state="missing", art_tried=now)
            if appid:
                self._game_steam_art(key, appid, row, hero=hero, screenshots=screenshots, cancel=cancel)
            if not self.get_game(key)["cover_path"]:  # no Steam cover: the page's own image
                try:
                    self.artwork(row["latest_entry"], screenshots=screenshots, cancel=cancel)
                except catalog_media.ArtworkCancelled:
                    raise
                except GameDockError:
                    self._art_check(cancel)
            return self.get_game(key)

    def _game_steam_art(self, key: str, appid: str, row, *, hero: bool, screenshots: bool, cancel) -> None:
        """Cover, hero + logo and appdetails + screenshots of a matched game, the three chains at once.

        Each piece is stored as soon as it is cached (a screenshot as soon as it arrives), so a reader
        of get_game() sees the page fill in while one slow image is still on its way.
        """

        def cover() -> None:
            path = self._steam_portrait(appid, cancel) or self._steam_header(appid, row["header_url"], cancel)
            if path:
                self._set_game(key, cover_path=path)

        def banner() -> None:
            paths = self._steam_hero(appid, cancel)
            fields = {f"{stem}_path": paths[stem] for stem in ("hero", "logo") if stem in paths}
            if fields:
                self._set_game(key, **fields)

        def meta() -> None:
            shot_urls = _json_strings(row["shot_urls"])
            if not row["meta_loaded"]:
                details = self._appdetails(appid, cancel)
                if details is not None:
                    shot_urls = details.get("screenshots", [])
                    self._set_game(key, description=details.get("description", ""),
                                   genres=json.dumps(details.get("genres", [])),
                                   release_date=details.get("release_date", ""), shot_urls=json.dumps(shot_urls),
                                   header_url=details.get("header_image", ""), meta_loaded=1)
            if not (screenshots and shot_urls):
                return
            wanted = {f"shot{i}": url for i, url in enumerate(shot_urls[:steam_store.MAX_SCREENSHOTS], 1)}
            have: dict[str, str] = {}
            lock = threading.Lock()

            def publish(stem: str, relative: str) -> None:
                with lock:
                    have[stem] = relative
                    shown = [have[s] for s in wanted if s in have]
                    self._set_game(key, screenshot_paths=json.dumps(shown))

            shots = self._steam_images(appid, wanted, cancel, on_stored=publish)
            if shots:  # the complete list, cached ones included, in Steam's order
                self._set_game(key, screenshot_paths=json.dumps([shots[s] for s in wanted if s in shots]))

        tasks = [cover] + ([banner] if hero else []) + ([meta] if hero or screenshots else [])
        _parallel(lambda task: task(), tasks)

    def game_screenshot(self, key: str, index: int, *, cancel=None) -> str:
        """Absolute path of the full-size (1920x1080, cached at most 1600 wide) copy of the page's
        screenshot ``index`` (0-based, as in ``get_game()["screenshot_paths"]``), fetched on first ask.

        Only Steam screenshots have one; '' otherwise or when Steam does not serve it. Only
        cancellation raises.
        """
        key = self._check_key(key)
        self._art_check(cancel)
        with self.store.connect() as conn:
            row = conn.execute("SELECT art_appid, shot_urls, screenshot_paths FROM games WHERE key=?",
                               (key,)).fetchone()
        if row is None:
            raise GameDockError("Juego no encontrado en el catálogo")
        shown = _json_strings(row["screenshot_paths"])
        urls = _json_strings(row["shot_urls"])
        if not row["art_appid"] or not isinstance(index, int) or not 0 <= index < len(shown):
            return ""
        match = re.fullmatch(r"art/steam-\d+/shot(\d)\.(?:jpg|png)", shown[index])
        number = int(match.group(1)) if match else 0
        if not 1 <= number <= min(len(urls), steam_store.MAX_SCREENSHOTS):
            return ""
        url = steam_store.full_screenshot_url(urls[number - 1])
        if not url:
            return ""
        with self._art_lock(f"steam-{row['art_appid']}-full{number}", cancel):
            relative = self._steam_images(row["art_appid"], {f"full{number}": [url]}, cancel).get(f"full{number}", "")
        return owned_art(self.root, relative)

    # ---- marks and recommendations (#14) ------------------------------------------------------

    def _mark(self, key: str) -> str:
        with self.store.connect() as conn:
            row = conn.execute("SELECT mark FROM marks WHERE key=?", (key,)).fetchone()
        return row["mark"] if row is not None and row["mark"] in recommend.MARKS else ""

    def marks(self) -> dict[str, str]:
        """Every marked game: {key: "like" | "love"} ("Me gusta" / "Me encanta"). Local only."""
        with self.store.connect() as conn:
            rows = conn.execute("SELECT key, mark FROM marks ORDER BY updated, key").fetchall()
        return {row["key"]: row["mark"] for row in rows if row["mark"] in recommend.MARKS}

    def set_mark(self, key: str, mark: str) -> dict:
        """Set the game's one mark ("like" or "love", replacing the other) or clear it (""); kept in the
        catalog database. Returns {"key", "mark"}. Unknown games and other marks are refused."""
        if not isinstance(mark, str) or mark not in ("", *recommend.MARKS):
            raise GameDockError("Marca no válida")
        key = self._check_key(key)
        self._ensure_games()
        with self.store.write() as conn:
            if conn.execute("SELECT 1 FROM games WHERE key=?", (key,)).fetchone() is None:
                raise GameDockError("Juego no encontrado en el catálogo")
            if mark:
                conn.execute(
                    "INSERT INTO marks (key, mark, updated) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE"
                    " SET mark=excluded.mark, updated=excluded.updated", (key, mark, time.time()))
            else:
                conn.execute("DELETE FROM marks WHERE key=?", (key,))
        return {"key": key, "mark": mark}

    def _save_steam_items(self, items: dict[str, dict], stamp: float | None = None) -> None:
        """Store what the item API said about apps: {appid: {"tags": {tagid: weight}, "developers",
        "publishers"}} (an empty dict records an app the store does not describe)."""
        stamp = time.time() if stamp is None else stamp
        rows = []
        for appid, item in items.items():
            appid = steam_store.valid_appid(appid)
            tags = {str(k): float(v) for k, v in (item.get("tags") or {}).items()
                    if str(k).isdigit() and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0}
            names = [[str(n)[:120] for n in item.get(field) or [] if isinstance(n, str) and n.strip()][:8]
                     for field in ("developers", "publishers")]
            rows.append((appid, json.dumps(tags), json.dumps(names[0]), json.dumps(names[1]), stamp))
        with self.store.write() as conn:
            conn.executemany(
                "INSERT INTO steam_items (appid, tags, developers, publishers, tried) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(appid) DO UPDATE SET tags=excluded.tags, developers=excluded.developers,"
                " publishers=excluded.publishers, tried=excluded.tried", rows)

    _FEATURE_SELECT = (
        "SELECT g.key, g.title, g.genres, COALESCE(NULLIF(g.art_appid, ''), sm.appid, '') AS appid,"
        " si.tags, si.developers, si.publishers, sr.position, sf.tags AS facet_tags,"
        " sf.developers AS facet_developers FROM games g"
        " LEFT JOIN steam_matches sm ON sm.key = g.key AND sm.appid != ''"
        " LEFT JOIN steam_items si ON si.appid = COALESCE(NULLIF(g.art_appid, ''), sm.appid)"
        " LEFT JOIN steam_rank sr ON sr.appid = COALESCE(NULLIF(g.art_appid, ''), sm.appid)"
        " LEFT JOIN steam_facets sf ON sf.appid = CAST(COALESCE(NULLIF(g.art_appid, ''), sm.appid) AS INTEGER)"
    )

    @staticmethod
    def _features(row) -> dict:
        try:
            tags = json.loads(row["tags"]) if row["tags"] else {}
        except ValueError:
            tags = {}
        if not (isinstance(tags, dict) and tags) and row["facet_tags"]:
            # #20: classified before the weights were kept: Steam's order (strongest first) stands for them
            tags = recommend.order_weights(row["facet_tags"].strip(",").split(","))
        position = row["position"]
        # first in the store's best sellers for a marked game's tags = 1, the last of a page near 0
        popularity = 1.0 - position / steam_store.QUERY_COUNT if isinstance(position, int) else 0.0
        developers = _json_strings(row["developers"] or "[]") or _json_strings(row["facet_developers"] or "[]")
        return recommend.features(
            tags=tags if isinstance(tags, dict) else {}, genres=_json_strings(row["genres"]),
            developers=developers, publishers=_json_strings(row["publishers"] or "[]"), popularity=popularity)

    @staticmethod
    def _for_you_stamp(conn) -> tuple:
        """What a ranking compares besides the marks and the library, in a few counts: the stored Steam
        descriptions and best-seller places (another service of the catalog, such as the update check's refresh,
        writes them too). Covers found while browsing record a game's Steam app and store matches, which change
        nothing compared (an app is compared once described), so they are left out: counted, they made every
        opening of "Para ti" rank again (#20 live check). A game newly matched to an app described for another one
        is seen with the next description."""
        return tuple(conn.execute(
            "SELECT (SELECT COUNT(*) || ':' || COALESCE(MAX(tried), 0) FROM steam_items),"
            " (SELECT COUNT(*) || ':' || COALESCE(MAX(tried), 0) FROM steam_facets),"
            " (SELECT COUNT(*) || ':' || COALESCE(MAX(tried), 0) FROM steam_rank)").fetchone())

    def _installed_keys(self) -> set[str]:
        """Catalog keys of the library records given to set_library: their source key, else the key of
        their name (an imported "Satisfactory (local)" is ``satisfactory``), as the library page does."""
        keys = set()
        for record in self._library:
            source = record.get("source_key")
            if isinstance(source, str) and source:
                keys.add(source)
                continue
            name = str(record.get("name") or "").strip()
            if name:
                key = catalog_titles.parse_title(name)["key"]
                if key:
                    keys.add(key)
        return keys

    def recommend_games(self, *, limit: int = 30, cancel=None) -> dict:
        """"Para ti": catalog games like the marked ones, best first. Local only (no network).

        A look-alike's place in the store's best sellers orders near-equals (recommend.POPULARITY_WEIGHT).
        Returns {"items": [GameCard | {"reason_key", "reason_title", "reason_mark", "score"}],
        "marked": int, "pending": int, "scored": int}: ``pending`` counts marked games with nothing to
        compare yet (enrich_recommendations fetches it), ``scored`` the catalog games that have data to
        compare (the recommender's coverage). Installed and marked games are never items.

        #20: every classified game is compared (its tag weights from the classification, else Steam's tag
        order). The ranking is kept until a mark, the library or the stored Steam data changes, so opening
        "Para ti" again ranks nothing; one ranking runs at a time and a second caller gets the first one's.
        ``cancel`` (an event) stops a ranking under way with ``GameDockError("Cancelado")``.
        """
        limit = max(1, min(int(limit), MAX_GAME_LIMIT))
        self._ensure_games()
        with self._for_you_lock:
            marks = self.marks()
            excluded = self._installed_keys() | set(marks)
            with self.store.connect() as conn:
                depends = (tuple(sorted(marks.items())), frozenset(excluded), self._for_you_stamp(conn))
            if self._for_you_cache is not None and self._for_you_cache[0] == depends:
                ranking = self._for_you_cache[1]
            else:
                ranking = self._rank_for_you(marks, excluded, cancel)
                self._for_you_cache = (depends, ranking)
        result = {"items": [], "marked": len(marks), "pending": ranking["pending"], "scored": ranking["scored"]}
        ranked = ranking["ranked"][:limit]
        if not ranked:
            return result
        keys = [r["key"] for r in ranked]
        with self.store.connect() as conn:
            cards = {row["key"]: row for row in conn.execute(
                f"{self._CARD_SELECT} WHERE g.key IN ({','.join('?' * len(keys))})", keys)}
            titles = {row["key"]: row["title"] for row in conn.execute(
                f"SELECT key, title FROM games WHERE key IN ({','.join('?' * len(marks))})", list(marks))}
        state = self._library_state()
        for entry in ranked:
            row = cards.get(entry["key"])
            if row is None:
                continue
            result["items"].append({**self._card(row, state), "reason_key": entry["reason_key"],
                                    "reason_title": titles.get(entry["reason_key"], ""),
                                    "reason_mark": entry["reason_mark"], "score": entry["score"]})
        return result

    def _rank_for_you(self, marks: dict[str, str], excluded: set[str], cancel=None) -> dict:
        """{"ranked": the MAX_GAME_LIMIT best look-alikes (recommend.rank rows), "pending", "scored"}.

        The compared data of every classified game (about 22,000 on the owner's catalog) is read row by row and freed
        game by game: freed in one go it held the interpreter 50 ms, a stall of the window each time "Para ti" was
        prepared (#20 live check), while a loop lets the UI thread in between games.
        """
        def check() -> None:
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")

        found: dict[str, dict] = {}
        candidates: dict[str, dict] = {}
        try:
            with self.store.connect() as conn:
                rows = conn.execute(
                    f"{self._FEATURE_SELECT} WHERE g.genres NOT IN ('', '[]') OR si.appid IS NOT NULL"
                    " OR sf.appid IS NOT NULL OR g.key IN (SELECT key FROM marks)")
                for index, row in enumerate(rows):
                    if index % recommend.CANCEL_EVERY == 0:
                        check()
                    found[row["key"]] = self._features(row)
            check()
            scored = sum(1 for item in found.values() if recommend.comparable(item))
            marked = {key: (mark, found.get(key) or recommend.features()) for key, mark in marks.items()}
            pending = sum(1 for _mark, item in marked.values() if not recommend.comparable(item))
            if not marks:
                return {"ranked": [], "pending": pending, "scored": scored}
            candidates = {key: item for key, item in found.items() if key not in excluded}
            try:
                ranked = recommend.rank(candidates, marked, MAX_GAME_LIMIT, cancel=cancel)
            except recommend.Cancelled as exc:
                raise GameDockError("Cancelado") from exc
            return {"ranked": ranked, "pending": pending, "scored": scored}
        finally:
            candidates.clear()  # references only: the games themselves are freed below
            while found:  # one game at a time
                found.popitem()

    def _appid_of(self, key: str) -> str:
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(NULLIF(g.art_appid, ''), sm.appid, '') AS appid FROM games g LEFT JOIN"
                " steam_matches sm ON sm.key = g.key AND sm.appid != '' WHERE g.key=?", (key,)).fetchone()
        return row["appid"] if row is not None else ""

    def _catalog_keys_for(self, names: list[str]) -> dict[str, str]:
        """{store name: catalog key} for store names whose normalized title is exactly a catalog game."""
        wanted = {name: catalog_titles.game_key(name) for name in names}
        keys = sorted({k for k in wanted.values() if k})
        found: set[str] = set()
        with self.store.connect() as conn:
            for start in range(0, len(keys), _CHUNK):
                part = keys[start:start + _CHUNK]
                found |= {r["key"] for r in conn.execute(
                    f"SELECT key FROM games WHERE key IN ({','.join('?' * len(part))})", part)}
        return {name: key for name, key in wanted.items() if key in found}

    def enrich_recommendations(self, *, progress=None, cancel=None) -> dict:
        """Fetch from Steam what "Para ti" compares (bounded, paced, cached; run it in a worker).

        For the most recent ENRICH_MARKS marked games: their Steam app (the cached match, else one store
        search), then one GetItems request per 50 apps for the store tags, developers and publishers of
        the marked apps and of every catalog game already matched to Steam (at most ENRICH_BATCHES
        requests), then, once a week per marked app, ENRICH_QUERIES store queries for released games that
        carry its strongest defining tags, best sellers first. Each look-alike whose name is exactly a
        catalog game is described from that same answer (no further request) and its Steam match is
        recorded. Store requests keep the shared 1-per-second pace and leave tokens for what the reader
        opened. Steam failures are reported in ``errors`` and keep what was stored; only cancellation
        raises (``GameDockError("Cancelado")``). Returns {"requests", "items", "matched", "similar",
        "errors"}: requests made, apps described, marked games matched to Steam, look-alikes found in the
        catalog.
        """
        result = {"requests": 0, "items": 0, "matched": 0, "similar": 0, "errors": []}
        marks = self.marks()
        if not marks:
            return result
        self._ensure_games()
        before = self.steam.requests

        def check() -> None:
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")

        def report(phase: str, done: int, total: int) -> None:
            if progress is not None:
                progress({"phase": phase, "done": done, "total": total})

        def steam_call(work):
            try:
                return work()
            except Cancelled as exc:
                raise GameDockError("Cancelado") from exc
            except GameDockError as exc:
                check()
                result["errors"].append(str(exc))
                return None

        try:
            with steam_store.background():
                keys = list(marks)[-ENRICH_MARKS:]
                with self.store.connect() as conn:
                    titles = {r["key"]: r["title"] for r in conn.execute(
                        f"SELECT key, title FROM games WHERE key IN ({','.join('?' * len(keys))})", keys)}
                apps: dict[str, str] = {}
                for index, key in enumerate(keys):
                    check()
                    report("match", index, len(keys))
                    appid = self._appid_of(key)
                    if not appid and key in titles:
                        match = steam_call(lambda k=key: self._steam_match(titles[k], cancel))
                        appid = match["id"] if match else ""
                    if appid:
                        apps[key] = appid
                result["matched"] = len(apps)
                now = time.time()
                with self.store.connect() as conn:
                    fresh = {r["appid"] for r in conn.execute(
                        "SELECT appid FROM steam_items WHERE tried > ?", (now - NEGATIVE_SECONDS,))}
                    known = [r["appid"] for r in conn.execute(
                        "SELECT DISTINCT COALESCE(NULLIF(g.art_appid, ''), sm.appid) AS appid FROM games g"
                        " LEFT JOIN steam_matches sm ON sm.key = g.key AND sm.appid != ''"
                        " WHERE COALESCE(NULLIF(g.art_appid, ''), sm.appid, '') != ''")]
                wanted = [a for a in dict.fromkeys([*apps.values(), *sorted(known, key=str)])
                          if a not in fresh and a.isdigit()][:ENRICH_BATCHES * steam_store.MAX_ITEMS]
                for start in range(0, len(wanted), steam_store.MAX_ITEMS):
                    check()
                    report("items", start, len(wanted))
                    batch = wanted[start:start + steam_store.MAX_ITEMS]
                    described = steam_call(lambda b=batch: self.steam.describe(b, cancel))
                    if described is None:
                        break  # Steam failed or asked to wait: the rest waits for the next run
                    self._save_steam_items({a: described.get(a, {}) for a in batch})
                    result["items"] += len(described)
                with self.store.connect() as conn:
                    asked = {r["appid"] for r in conn.execute(
                        "SELECT appid FROM steam_similar WHERE tried > ?", (now - NEGATIVE_SECONDS,))}
                    tags = {r["appid"]: r["tags"] for r in conn.execute(
                        f"SELECT appid, tags FROM steam_items WHERE appid IN ({','.join('?' * len(apps))})",
                        list(apps.values()))} if apps else {}
                seeds = [a for a in dict.fromkeys(apps.values()) if a not in asked and a in tags]
                for index, appid in enumerate(seeds):
                    check()
                    report("similar", index, len(seeds))
                    try:
                        weights = json.loads(tags[appid])
                    except ValueError:
                        weights = {}
                    strongest = recommend.defining_tags(weights if isinstance(weights, dict) else {}, 3)
                    groups = [g for g in (strongest[:2], strongest[:3]) if g][:ENRICH_QUERIES]
                    groups = [g for i, g in enumerate(groups) if g not in groups[:i]]
                    found: dict[str, dict] = {}
                    places: dict[str, int] = {}  # best place in the answers: they list best sellers first
                    failed = False
                    for group in groups:
                        answer = steam_call(lambda g=group: self.steam.similar(g, cancel))
                        if answer is None:
                            failed = True
                            break
                        for place, item in enumerate(answer):
                            found.setdefault(item["id"], item)
                            places[item["id"]] = min(places.get(item["id"], place), place)
                    names = self._catalog_keys_for([item["name"] for item in found.values()])
                    hits = {item["id"]: (names[item["name"]], item) for item in found.values()
                            if item["name"] in names and item["id"] != appid}
                    if hits:
                        self._save_steam_items({a: item for a, (_key, item) in hits.items()})
                        with self.store.write() as conn:
                            conn.executemany(
                                "INSERT INTO steam_matches (key, appid, name, tried) VALUES (?, ?, ?, ?)"
                                " ON CONFLICT(key) DO UPDATE SET appid=excluded.appid, name=excluded.name,"
                                " tried=excluded.tried WHERE steam_matches.appid = ''",
                                [(key, a, item["name"], now) for a, (key, item) in hits.items()])
                            # this week's best place over every marked game's queries; an older one is replaced
                            conn.executemany(
                                "INSERT INTO steam_rank (appid, position, tried) VALUES (?, ?, ?) ON CONFLICT(appid)"
                                " DO UPDATE SET position = CASE WHEN steam_rank.tried > ?"
                                " THEN MIN(steam_rank.position, excluded.position) ELSE excluded.position END,"
                                " tried = excluded.tried",
                                [(a, places[a], now, now - NEGATIVE_SECONDS) for a in hits])
                    result["similar"] += len(hits)
                    if not failed:
                        with self.store.write() as conn:
                            conn.execute(
                                "INSERT INTO steam_similar (appid, found, tried) VALUES (?, ?, ?) ON CONFLICT(appid)"
                                " DO UPDATE SET found=excluded.found, tried=excluded.tried", (appid, len(hits), now))
                report("done", 1, 1)
        finally:
            result["requests"] = self.steam.requests - before
        return result

    # ---- #19: the catalog classified from one paged pass of Steam's store ------------------------------

    def _save_apps(self, apps: list[dict], stamp: float) -> None:
        rows = []
        for item in apps:
            key = catalog_titles.game_key(item["name"])
            if not key:
                continue
            pkey = catalog_titles.parse_title(item["name"])["key"]
            rows.append((int(item["id"]), item["name"], key, pkey if pkey != key else "",
                         int(item.get("released") or 0), int(item.get("reviews") or 0), stamp))
        with self.store.write() as conn:
            conn.executemany(
                "INSERT INTO steam_apps (appid, name, key, pkey, released, reviews, seen) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(appid) DO UPDATE SET name=excluded.name, key=excluded.key, pkey=excluded.pkey,"
                " released=excluded.released, reviews=excluded.reviews, seen=excluded.seen", rows)

    def _match_from_map(self) -> int:
        """Match every catalog game without a Steam app against the stored map (steam_store.match_local on
        its title and edition, its first catalog page as evidence); accepted matches go to steam_matches,
        whose found matches are never replaced. Returns the number of new matches. Local only."""
        with self.store.connect() as conn:
            games = conn.execute(
                "SELECT g.key, g.title, COALESCE(e.edition, '') AS edition,"
                " (SELECT MIN(x.lastmod) FROM entries x WHERE x.game_key = g.key AND x.lastmod != '') AS first"
                " FROM games g LEFT JOIN entries e ON e.id = g.latest_entry WHERE g.art_appid = ''"
                " AND g.key NOT IN (SELECT key FROM steam_matches WHERE appid != '')").fetchall()
            wanted: dict[str, tuple] = {}
            keys: set[str] = set()
            for row in games:
                key = catalog_titles.game_key(row["title"])
                edition = catalog_titles.game_key(f"{row['title']} {row['edition']}") if row["edition"] else ""
                if key:
                    wanted[row["key"]] = (row["title"], row["edition"], _stamp(row["first"] or "") or 0)
                    keys |= {key, edition} - {""}
            ordered = sorted(keys)
            by_key: dict[str, list[dict]] = {}
            by_pkey: dict[str, list[dict]] = {}
            for start in range(0, len(ordered), _CHUNK):
                part = ordered[start:start + _CHUNK]
                marks = ",".join("?" * len(part))
                for row in conn.execute(
                        f"SELECT appid, name, key, pkey, released, reviews FROM steam_apps WHERE key IN ({marks})"
                        f" OR (pkey != '' AND pkey IN ({marks}))", part + part):
                    app = {"id": str(row["appid"]), "name": row["name"], "released": row["released"],
                           "reviews": row["reviews"]}
                    by_key.setdefault(row["key"], []).append(app)
                    if row["pkey"]:
                        by_pkey.setdefault(row["pkey"], []).append(app)
        found = []
        for game_key, (title, edition, first) in wanted.items():
            key = catalog_titles.game_key(title)
            with_edition = catalog_titles.game_key(f"{title} {edition}") if edition else ""
            apps = by_key.get(key, []) + (by_key.get(with_edition, []) if with_edition else []) + by_pkey.get(key, [])
            app = steam_store.match_local(apps, title, edition, first) if apps else None
            if app is not None:
                found.append((game_key, app["id"], app["name"], time.time()))
        if found:
            with self.store.write() as conn:
                conn.executemany(
                    "INSERT INTO steam_matches (key, appid, name, tried) VALUES (?, ?, ?, ?) ON CONFLICT(key)"
                    " DO UPDATE SET appid=excluded.appid, name=excluded.name, tried=excluded.tried"
                    " WHERE steam_matches.appid = ''", found)
        return len(found)

    def _save_facets(self, batch: list[str], found: dict[str, dict], stamp: float) -> None:
        rows = []
        for appid in batch:
            item = found.get(appid) or {}
            tags = [str(t) for t in item.get("tags") or [] if str(t).isdigit()]
            developers = [str(d)[:120] for d in item.get("developers") or [] if isinstance(d, str) and d.strip()][:8]
            rows.append((int(appid), f",{','.join(tags)}," if tags else "", developers[0] if developers else "",
                         json.dumps(developers), int(item.get("released") or 0), int(item.get("score") or 0),
                         int(item.get("percent") or 0), int(item.get("reviews") or 0), stamp))
        with self.store.write() as conn:
            conn.executemany(
                "INSERT INTO steam_facets (appid, tags, developer, developers, released, score, percent, reviews,"
                " tried) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(appid) DO UPDATE SET tags=excluded.tags,"
                " developer=excluded.developer, developers=excluded.developers, released=excluded.released,"
                " score=excluded.score, percent=excluded.percent, reviews=excluded.reviews, tried=excluded.tried",
                rows)
        # #20: the same answer carries what "Para ti" compares (tag weights, studios): kept as the enrichment
        # keeps it, so every classified game is compared without asking Steam again
        described = {appid: {"tags": item.get("weights") or {}, "developers": item.get("developers") or [],
                             "publishers": item.get("publishers") or []}
                     for appid, item in found.items() if appid in batch and item.get("weights")}
        if described:
            self._save_steam_items(described, stamp)

    def classify(self, progress=None, cancel=None) -> dict:
        """Classify the catalog by Steam's genres, tags, first release, rating and developer (run it in a worker).

        1. When no complete pass is younger than FACET_PASS_SECONDS (or one was cut), page every released
           game on Steam (``steam_store.store_page``, PASS_COUNT apps per request, app ids ascending) into
           ``steam_apps``; a cut pass resumes at its next page, a finished one drops apps the store no longer
           lists. 2. Once a complete map exists, match the catalog games without a Steam app against it
           (``_match_from_map``). 3. Ask GetItems (FACET_COUNT apps per request) for the tags, developers,
           first release and reviews of matched apps not described since the last pass. 4. Store Steam's tag
           names (Spanish, English) once a week. Store pace with the background reserve. Steam failures
           are reported in ``errors`` and keep what was stored; cancellation raises
           ``GameDockError("Cancelado")``. One run at a time per database: a second caller gets ``busy``.
        Progress: ``{"phase": "facets", "step": "store" | "match" | "describe" | "done", "done", "total",
        "message"}``. Returns {"pages", "apps", "matched", "described", "requests", "complete", "busy",
        "errors"}.
        """
        result = {"pages": 0, "apps": 0, "matched": 0, "described": 0, "requests": 0, "complete": False,
                  "busy": False, "errors": []}
        lock = _job_lock(self.store.path)
        if not lock.acquire(blocking=False):
            result["busy"] = True
            return result
        before = self.steam.requests

        def check() -> None:
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")

        def report(step: str, done: int, total: int, message: str = "") -> None:
            info = {"phase": "facets", "step": step, "done": done, "total": total, "message": message}
            _set_job_status(self.store.path, info)  # what classify_status shows to the other services
            if progress is not None:
                progress(info)

        def steam_call(work):
            try:
                return work()
            except Cancelled as exc:
                raise GameDockError("Cancelado") from exc
            except GameDockError as exc:
                check()
                result["errors"].append(str(exc))
                return None

        try:
            self._ensure_games()
            if not self.store.meta("facets_started"):
                with self.store.write() as conn:
                    self.store.set_meta(conn, "facets_started", "1")
            with steam_store.background():
                check()
                done_at = float(self.store.meta("facets_pass_done") or 0)
                resume = self.store.meta("facets_pass_next")
                if resume or time.time() - done_at >= FACET_PASS_SECONDS:
                    start = int(resume or 0)
                    began = float(self.store.meta("facets_pass_began") or 0) if resume else time.time()
                    total = int(self.store.meta("facets_pass_total") or 0)
                    if not resume:
                        with self.store.write() as conn:
                            self.store.set_meta(conn, "facets_pass_began", repr(began))
                    while True:
                        check()
                        report("store", start, total, "Steam")
                        page = steam_call(lambda s=start: self.steam.store_page(s, cancel))
                        if page is None:
                            break
                        total = page["total"]
                        self._save_apps(page["apps"], began)
                        result["pages"] += 1
                        result["apps"] += len(page["apps"])
                        got = page["ids"] or len(page["apps"])
                        start += got
                        finished = got == 0 or start >= total
                        with self.store.write() as conn:
                            self.store.set_meta(conn, "facets_pass_next", "" if finished else str(start))
                            self.store.set_meta(conn, "facets_pass_total", str(total))
                            if finished:
                                conn.execute("DELETE FROM steam_apps WHERE seen < ?", (began,))
                                self.store.set_meta(conn, "facets_pass_done", repr(time.time()))
                        report("store", min(start, total), total, "Steam")
                        if finished:
                            break
                done_at = float(self.store.meta("facets_pass_done") or 0)
                result["complete"] = bool(done_at) and not self.store.meta("facets_pass_next")
                if done_at:
                    check()
                    report("match", 0, 1)
                    result["matched"] = self._match_from_map()
                    with self.store.connect() as conn:
                        apps = {r["appid"] for r in conn.execute(
                            "SELECT DISTINCT COALESCE(NULLIF(g.art_appid, ''), sm.appid) AS appid FROM games g"
                            " LEFT JOIN steam_matches sm ON sm.key = g.key AND sm.appid != ''"
                            " WHERE COALESCE(NULLIF(g.art_appid, ''), sm.appid, '') != ''")}
                        fresh = {str(r["appid"]) for r in conn.execute(
                            "SELECT appid FROM steam_facets WHERE tried >= ?", (done_at,))}
                    wanted = sorted((a for a in apps if a.isdigit() and a not in fresh), key=int)
                    for index in range(0, len(wanted), steam_store.FACET_COUNT):
                        check()
                        report("describe", index, len(wanted))
                        batch = wanted[index:index + steam_store.FACET_COUNT]
                        found = steam_call(lambda b=batch: self.steam.facets(b, cancel))
                        if found is None:
                            break  # Steam failed or asked to wait: the rest waits for the next run
                        self._save_facets(batch, found, time.time())
                        result["described"] += len(found)
                    if time.time() - float(self.store.meta("facets_tags_at") or 0) >= FACET_PASS_SECONDS:
                        check()
                        names = {}
                        for language in ("spanish", "english"):
                            got_names = steam_call(lambda lang=language: self.steam.tag_names(lang, cancel))
                            if not got_names:
                                break
                            names[language] = got_names
                        if len(names) == 2:
                            with self.store.write() as conn:
                                self.store.set_meta(conn, "steam_tags_es", json.dumps(names["spanish"]))
                                self.store.set_meta(conn, "steam_tags_en", json.dumps(names["english"]))
                                self.store.set_meta(conn, "facets_tags_at", repr(time.time()))
            report("done", 1, 1)
        finally:
            result["requests"] = self.steam.requests - before
            _set_job_status(self.store.path, None)
            lock.release()
        return result

    def classify_status(self) -> dict | None:
        """The last progress of a classification running in this process on this catalog, whoever started it
        (the window and the update check each build their own CatalogService), or None. Local and cheap: the
        catalog panel reads it to show a run it did not start (parent, #19 review)."""
        with _JOB_GUARD:
            status = _JOB_STATUS.get(str(self.store.path))
        return dict(status) if status else None

    def set_library(self, games: list[dict]) -> None:
        """Library records used for the installed and update badges (kept in memory, never stored)."""
        if not isinstance(games, (list, tuple)):
            raise GameDockError("La biblioteca debe ser una lista de juegos")
        fields = ("id", "name", "source_key", "source_entry_id", "installed_label")
        self._library = [
            {name: g.get(name, "") for name in fields} for g in games if isinstance(g, dict)
        ]

    def check_game_updates(self, games: list[dict]) -> list[dict]:
        """One item per library record whose catalog game has a newer page than the installed one.

        Newer means a later sitemap lastmod, then a higher version (catalog_titles.version_sort). Records
        without `source_key`/`source_entry_id`, or whose game or installed page left the catalog, give none.
        """
        if not isinstance(games, (list, tuple)):
            raise GameDockError("La biblioteca debe ser una lista de juegos")
        return self._update_items(games)

    def index_age(self) -> float | None:
        """Seconds since the last complete sync, or None when the index was never complete."""
        stamp = self.store.meta("complete_at")
        try:
            when = float(stamp) if stamp else None
        except ValueError:
            when = None
        if when is None and self.store.meta("complete") == "1":
            try:  # an index completed by an older build only recorded last_sync
                when = datetime.fromisoformat(self.store.meta("last_sync")).timestamp()
            except ValueError:
                when = None
        return None if when is None else max(0.0, time.time() - when)
