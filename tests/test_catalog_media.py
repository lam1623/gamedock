# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
"""Selected-page artwork: metadata discovery, additive migration and the safe local image cache.

Every server is a finite local HTTP server owned by the test (127.0.0.1 counts as public only
through the `allow_loopback` fixture); all state lives under pytest's tmp_path. No public host is
contacted and nothing touches the user's data root, games, prefixes or saves. Images are generated
in memory with QImage, so no binary fixture is committed.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QImageReader
from test_archives import good_zip, make_job
from test_catalog import (  # noqa: F401  (fixtures are re-exported on purpose)
    allow_loopback,
    indexed_service,
    make_service,
    site_factory,
)

from gamedock import catalog_media
from gamedock.catalog import CatalogService
from gamedock.catalog_http import Cancelled
from gamedock.errors import GameDockError
from gamedock.service import GameService

SLUG = "pentacore-free-download-vi1"
KEYS = ("description", "image_urls", "cover_path", "screenshot_paths")


def raster(width: int, height: int, fmt: str = "PNG", color: int = 0xFF3366AA) -> bytes:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(color)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, fmt, 90)
    return bytes(buffer.data())


def mono_png(width: int, height: int) -> bytes:
    """A tiny file whose header declares a huge canvas (1 bit per pixel compresses to almost nothing)."""
    image = QImage(width, height, QImage.Format.Format_Mono)
    image.fill(0)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(buffer.data())


def image_route(body: bytes, ctype: str = "image/png") -> tuple:
    return (200, {"Content-Type": ctype}, body)


def page(base: str, *, og: str = "", featured: str = "", gallery=(), extra_inside: str = "",
         extra_outside: str = "", intro: str = "Pentacore is a tense card roguelike about bargains and ruin.") -> str:
    shots = "".join(
        f'<dl class="gallery-item"><dt class="gallery-icon"><a><noscript><img src="{u}"></noscript>'
        f'<img src="data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%3E%3C/svg%3E" '
        f'class="lazyload" data-src="{u}"></a></dt></dl>'
        for u in gallery
    )
    og_tag = f'<meta property="og:image" content="{og}">' if og else ""
    hero = f'<div class="media-single-content"><img class="wp-post-image" src="{featured}"></div>' if featured else ""
    return f"""<!doctype html><html><head>{og_tag}<meta property="og:description" content="X Free Download Repack"></head>
