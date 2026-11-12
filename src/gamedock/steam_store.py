"""Steam store metadata and artwork for catalog games and library records (public, keyless endpoints).

Four kinds of request, measured on 2026-11-10 without any key: ``storesearch`` (match a game by its
title), ``appdetails`` (Spanish short description, genres, release date, screenshots), the store's batch
item API ``IStoreBrowseService/GetItems`` (the exact, often hashed, portrait cover, hero and header of
many apps in one request) and the CDN images (cover ``library_600x900.jpg`` or ``header.jpg``, hero
``library_hero.jpg``, ``logo.png``, or the hashed URLs the store names).

Every request goes through :mod:`catalog_http` (public addresses only, pinned connections, bounded
reads, one deadline, cancellable) and its final URL must stay on :data:`ALLOWED_HOSTS`. Store and API
requests share one token bucket for the whole process (about one per second, bursts of four); CDN
images have their own, faster bucket (:data:`CDN_RATE`), so pictures never queue behind searches. A
429 or 5xx answer stops that kind of request (store or CDN) for its cooldown. A 404 from one CDN
mirror is final for that file (the mirrors serve the same files); only a transport failure tries the
next mirror. Downloaded bytes are only returned; decoding, validation and caching stay in
:mod:`catalog_media`.
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
from contextlib import contextmanager
from urllib.parse import quote, urlsplit

from . import catalog_http, catalog_titles
from .catalog_http import Cancelled
from .errors import GameDockError

STORE_BASE = "https://store.steampowered.com"
API_BASE = "https://api.steampowered.com"
ASSET_BASE = "https://shared.akamai.steamstatic.com/store_item_assets"
API_HOSTS = frozenset({"api.steampowered.com"})
ALLOWED_HOSTS = catalog_http.STEAM_HOSTS | API_HOSTS
CDN_BASES = (
    "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps",
    "https://cdn.cloudflare.steamstatic.com/steam/apps",
)
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # same bound as catalog_media.MAX_BYTES
RATE = 1.0  # requests per second, sustained
BURST = 4
COOLDOWN_SECONDS = 15 * 60.0  # after a 429 or 5xx answer
CDN_RATE = 8.0  # CDN image requests per second, sustained (static files behind Akamai / Cloudflare)
CDN_BURST = 8
CDN_COOLDOWN_SECONDS = 2 * 60.0
MAX_ITEMS = 50  # app ids per GetItems request
# #14: store tags and look-alikes (IStoreBrowseService/GetItems, IStoreQueryService/Query; keyless, measured
# 2026-11-10 in docs/evidence/2026-11-10-wave2/likes-measurements.json)
TAG_COUNT = 20  # strongest store tags kept per app
QUERY_COUNT = 100  # look-alikes per Query request (the store's page limit)
QUERY_SORT = 12  # measured: best sellers first (92 of Satisfactory's first 100 look-alikes are in the catalog)
BACKGROUND_RESERVE = 2  # store tokens background work (card art) leaves for what the reader opened
# #19: the whole store paged once (IStoreQueryService/Query, keyless; measured 2026-11-11 in
# docs/evidence/2026-11-11-facets/facets-measurements.json): sort 2 lists app ids ascending and repeats a window
# exactly (the default order shared no id between two asks of one window); 1,000 apps per request answer.
PASS_SORT = 2
PASS_COUNT = 1000
FACET_COUNT = 200  # app ids per GetItems request for the facets (measured: 200 answer, 400 is refused)
REVIEW_LEAD = 5  # reviews one of two same-named apps needs over the other to be taken as the game
MAX_PAGE_BYTES = 4 * 1024 * 1024  # one Query page (measured: 1.2-1.4 MB with tags, less without)
MAX_RESULTS = 25
MAX_SCREENSHOTS = 6
MAX_GENRES = 6
MAX_DESCRIPTION = 600
COVER = ("library_600x900.jpg", "header.jpg")
PORTRAIT = ("library_600x900.jpg",)  # the plain 2:3 cover (older apps)
HEADER = ("header.jpg",)  # landscape, the last fallback
HERO = ("library_hero.jpg",)
LOGO = ("logo.png",)

# Store items that are not the game itself, refused unless the wanted title names them too.
_NOT_THE_GAME = re.compile(
    r"\b(?:soundtracks?|ost|dlc|demo|modeler|expansion|season\s+pass|artbook|art\s+book|playtest"
    r"|dedicated\s+server|sdk|editor|wallpapers?|bonus\s+content|upgrade|pack|prologue|benchmark)\b",
    re.IGNORECASE,
)
_APPID = re.compile(r"^\d{1,10}$")
_SHOT_SIZE = re.compile(r"\.\d{2,4}x\d{2,4}\.(jpg|png)(?=$|\?)")
_TAG = re.compile(r"<[^>]+>")


class SteamUnavailable(GameDockError):
    """Steam asked us to slow down (429) or failed (5xx): no request until the cooldown ends."""


class TokenBucket:
    """`rate` tokens per second up to `burst`; `take` waits for one, in short cancellable slices.

    ``take(reserve=n)`` (background work) only takes a token while ``n`` more stay in the bucket, so a
    foreground request finds them at once; the sustained rate is the same for both.
    """

    def __init__(self, rate: float = RATE, burst: int = BURST, clock=time.monotonic, sleep=time.sleep):
        self.rate = float(rate)
        self.burst = float(burst)
        self.tokens = float(burst)
        self.clock = clock
        self.sleep = sleep
        self.stamp = clock()
        self.lock = threading.Lock()

    def take(self, cancel: threading.Event | None = None, reserve: int = 0) -> None:
        need = 1.0 + max(0.0, min(float(reserve), self.burst - 1.0))
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            with self.lock:
                now = self.clock()
                self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
                self.stamp = now
                if self.tokens >= need:
                    self.tokens -= 1.0
                    return
                wait = (need - self.tokens) / self.rate
            self.sleep(min(wait, 0.1))


class _Cooldown:
    def __init__(self) -> None:
        self.until = 0.0
        self.lock = threading.Lock()

    def active(self) -> bool:
        with self.lock:
            return time.monotonic() < self.until

    def start(self, seconds: float) -> None:
        with self.lock:
            self.until = max(self.until, time.monotonic() + seconds)

    def clear(self) -> None:
        with self.lock:
            self.until = 0.0


# One pace and one cooldown for every SteamStore of the process (catalog and library share Steam).
SHARED_BUCKET = TokenBucket()
SHARED_COOLDOWN = _Cooldown()
SHARED_CDN_BUCKET = TokenBucket(CDN_RATE, CDN_BURST)
SHARED_CDN_COOLDOWN = _Cooldown()


_LOCAL = threading.local()


@contextmanager
def background():
    """Store requests made by this thread inside the block leave BACKGROUND_RESERVE tokens behind."""
    before = getattr(_LOCAL, "background", False)
    _LOCAL.background = True
    try:
        yield
    finally:
        _LOCAL.background = before


def in_background() -> bool:
    return bool(getattr(_LOCAL, "background", False))


def valid_appid(appid) -> str:
    text = str(appid or "").strip()
    if not _APPID.match(text):
        raise GameDockError("Identificador de Steam no válido")
    return text


def full_screenshot_url(thumbnail: str) -> str:
    """The 1920x1080 file of a Steam screenshot thumbnail (``ss_<hash>.600x338.jpg`` -> ``.1920x1080.jpg``),
    the URL appdetails gives as ``path_full``; '' when the URL is not a sized Steam screenshot."""
    url, count = _SHOT_SIZE.subn(r".1920x1080.\1", str(thumbnail or ""), count=1)
    return url if count and "/ss_" in url else ""


def clean_description(text: str) -> str:
    """Steam's short description as bounded plain text (tags removed, entities decoded)."""
    plain = " ".join(html.unescape(_TAG.sub(" ", str(text or ""))).split())
    if len(plain) <= MAX_DESCRIPTION:
        return plain
    return plain[: MAX_DESCRIPTION - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _names_the_game(name: str, title: str) -> bool:
    """False for a soundtrack/DLC/demo/... item unless the wanted title is about that too."""
    for match in _NOT_THE_GAME.finditer(name):
        if not re.search(rf"\b{re.escape(match.group(0))}\b", title, re.IGNORECASE):
            return False
    return True


def _match_tests(title: str, edition: str):
    """The tests of :func:`match`, in order, each a predicate over a store item; [] for a title without a key."""
    key = catalog_titles.game_key(title)
    if not key:
        return []
    with_edition = catalog_titles.game_key(f"{title} {edition}") if edition else ""
    return [
        lambda item: catalog_titles.game_key(item["name"]) == key,
        lambda item: bool(with_edition) and catalog_titles.game_key(item["name"]) == with_edition,
        lambda item: catalog_titles.parse_title(item["name"])["key"] == key,
    ]


def match(items: list[dict], title: str, edition: str = "") -> dict | None:
    """The store item that is this game, or None.

    Exact normalized name first (`catalog_titles.game_key`), then the title plus its edition, then a
    store name that parses to the same game once its own edition is removed ("DOOM Eternal Deluxe
    Edition"). Soundtracks, DLC, demos, modelers, expansions and similar items are refused unless the
    title names them. Store order (relevance) breaks ties.
    """
    usable = [item for item in items if _names_the_game(item["name"], title)]
    for test in _match_tests(title, edition):
        for item in usable:
            if test(item):
                return item
    return None


def match_local(apps: list[dict], title: str, edition: str = "", first_page: int = 0) -> dict | None:
    """:func:`match`'s rule over apps of the local store map ({"id", "name", "released", "reviews"}), which
    has no relevance order: when one test holds for several apps (two games of one name), an app released
    after ``first_page`` (the game's first catalog page, unix time; 0 unknown) cannot be it, then one with
    REVIEW_LEAD times the reviews of every other wins; otherwise None (left unmatched)."""
    usable = [a for a in apps if _names_the_game(a["name"], title)]
    for test in _match_tests(title, edition):
        hits = list({a["id"]: a for a in usable if test(a)}.values())
        if len(hits) == 1:
            return hits[0]
        if not hits:
            continue
        possible = [a for a in hits if not (first_page and a.get("released") and a["released"] > first_page)]
        if len(possible) == 1:
            return possible[0]
        ranked = sorted(possible or hits, key=lambda a: -int(a.get("reviews") or 0))
        if int(ranked[0].get("reviews") or 0) >= REVIEW_LEAD * max(1, int(ranked[1].get("reviews") or 0)):
            return ranked[0]
        return None
    return None


def first_release(release) -> int:
    """The year-giving release of a store app (unix time, 0 unknown): the earliest of its original and Steam
    dates. An app that left early access without an original date only tells when it left (VOID/BREAKER:
    2026, in early access since 2023), so its first release is unknown."""
    if not isinstance(release, dict):
        return 0

    def stamp(name: str) -> int:
        value = release.get(name)
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    originals = [v for v in (stamp("original_release_date"), stamp("original_steam_release_date")) if v]
    if stamp("release_from_early_access_date") and not originals:
        return 0
    values = originals + [v for v in (stamp("steam_release_date"),) if v]
    return min(values) if values else 0


def _reviews(entry: dict) -> dict:
    summary = (entry.get("reviews") or {}).get("summary_filtered") if isinstance(entry.get("reviews"), dict) else None
    summary = summary if isinstance(summary, dict) else {}

    def number(name: str) -> int:
        value = summary.get(name)
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    return {"score": min(9, number("review_score")), "percent": min(100, number("percent_positive")),
            "reviews": number("review_count")}


class SteamStore:
    """Bounded, paced, allowlisted Steam client. Raises GameDockError, Cancelled or SteamUnavailable."""

    def __init__(self, *, store_base: str = STORE_BASE, cdn_bases=CDN_BASES, allowed_hosts=None,
                 bucket: TokenBucket | None = None, cooldown: _Cooldown | None = None,
                 api_base: str = API_BASE, asset_base: str = ASSET_BASE,
                 cdn_bucket: TokenBucket | None = None, cdn_cooldown: _Cooldown | None = None):
        self.store_base = store_base.rstrip("/")
        self.api_base = api_base.rstrip("/")
        self.asset_base = asset_base.rstrip("/")
        self.cdn_bases = tuple(b.rstrip("/") for b in cdn_bases)
        self.allowed_hosts = frozenset(allowed_hosts if allowed_hosts is not None else ALLOWED_HOSTS)
        self.bucket = bucket or SHARED_BUCKET
        self.cooldown = cooldown or SHARED_COOLDOWN
        self.cdn_bucket = cdn_bucket or SHARED_CDN_BUCKET
        self.cdn_cooldown = cdn_cooldown or SHARED_CDN_COOLDOWN
        self.requests = 0  # made by this client (the live probe reads it)

    def _get(self, url: str, limit: int, cancel=None, *, cdn: bool = False) -> bytes:
        """One paced request: store/API requests on the store bucket, CDN images on the CDN bucket."""
        if catalog_http.host_of(url) not in self.allowed_hosts:
            raise GameDockError("La dirección no pertenece a Steam")
        bucket, cooldown = (self.cdn_bucket, self.cdn_cooldown) if cdn else (self.bucket, self.cooldown)
        if cooldown.active():
            raise SteamUnavailable("Steam pidió esperar; se reintentará más tarde")
        bucket.take(cancel, reserve=BACKGROUND_RESERVE if in_background() and not cdn else 0)
        self.requests += 1
        try:
            data, final = catalog_http.fetch_bytes(url, limit, cancel=cancel)
        except catalog_http.HTTPStatusError as exc:
            if exc.status == 429 or exc.status >= 500:
                cooldown.start(CDN_COOLDOWN_SECONDS if cdn else COOLDOWN_SECONDS)
                raise SteamUnavailable(f"Steam respondió HTTP {exc.status}; se reintentará más tarde") from exc
            raise
        if catalog_http.host_of(final) not in self.allowed_hosts:
            raise GameDockError("La respuesta salió de Steam")
        return data

    def _json(self, url: str, cancel=None, limit: int = MAX_JSON_BYTES):
        data = self._get(url, limit, cancel)
        try:
            return json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise GameDockError("Steam devolvió una respuesta no válida") from exc

    def search(self, term: str, cancel=None) -> list[dict]:
        """Store items for a title: [{"id": str, "name": str}] in store order (at most MAX_RESULTS)."""
        term = " ".join(str(term or "").split())[:120]
        if not term:
            return []
        body = self._json(f"{self.store_base}/api/storesearch/?term={quote(term)}&l=english&cc=US", cancel)
        items = body.get("items") if isinstance(body, dict) else None
        out = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            appid = str(item.get("id", ""))
            if _APPID.match(appid) and item.get("type", "app") == "app":
                out.append({"id": appid, "name": " ".join(item["name"].split())[:200]})
            if len(out) >= MAX_RESULTS:
                break
        return out

    def appdetails(self, appid: str, cancel=None) -> dict:
        """{"header_image", "name", "description", "genres", "release_date", "screenshots"}, or {}."""
        appid = valid_appid(appid)
        body = self._json(f"{self.store_base}/api/appdetails?appids={appid}&l=spanish", cancel)
        block = body.get(appid) if isinstance(body, dict) else None
        if not isinstance(block, dict) or not block.get("success") or not isinstance(block.get("data"), dict):
            return {}
        data = block["data"]
        genres = [g.get("description") for g in data.get("genres") or [] if isinstance(g, dict)]
        shots = []
        for shot in data.get("screenshots") or []:
            url = shot.get("path_thumbnail") if isinstance(shot, dict) else None
            if isinstance(url, str) and self.usable_image_url(url):
                shots.append(url)
            if len(shots) >= MAX_SCREENSHOTS:
                break
        release = data.get("release_date")
        header = data.get("header_image")
        return {
            # newer apps keep their art under hashed CDN paths: the plain file names 404, this URL works
            "header_image": header if isinstance(header, str) and self.usable_image_url(header) else "",
            "name": " ".join(str(data.get("name") or "").split())[:200],
            "description": clean_description(data.get("short_description", "")),
            "genres": [" ".join(g.split())[:40] for g in genres if isinstance(g, str) and g.strip()][:MAX_GENRES],
            "release_date": " ".join(str(release.get("date") or "").split())[:40] if isinstance(release, dict) else "",
            "screenshots": shots,
        }

    def items(self, appids, cancel=None) -> dict[str, dict]:
        """{appid: {"cover", "hero", "header"}} image URLs from the store's batch item API (one request).

        ``cover`` is the portrait library capsule (2x when named), ``hero`` the library hero and ``header``
        the store header; newer apps keep them under hashed paths no plain CDN file name reaches. A URL
        is "" when the app has no such asset or the URL would leave Steam. Apps the store does not know
        are absent from the answer. At most MAX_ITEMS ids per call.
        """
        ids = list(dict.fromkeys(valid_appid(a) for a in appids))[:MAX_ITEMS]
        if not ids:
            return {}
        request = {"ids": [{"appid": int(a)} for a in ids],
                   "context": {"language": "english", "country_code": "US"},
                   "data_request": {"include_assets": True}}
        query = quote(json.dumps(request, separators=(",", ":")))
        body = self._json(f"{self.api_base}/IStoreBrowseService/GetItems/v1/?input_json={query}", cancel)
        response = body.get("response") if isinstance(body, dict) else None
        found = response.get("store_items") if isinstance(response, dict) else None
        out: dict[str, dict] = {}
        for entry in found if isinstance(found, list) else []:
            if not isinstance(entry, dict) or not entry.get("success"):
                continue
            appid = str(entry.get("appid") or entry.get("id") or "")
            if appid not in ids:
                continue
            assets = entry.get("assets")
            if not isinstance(assets, dict):
                assets = {}
            out[appid] = {
                "cover": self._asset_url(assets, "library_capsule_2x", "library_capsule"),
                "hero": self._asset_url(assets, "library_hero"),
                "header": self._asset_url(assets, "header"),
            }
        return out

    # ---- #14: what the store says about apps, and the store's look-alikes ----------------------

    @staticmethod
    def _described(entry: dict) -> dict:
        """{"id", "name", "tags": {tagid: weight}, "developers", "publishers"} of one store item."""
        tags = {}
        for tag in entry.get("tags") or []:
            if not isinstance(tag, dict):
                continue
            tagid, weight = str(tag.get("tagid", "")), tag.get("weight")
            if _APPID.match(tagid) and isinstance(weight, (int, float)) and not isinstance(weight, bool) and weight > 0:
                tags[tagid] = float(weight)
            if len(tags) >= TAG_COUNT:
                break
        info = entry.get("basic_info")
        info = info if isinstance(info, dict) else {}

        def names(field: str) -> list[str]:
            return [" ".join(str(p.get("name") or "").split())[:120] for p in info.get(field) or []
                    if isinstance(p, dict) and str(p.get("name") or "").strip()][:8]

        return {"id": str(entry.get("appid") or entry.get("id") or ""),
                "name": " ".join(str(entry.get("name") or "").split())[:200],
                "tags": tags, "developers": names("developers"), "publishers": names("publishers")}

    def describe(self, appids, cancel=None) -> dict[str, dict]:
        """{appid: {"id", "name", "tags", "developers", "publishers"}} from one GetItems request (at most
        MAX_ITEMS ids): the store tags with their vote weights (the TAG_COUNT strongest) and the studio
        names. Apps the store does not know are absent."""
        ids = list(dict.fromkeys(valid_appid(a) for a in appids))[:MAX_ITEMS]
        if not ids:
            return {}
        request = {"ids": [{"appid": int(a)} for a in ids],
                   "context": {"language": "english", "country_code": "US"},
                   "data_request": {"include_tag_count": TAG_COUNT, "include_basic_info": True}}
        query = quote(json.dumps(request, separators=(",", ":")))
        body = self._json(f"{self.api_base}/IStoreBrowseService/GetItems/v1/?input_json={query}", cancel)
        response = body.get("response") if isinstance(body, dict) else None
        found = response.get("store_items") if isinstance(response, dict) else None
        out: dict[str, dict] = {}
        for entry in found if isinstance(found, list) else []:
            if isinstance(entry, dict) and entry.get("success") == 1:
                item = self._described(entry)
                if item["id"] in ids:
                    out[item["id"]] = item
        return out

    def similar(self, tagids, cancel=None, count: int = QUERY_COUNT) -> list[dict]:
        """Released games carrying every one of ``tagids``, the store's best sellers first (one
        IStoreQueryService/Query request), each described like :meth:`describe`."""
        tags = [int(t) for t in dict.fromkeys(str(t) for t in tagids) if _APPID.match(t)][:4]
        if not tags:
            return []
        request = {"query": {"start": 0, "count": max(1, min(int(count), QUERY_COUNT)), "sort": QUERY_SORT,
                             "filters": {"released_only": True, "type_filters": {"include_games": True},
                                         "tagids_must_match": [{"tagids": [t]} for t in tags]}},
                   "context": {"language": "english", "country_code": "US"},
                   "data_request": {"include_tag_count": TAG_COUNT, "include_basic_info": True}}
        query = quote(json.dumps(request, separators=(",", ":")))
        body = self._json(f"{self.api_base}/IStoreQueryService/Query/v1/?input_json={query}", cancel)
        response = body.get("response") if isinstance(body, dict) else None
        found = response.get("store_items") if isinstance(response, dict) else None
        out = []
        for entry in found if isinstance(found, list) else []:
            if isinstance(entry, dict) and entry.get("success") == 1:
                item = self._described(entry)
                if _APPID.match(item["id"]) and item["name"]:
                    out.append(item)
        return out

    # ---- #19: the whole store in one paged pass, and what the facets need of the matched apps ------

    def store_page(self, start: int, cancel=None, count: int | None = None) -> dict:
        """One page of every released game on Steam, app ids ascending (one Query request):
        {"total": int, "apps": [{"id", "name", "released", "reviews"}]} (``released``: first_release)."""
        count = PASS_COUNT if count is None else count
        request = {"query": {"start": max(0, int(start)), "count": max(1, int(count)), "sort": PASS_SORT,
                             "filters": {"released_only": True, "type_filters": {"include_games": True}}},
                   "context": {"language": "english", "country_code": "US"},
                   "data_request": {"include_release": True, "include_reviews": True}}
        query = quote(json.dumps(request, separators=(",", ":")))
        body = self._json(f"{self.api_base}/IStoreQueryService/Query/v1/?input_json={query}", cancel,
                          MAX_PAGE_BYTES)
        response = body.get("response") if isinstance(body, dict) else None
        if not isinstance(response, dict):
            raise GameDockError("Steam devolvió una respuesta no válida")
        total = (response.get("metadata") or {}).get("total_matching_records")
        apps = []
        for entry in response.get("store_items") or []:
            if not isinstance(entry, dict) or entry.get("success") != 1:
                continue
            appid = str(entry.get("appid") or entry.get("id") or "")
            name = " ".join(str(entry.get("name") or "").split())[:200]
            if _APPID.match(appid) and name:
                apps.append({"id": appid, "name": name, "released": first_release(entry.get("release")),
                             "reviews": _reviews(entry)["reviews"]})
        return {"total": total if isinstance(total, int) and total >= 0 else 0, "apps": apps,
                "ids": len(response.get("ids") or [])}

    def facets(self, appids, cancel=None) -> dict[str, dict]:
        """{appid: {"tags": [tagid], "weights": {tagid: weight}, "developers": [str], "publishers": [str],
        "released": int, "score", "percent", "reviews"}} of at most FACET_COUNT apps (one GetItems request):
        Steam's TAG_COUNT strongest tags in its order with their vote weights (what "Para ti" compares, #20),
        the studios, the first release and the review summary (score 0-9, % positive, count)."""
        ids = list(dict.fromkeys(valid_appid(a) for a in appids))[:FACET_COUNT]
        if not ids:
            return {}
        request = {"ids": [{"appid": int(a)} for a in ids],
                   "context": {"language": "english", "country_code": "US"},
                   "data_request": {"include_tag_count": TAG_COUNT, "include_basic_info": True,
                                    "include_release": True, "include_reviews": True}}
        query = quote(json.dumps(request, separators=(",", ":")))
        body = self._json(f"{self.api_base}/IStoreBrowseService/GetItems/v1/?input_json={query}", cancel,
                          MAX_PAGE_BYTES)
        response = body.get("response") if isinstance(body, dict) else None
        found = response.get("store_items") if isinstance(response, dict) else None
        out: dict[str, dict] = {}
        for entry in found if isinstance(found, list) else []:
            if not isinstance(entry, dict) or entry.get("success") != 1:
                continue
            item = self._described(entry)
            if item["id"] in ids:
                out[item["id"]] = {"tags": list(item["tags"]), "weights": dict(item["tags"]),
                                   "developers": item["developers"], "publishers": item["publishers"],
                                   "released": first_release(entry.get("release")), **_reviews(entry)}
        return out

    def tag_names(self, language: str, cancel=None) -> dict[str, str]:
        """{tagid: name} of every store tag in ``language`` ("spanish" or "english"; one keyless request)."""
        if language not in ("spanish", "english"):
            raise GameDockError("Idioma no válido")
        body = self._json(f"{self.store_base}/tagdata/populartags/{language}", cancel)
        out = {}
        for tag in body if isinstance(body, list) else []:
            if isinstance(tag, dict) and _APPID.match(str(tag.get("tagid", ""))) and isinstance(tag.get("name"), str):
                name = " ".join(tag["name"].split())[:60]
                if name:
                    out[str(tag["tagid"])] = name
        return out

    def _asset_url(self, assets: dict, *names: str) -> str:
        pattern = assets.get("asset_url_format")
        if not isinstance(pattern, str) or "${FILENAME}" not in pattern or pattern.startswith(("/", "http")):
            return ""
        for name in names:
            file = assets.get(name)
            if isinstance(file, str) and file and ".." not in file and not file.startswith("/"):
                url = f"{self.asset_base}/{pattern.replace('${FILENAME}', file)}"
                return url if self.usable_image_url(url) else ""
        return ""

    def usable_image_url(self, url: str) -> bool:
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        return (
            len(url) <= 500 and parts.scheme in ("http", "https") and parts.username is None
            and (parts.hostname or "").lower() in self.allowed_hosts
            and not any(c in url for c in ("\r", "\n", "\x00", " "))
        )

    def image(self, appid: str, sources, cancel=None) -> bytes | None:
        """The first of `sources` Steam serves: CDN file names or full image URLs.

        A file name is asked of the first CDN mirror; a 403/404 there is final for that name (the
        mirrors serve the same files), so the next source is tried. Only a transport failure (refused,
        reset, timed out) asks the next mirror. None when every source answers 403/404.
        """
        appid = valid_appid(appid)
        for source in sources:
            if "://" in source:
                if not self.usable_image_url(source):
                    continue
                urls = [source]
            else:
                urls = [f"{base}/{appid}/{source}" for base in self.cdn_bases]
            for index, url in enumerate(urls):
                try:
                    return self._get(url, MAX_IMAGE_BYTES, cancel, cdn=True)
                except catalog_http.HTTPStatusError as exc:
                    if exc.status not in (403, 404):
                        raise
                    break  # this file is not on Steam: next source
                except SteamUnavailable:
                    raise
                except GameDockError:
                    if index == len(urls) - 1:
                        raise
        return None

    def image_at(self, url: str, cancel=None) -> bytes:
        if not self.usable_image_url(url):
            raise GameDockError("La URL de la imagen no está permitida")
        return self._get(url, MAX_IMAGE_BYTES, cancel, cdn=True)
