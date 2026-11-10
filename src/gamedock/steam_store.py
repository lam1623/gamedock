"""Steam store metadata and artwork for catalog games and library records (public, keyless endpoints).

Three kinds of request, measured on 2026-11-10 without any key: ``storesearch`` (match a game by its
title), ``appdetails`` (Spanish short description, genres, release date, screenshots) and the CDN
images (cover ``library_600x900.jpg`` or ``header.jpg``, hero ``library_hero.jpg``, ``logo.png``).

Every request goes through :mod:`catalog_http` (public addresses only, pinned connections, bounded
reads, one deadline, cancellable) and its final URL must stay on :data:`catalog_http.STEAM_HOSTS`.
A token bucket shared by the whole process paces Steam requests (about one per second, bursts of
four), and a 429 or 5xx answer stops every Steam request for :data:`COOLDOWN_SECONDS`. Downloaded
bytes are only returned; decoding, validation and caching stay in :mod:`catalog_media`.
"""
from __future__ import annotations

import html
import json
import re
import threading
import time
from urllib.parse import quote, urlsplit

from . import catalog_http, catalog_titles
from .catalog_http import Cancelled
from .errors import GameDockError

STORE_BASE = "https://store.steampowered.com"
CDN_BASES = (
    "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps",
    "https://cdn.cloudflare.steamstatic.com/steam/apps",
)
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # same bound as catalog_media.MAX_BYTES
RATE = 1.0  # requests per second, sustained
BURST = 4
COOLDOWN_SECONDS = 15 * 60.0  # after a 429 or 5xx answer
MAX_RESULTS = 25
MAX_SCREENSHOTS = 6
MAX_GENRES = 6
MAX_DESCRIPTION = 600
COVER = ("library_600x900.jpg", "header.jpg")
HERO = ("library_hero.jpg",)
LOGO = ("logo.png",)

# Store items that are not the game itself, refused unless the wanted title names them too.
_NOT_THE_GAME = re.compile(
    r"\b(?:soundtracks?|ost|dlc|demo|modeler|expansion|season\s+pass|artbook|art\s+book|playtest"
    r"|dedicated\s+server|sdk|editor|wallpapers?|bonus\s+content|upgrade|pack|prologue|benchmark)\b",
    re.IGNORECASE,
)
_APPID = re.compile(r"^\d{1,10}$")
_TAG = re.compile(r"<[^>]+>")


class SteamUnavailable(GameDockError):
    """Steam asked us to slow down (429) or failed (5xx): no request until the cooldown ends."""


class TokenBucket:
    """`rate` tokens per second up to `burst`; `take` waits for one, in short cancellable slices."""

    def __init__(self, rate: float = RATE, burst: int = BURST, clock=time.monotonic, sleep=time.sleep):
        self.rate = float(rate)
        self.burst = float(burst)
        self.tokens = float(burst)
        self.clock = clock
        self.sleep = sleep
        self.stamp = clock()
        self.lock = threading.Lock()

    def take(self, cancel: threading.Event | None = None) -> None:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            with self.lock:
                now = self.clock()
                self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
                self.stamp = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait = (1.0 - self.tokens) / self.rate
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


def valid_appid(appid) -> str:
    text = str(appid or "").strip()
    if not _APPID.match(text):
        raise GameDockError("Identificador de Steam no válido")
    return text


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


def match(items: list[dict], title: str, edition: str = "") -> dict | None:
    """The store item that is this game, or None.

    Exact normalized name first (`catalog_titles.game_key`), then the title plus its edition, then a
    store name that parses to the same game once its own edition is removed ("DOOM Eternal Deluxe
    Edition"). Soundtracks, DLC, demos, modelers, expansions and similar items are refused unless the
    title names them. Store order (relevance) breaks ties.
    """
    key = catalog_titles.game_key(title)
    if not key:
        return None
    usable = [item for item in items if _names_the_game(item["name"], title)]
    with_edition = catalog_titles.game_key(f"{title} {edition}") if edition else ""
    for test in (
        lambda item: catalog_titles.game_key(item["name"]) == key,
        lambda item: bool(with_edition) and catalog_titles.game_key(item["name"]) == with_edition,
        lambda item: catalog_titles.parse_title(item["name"])["key"] == key,
    ):
        for item in usable:
            if test(item):
                return item
    return None


class SteamStore:
    """Bounded, paced, allowlisted Steam client. Raises GameDockError, Cancelled or SteamUnavailable."""

    def __init__(self, *, store_base: str = STORE_BASE, cdn_bases=CDN_BASES, allowed_hosts=None,
                 bucket: TokenBucket | None = None, cooldown: _Cooldown | None = None):
        self.store_base = store_base.rstrip("/")
        self.cdn_bases = tuple(b.rstrip("/") for b in cdn_bases)
        self.allowed_hosts = frozenset(allowed_hosts if allowed_hosts is not None else catalog_http.STEAM_HOSTS)
        self.bucket = bucket or SHARED_BUCKET
        self.cooldown = cooldown or SHARED_COOLDOWN
        self.requests = 0  # made by this client (the live probe reads it)

    def _get(self, url: str, limit: int, cancel=None) -> bytes:
        if catalog_http.host_of(url) not in self.allowed_hosts:
            raise GameDockError("La dirección no pertenece a Steam")
        if self.cooldown.active():
            raise SteamUnavailable("Steam pidió esperar; se reintentará más tarde")
        self.bucket.take(cancel)
        self.requests += 1
        try:
            data, final = catalog_http.fetch_bytes(url, limit, cancel=cancel)
        except catalog_http.HTTPStatusError as exc:
            if exc.status == 429 or exc.status >= 500:
                self.cooldown.start(COOLDOWN_SECONDS)
                raise SteamUnavailable(f"Steam respondió HTTP {exc.status}; se reintentará más tarde") from exc
            raise
        if catalog_http.host_of(final) not in self.allowed_hosts:
            raise GameDockError("La respuesta salió de Steam")
        return data

    def _json(self, url: str, cancel=None):
        data = self._get(url, MAX_JSON_BYTES, cancel)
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
        """The first of `sources` Steam serves: CDN file names (tried on every CDN) or full image URLs.

        None when every source answers 403/404.
        """
        appid = valid_appid(appid)
        for source in sources:
            urls = [source] if "://" in source else [f"{base}/{appid}/{source}" for base in self.cdn_bases]
            for url in urls:
                if "://" in source and not self.usable_image_url(url):
                    continue
                try:
                    return self._get(url, MAX_IMAGE_BYTES, cancel)
                except catalog_http.HTTPStatusError as exc:
                    if exc.status not in (403, 404):
                        raise
        return None

    def image_at(self, url: str, cancel=None) -> bytes:
        if not self.usable_image_url(url):
            raise GameDockError("La URL de la imagen no está permitida")
        return self._get(url, MAX_IMAGE_BYTES, cancel)