<body><div class="entry-top"><h1>Pentacore Free Download</h1></div>
<article><div class="post">{hero}
<div class="entry"><img alt="Logo Image" src="{base}/wp-content/uploads/pentacore-logo.png">
<p>Pentacore Free Download PC Game in Direct Link and Torrent. Get it with pre-installed crack.</p>
<p>{intro}</p><p>Note:</p>
<div class="gallery">{shots}</div>{extra_inside}
<a class="enjoy-css gp-download-buttons" href="https://pixeldrain.com/u/abc">Download Here</a></div></div></article>
<aside class="sidebar"><img src="{base}/wp-content/uploads/recommended-100x60.jpg">
<img src="https://secure.gravatar.com/avatar/1234?s=32"></aside>{extra_outside}</body></html>"""


def media_service(tmp_path, site_factory, images: dict, **page_args):
    """Service over one indexed article whose images are served from `images` (path -> route)."""
    svc, site = indexed_service(tmp_path, site_factory, [SLUG])
    base = site.base
    for path, route in images.items():
        site.routes[path] = route
    site.routes[f"/{SLUG}/"] = page(base, **{k: (v(base) if callable(v) else v) for k, v in page_args.items()})
    entry_id = svc.search("pentacore")["items"][0]["id"]
    return svc, site, entry_id


def standard(tmp_path, site_factory, count=4):
    """cover + (count-1) gallery shots, each a distinct size so tests can tell them apart."""
    names = ["cover.jpg"] + [f"shot{i}.jpg" for i in range(1, count)]
    images = {f"/wp-content/uploads/{n}": image_route(raster(400 + 10 * i, 300, "JPEG"), "image/jpeg")
              for i, n in enumerate(names)}

    def build(base):
        return f"{base}/wp-content/uploads/cover.jpg"

    def gallery(base):
        return [f"{base}/wp-content/uploads/shot{i}.jpg" for i in range(1, count)]

    return media_service(tmp_path, site_factory, images, featured=build, gallery=gallery)


def wp_hits(site) -> list[str]:
    return [h for h in site.hits if h.startswith("/wp-content/")]


# ---- metadata -----------------------------------------------------------------------------------


def test_new_entries_carry_empty_media_defaults(tmp_path, site_factory):
    svc, _ = indexed_service(tmp_path, site_factory, [SLUG])
    entry = svc.search("")["items"][0]
    assert entry["description"] == "" and entry["image_urls"] == []
    assert entry["cover_path"] == "" and entry["screenshot_paths"] == []


def test_details_discovers_real_article_images_and_description_without_downloading_them(tmp_path, site_factory):
    svc, site, entry_id = media_service(
        tmp_path, site_factory, {},
        og=lambda b: f"{b}/wp-content/uploads/pentacore-hero.jpg",
        featured=lambda b: f"{b}/wp-content/uploads/pentacore-hero-830x268.jpg",
        gallery=lambda b: [f"{b}/wp-content/uploads/pentacore-1-1024x576.jpg",
                           f"{b}/wp-content/uploads/pentacore-2-1024x576.jpg"],
    )
    details = svc.details(entry_id)
    base = site.base
    assert details["image_urls"] == [
        f"{base}/wp-content/uploads/pentacore-hero.jpg",  # og:image is the full-size twin of the featured image
        f"{base}/wp-content/uploads/pentacore-1-1024x576.jpg",
        f"{base}/wp-content/uploads/pentacore-2-1024x576.jpg",
    ]
    assert details["description"] == "Pentacore is a tense card roguelike about bargains and ruin."
    assert details["cover_path"] == "" and details["screenshot_paths"] == []
    assert wp_hits(site) == []  # discovery alone never downloads an image
    assert svc.get_entry(entry_id)["image_urls"] == details["image_urls"]  # persisted
    assert details["title"] == "Pentacore Free Download" and details["links"][0]["host"] == "pixeldrain.com"


def test_details_ignores_logos_sidebar_recommendations_and_lazy_duplicates(tmp_path, site_factory):
    svc, site, entry_id = media_service(
        tmp_path, site_factory, {},
        gallery=lambda b: [f"{b}/wp-content/uploads/a.jpg", f"{b}/wp-content/uploads/a.jpg"],
        extra_outside=lambda b: f'<div class="recommended"><img src="{b}/wp-content/uploads/other-game.jpg"></div>',
    )
    urls = svc.details(entry_id)["image_urls"]
    assert urls == [f"{site.base}/wp-content/uploads/a.jpg"]  # no logo, sidebar, gravatar or duplicate


def test_details_skips_unsafe_and_non_raster_candidates_and_caps_at_four(tmp_path, site_factory):
    bad = (
        '<img src="data:image/png;base64,AAAA"><img src="blob:http://x/1"><img src="javascript:alert(1)">'
        '<img src="/wp-content/uploads/vector.svg"><img src="https://ads.example/banner.jpg">'
        '<img src="//evil.example/p.jpg"><img src="https://u:p@127.0.0.1/x.jpg">'
        '<img src="/wp-content/uploads/facebook-share.png"><img src="/wp-content/uploads/pixel-ad-1.gif">'
    )
    svc, site, entry_id = media_service(
        tmp_path, site_factory, {},
        gallery=lambda b: [f"{b}/wp-content/uploads/s{i}.jpg" for i in range(1, 8)],
        extra_inside=bad,
    )
    urls = svc.details(entry_id)["image_urls"]
    assert urls == [f"{site.base}/wp-content/uploads/s{i}.jpg" for i in range(1, 5)]
    assert all(u.startswith(site.base) and not u.endswith(".svg") for u in urls)


def test_description_is_bounded_plain_text_and_skips_boilerplate(tmp_path, site_factory):
    svc, _, entry_id = media_service(
        tmp_path, site_factory, {},
        intro='<b>Bold</b> text <script>evil()</script><a href="x">link</a> &amp; ' + "word " * 400,
    )
    description = svc.details(entry_id)["description"]
    assert description.startswith("Bold text link & word")
    assert "<" not in description and "evil" not in description and "Free Download" not in description
    assert 0 < len(description) <= catalog_media.MAX_DESCRIPTION


def test_parse_article_keeps_its_two_item_tuple(tmp_path, site_factory):
    title, links = CatalogService._parse_article(page("http://x.example").encode())
    assert title == "Pentacore Free Download"
    assert [link["host"] for link in links] == ["pixeldrain.com"]


def test_details_without_any_image_has_empty_media_and_still_succeeds(tmp_path, site_factory):
    svc, _, entry_id = media_service(tmp_path, site_factory, {})
    details = svc.details(entry_id)
    assert details["image_urls"] == [] and details["details_loaded"] is True
    assert svc.artwork(entry_id)["cover_path"] == ""


# ---- migration ----------------------------------------------------------------------------------

OLD_SCHEMA = """
CREATE TABLE entries (id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
    title_verified INTEGER NOT NULL DEFAULT 0, lastmod TEXT NOT NULL DEFAULT '',
    details_loaded INTEGER NOT NULL DEFAULT 0, links TEXT NOT NULL DEFAULT '[]', search TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE jobs (id TEXT PRIMARY KEY, entry_id TEXT NOT NULL, title TEXT NOT NULL, source_url TEXT NOT NULL,
    mirror_url TEXT NOT NULL, status TEXT NOT NULL, bytes_done INTEGER NOT NULL DEFAULT 0, bytes_total INTEGER,
    archive_path TEXT NOT NULL DEFAULT '', extracted_dir TEXT NOT NULL DEFAULT '',
    executables TEXT NOT NULL DEFAULT '[]', game_id TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '', owner_pid INTEGER NOT NULL DEFAULT 0, owner_start TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE registrations (job_id TEXT NOT NULL, exe TEXT NOT NULL, game_id TEXT NOT NULL,
    PRIMARY KEY (job_id, exe));
"""


def test_old_database_is_migrated_without_losing_pages_or_jobs(tmp_path):
    root = tmp_path / "data" / "catalog"
    root.mkdir(parents=True)
    conn = sqlite3.connect(root / "catalog.sqlite3")
    conn.executescript(OLD_SCHEMA)
    conn.execute("INSERT INTO entries VALUES ('e1','https://repack-games.com/a-free-download/','A',1,'2024',1,"
                 "'[{\"url\":\"https://x.example/a.zip\",\"label\":\"d\",\"host\":\"x.example\",\"automatic\":true}]','a')")
    conn.execute("INSERT INTO entries (id,url,title,search) VALUES ('e2','https://repack-games.com/b/','B','b')")
    conn.execute("INSERT INTO meta VALUES ('complete','1')")
    conn.execute("INSERT INTO jobs (id,entry_id,title,source_url,mirror_url,status,created,updated) "
                 "VALUES ('j1','e1','A','https://repack-games.com/a-free-download/','https://x.example/a.zip',"
                 "'downloaded',1.0,2.0)")
    conn.commit()
    conn.close()
    for _ in range(2):  # opening again must be idempotent
        svc = CatalogService(tmp_path / "data")
        entry = svc.get_entry("e1")
        assert entry["title"] == "A" and entry["details_loaded"] is True and len(entry["links"]) == 1
        assert entry["description"] == "" and entry["image_urls"] == []
        assert entry["cover_path"] == "" and entry["screenshot_paths"] == []
        assert svc.get_entry("e2")["title"] == "B"
        assert svc.stats()["indexed"] == 2 and svc.stats()["complete"] is True
        assert [j["id"] for j in svc.list_jobs()] == ["j1"] and svc.get_job("j1")["status"] == "downloaded"


def test_migrated_loaded_entry_rediscovers_media_on_artwork(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    svc.details(entry_id)
    with svc.store.write() as conn:  # an entry loaded before this feature had no media discovery
        conn.execute("UPDATE entries SET media_loaded=0, image_urls='[]' WHERE id=?", (entry_id,))
    before = site.hits.count(f"/{SLUG}/")
    entry = svc.artwork(entry_id)
    assert site.hits.count(f"/{SLUG}/") == before + 1
    assert entry["cover_path"] and os.path.isfile(entry["cover_path"])


# ---- artwork ------------------------------------------------------------------------------------


def decode(path: str) -> QImage:
    image = QImage(path)
    assert not image.isNull()
    return image


def test_artwork_caches_a_validated_cover_and_reuses_it_without_network(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=3)
    entry = svc.artwork(entry_id)
    cover = entry["cover_path"]
    assert entry["screenshot_paths"] == []  # screenshots only on demand
    assert os.path.isabs(cover) and os.path.isfile(cover) and not os.path.islink(cover)
    assert os.path.realpath(cover).startswith(str(svc.root.resolve() / "art") + os.sep)
    image = decode(cover)
    assert (image.width(), image.height()) == (400, 300)
    assert wp_hits(site) == ["/wp-content/uploads/cover.jpg"]
    hits = list(site.hits)
    again = svc.artwork(entry_id)
    assert again == entry and site.hits == hits  # cached: no network at all
    fresh = CatalogService(tmp_path / "data")
    fresh.allowed_hosts = svc.allowed_hosts
    assert fresh.artwork(entry_id)["cover_path"] == cover and site.hits == hits
    assert fresh.get_entry(entry_id)["cover_path"] == cover  # plain reads see the cache


def test_artwork_loads_details_only_when_needed(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    assert svc.get_entry(entry_id)["details_loaded"] is False
    entry = svc.artwork(entry_id)
    assert entry["details_loaded"] is True and entry["title_verified"] is True and entry["links"]
    assert site.hits.count(f"/{SLUG}/") == 1
    svc.artwork(entry_id)
    assert site.hits.count(f"/{SLUG}/") == 1


def test_artwork_scales_large_images_to_the_desktop_maximum(tmp_path, site_factory):
    images = {"/wp-content/uploads/big.jpg": image_route(raster(2400, 1200, "JPEG"), "image/jpeg")}
    svc, _, entry_id = media_service(tmp_path, site_factory, images,
                                     featured=lambda b: f"{b}/wp-content/uploads/big.jpg")
    image = decode(svc.artwork(entry_id)["cover_path"])
    assert max(image.width(), image.height()) == catalog_media.MAX_EDGE == 1600
    assert (image.width(), image.height()) == (1600, 800)


def test_screenshots_are_opt_in_capped_at_three_and_cached(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=6)  # page lists 6, only 4 are kept
    assert len(svc.details(entry_id)["image_urls"]) == 4
    assert svc.artwork(entry_id)["screenshot_paths"] == []
    assert len(wp_hits(site)) == 1
    entry = svc.artwork(entry_id, screenshots=True)
    assert entry["cover_path"] and len(entry["screenshot_paths"]) == 3
    assert len(set(entry["screenshot_paths"]) | {entry["cover_path"]}) == 4
    assert all(os.path.isfile(p) and not os.path.islink(p) for p in entry["screenshot_paths"])
    assert sorted(wp_hits(site)) == sorted(f"/wp-content/uploads/{n}.jpg" for n in ("cover", "shot1", "shot2", "shot3"))
    hits = list(site.hits)
    assert svc.artwork(entry_id, screenshots=True) == entry and site.hits == hits
    assert svc.artwork(entry_id)["screenshot_paths"] == entry["screenshot_paths"]  # cached shots stay visible


def test_a_missing_screenshot_does_not_lose_the_cover_or_the_other_shots(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=3)
    del site.routes["/wp-content/uploads/shot1.jpg"]
    entry = svc.artwork(entry_id, screenshots=True)
    assert entry["cover_path"] and len(entry["screenshot_paths"]) == 1


def test_deleted_cache_file_is_hidden_and_downloaded_again(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    cover = svc.artwork(entry_id)["cover_path"]
    os.unlink(cover)
    assert svc.get_entry(entry_id)["cover_path"] == ""
    assert svc.artwork(entry_id)["cover_path"] == cover and os.path.isfile(cover)
    assert len(wp_hits(site)) == 2


def non_images(base) -> dict:
    return {
        "/wp-content/uploads/html.png": (200, {"Content-Type": "image/png"}, b"<!doctype html><html>x</html>"),
        "/wp-content/uploads/vector.png": (200, {"Content-Type": "image/svg+xml"},
                                           b'<svg xmlns="http://www.w3.org/2000/svg"><script>x</script></svg>'),
        "/wp-content/uploads/broken.png": (200, {}, raster(50, 50)[:60]),
        "/wp-content/uploads/garbage.png": (200, {}, b"\x89PNG\r\n\x1a\n" + b"\x00" * 64),
        "/wp-content/uploads/missing.png": (404, {}, b"no"),
        "/wp-content/uploads/huge.png": (200, {}, b"\x89PNG\r\n\x1a\n" + b"\x00" * (4 * 1024 * 1024 + 10)),
        "/wp-content/uploads/canvas.png": (200, {}, mono_png(5000, 5000)),  # 25 Mpx declared in the header
        "/wp-content/uploads/private.png": (302, {"Location": "http://169.254.169.254/latest/x.png"}, b""),
        "/wp-content/uploads/offsite.png": (302, {"Location": "http://evil.example.invalid/x.png"}, b""),
    }


@pytest.mark.parametrize("name", ["html", "vector", "broken", "garbage", "missing", "huge", "canvas",
                                  "private", "offsite"])
def test_bad_images_are_non_fatal_leave_no_files_and_keep_title_and_mirrors(tmp_path, site_factory, name):
    svc, site, entry_id = media_service(tmp_path, site_factory, {},
                                        featured=lambda b: f"{b}/wp-content/uploads/{name}.png")
    site.routes.update(non_images(site.base))
    entry = svc.artwork(entry_id)
    assert entry["cover_path"] == "" and entry["screenshot_paths"] == []
    assert entry["title"] == "Pentacore Free Download" and entry["title_verified"] is True
    assert [link["host"] for link in entry["links"]] == ["pixeldrain.com"]
    assert entry["image_urls"] == [f"{site.base}/wp-content/uploads/{name}.png"]
    art = svc.root / "art"
    assert not art.exists() or [p for p in art.rglob("*") if p.is_file()] == []


def test_pixel_header_gate_runs_before_any_full_decode(tmp_path, site_factory, monkeypatch):
    class Guard(QImageReader):
        def read(self, *args):
            raise AssertionError("full decode attempted for an over-limit canvas")

    monkeypatch.setattr(catalog_media, "QImageReader", Guard)
    svc, site, entry_id = media_service(tmp_path, site_factory, {},
                                        featured=lambda b: f"{b}/wp-content/uploads/canvas.png")
    site.routes.update(non_images(site.base))
    assert svc.artwork(entry_id)["cover_path"] == ""


def test_a_tampered_stored_url_to_a_private_target_is_refused(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    svc.details(entry_id)
    with svc.store.write() as conn:
        conn.execute("UPDATE entries SET image_urls=? WHERE id=?",
                     ('["http://169.254.169.254/latest/meta.png", "file:///etc/passwd"]', entry_id))
    entry = svc.artwork(entry_id, screenshots=True)
    assert entry["cover_path"] == "" and entry["screenshot_paths"] == []
    assert wp_hits(site) == []


def test_robots_disallowed_images_are_not_fetched(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    site.routes["/robots.txt"] = "User-agent: *\nDisallow: /wp-content/\n"
    svc._robots.clear()  # the sync already cached "no robots.txt"; this is the cache expiring
    entry = svc.artwork(entry_id)
    assert entry["cover_path"] == "" and entry["title_verified"] is True
    assert wp_hits(site) == []


def test_failed_cover_is_not_hammered_until_the_cooldown_passes(tmp_path, site_factory, monkeypatch):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    good = site.routes["/wp-content/uploads/cover.jpg"]
    site.routes["/wp-content/uploads/cover.jpg"] = (500, {}, b"boom")
    assert svc.artwork(entry_id)["cover_path"] == ""
    assert svc.artwork(entry_id)["cover_path"] == ""
    assert len(wp_hits(site)) == 1  # second call inside the cooldown made no request
    site.routes["/wp-content/uploads/cover.jpg"] = good
    monkeypatch.setattr(catalog_media, "RETRY_SECONDS", 0.0)
    assert os.path.isfile(svc.artwork(entry_id)["cover_path"])


def test_symlinked_cache_directories_and_targets_are_never_followed(tmp_path, site_factory, monkeypatch):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("keep")
    (svc.root / "art").mkdir(parents=True, exist_ok=True)
    (svc.root / "art" / entry_id).symlink_to(outside, target_is_directory=True)
    assert svc.artwork(entry_id)["cover_path"] == ""  # a planted directory link is refused, not followed
    assert sorted(p.name for p in outside.iterdir()) == ["victim.txt"]
    (svc.root / "art" / entry_id).unlink()
    (svc.root / "art" / entry_id).mkdir()
    for name in ("cover.jpg", "cover.png"):  # planted file links are replaced, never written through
        (svc.root / "art" / entry_id / name).symlink_to(victim)
    before = len(wp_hits(site))
    monkeypatch.setattr(catalog_media, "RETRY_SECONDS", 0.0)
    entry = svc.artwork(entry_id)
    assert victim.read_text() == "keep"
    assert len(wp_hits(site)) > before
    assert entry["cover_path"] and not os.path.islink(entry["cover_path"])
    assert decode(entry["cover_path"]).width() == 400


def test_cancel_before_start_raises_promptly_and_touches_no_network(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    cancel = threading.Event()
    cancel.set()
    hits = list(site.hits)
    with pytest.raises(GameDockError, match="Cancelado"):
        svc.artwork(entry_id, cancel=cancel)
    assert site.hits == hits and svc.get_entry(entry_id)["cover_path"] == ""


def test_cancel_during_a_stalled_image_propagates_and_keeps_fetched_details(tmp_path, site_factory):
    release = threading.Event()

    def stall(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "image/png")
        handler.send_header("Content-Length", "1000000")
        handler.end_headers()
        handler.wfile.write(b"\x89PNG\r\n\x1a\n")
        handler.wfile.flush()
        release.wait(10)

    svc, site, entry_id = media_service(tmp_path, site_factory, {"/wp-content/uploads/slow.png": stall},
                                        featured=lambda b: f"{b}/wp-content/uploads/slow.png")
    cancel = threading.Event()
    threading.Timer(0.6, cancel.set).start()
    started = time.monotonic()
    try:
        with pytest.raises(Cancelled):  # GameDockError and Cancelled are both honoured
            svc.artwork(entry_id, cancel=cancel)
    finally:
        release.set()
    assert time.monotonic() - started < 5
    entry = svc.get_entry(entry_id)
    assert entry["title_verified"] is True and entry["links"] and entry["cover_path"] == ""
    art = svc.root / "art"
    assert not art.exists() or [p for p in art.rglob("*") if p.is_file()] == []


def test_cancel_between_images_stops_the_remaining_screenshots(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=4)
    cancel = threading.Event()
    served = site.routes["/wp-content/uploads/cover.jpg"]

    def cover_then_cancel(handler):
        cancel.set()
        status, headers, body = served
        handler.send_response(status)
        handler.send_header("Content-Type", "image/jpeg")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    site.routes["/wp-content/uploads/cover.jpg"] = cover_then_cancel
    with pytest.raises(GameDockError):
        svc.artwork(entry_id, screenshots=True, cancel=cancel)
    assert [h for h in wp_hits(site) if "shot" in h] == []


# ---- registration keeps the downloaded cover ----------------------------------------------------


def registered_job(svc, entry_id):
    """A downloaded, extracted job that belongs to `entry_id` (no network, nothing is executed)."""
    job_id, _dir, _archive = make_job(svc, good_zip())
    with svc.store.write() as conn:
        conn.execute("UPDATE jobs SET entry_id=? WHERE id=?", (entry_id, job_id))
    job = svc.extract(job_id)
    return job, next(p for p in job["executables"] if p.endswith("Game/Game.exe"))


def test_registration_retains_the_validated_cached_cover_without_network(tmp_path, site_factory):
    svc, site, entry_id = standard(tmp_path, site_factory, count=1)
    cover = svc.artwork(entry_id)["cover_path"]
    original = tmp_path / "original.exe"
    original.write_bytes(b"MZ untouched local original")
    library = GameService(tmp_path / "library")
    existing = library.add_game({"name": "Existing local fixture", "exe": str(original)})
    job, exe = registered_job(svc, entry_id)
    hits = list(site.hits)
    game = svc.register(job["id"], exe, library)
    assert game["cover_path"] == cover and library.get_game(game["id"])["cover_path"] == cover
    assert os.path.isfile(cover) and site.hits == hits  # registration fetched nothing
    assert svc.register(job["id"], exe, library)["id"] == game["id"]  # idempotent
    assert len(library.list_games()) == 2
    assert library.get_game(existing["id"])["cover_path"] == ""  # no blanket update of other games
    assert original.read_bytes() == b"MZ untouched local original"


def test_registration_without_cached_art_or_with_an_unknown_entry_has_no_cover(tmp_path, site_factory):
    svc, _site, entry_id = standard(tmp_path, site_factory, count=1)  # art never downloaded
    library = GameService(tmp_path / "library")
    job, exe = registered_job(svc, entry_id)
    assert svc.register(job["id"], exe, library)["cover_path"] == ""
    orphan, orphan_exe = registered_job(svc, "no-such-entry")
    assert svc.register(orphan["id"], orphan_exe, library)["cover_path"] == ""
    assert len(library.list_games()) == 2
