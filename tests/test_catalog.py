"""Catalog index, search and on-demand details against a real local HTTP server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError


class Site:
    """Tiny real HTTP server. routes: path -> bytes | (status, headers, body) | callable(handler)."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.hits: list[str] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                site.hits.append(self.path)
                route = site.routes.get(self.path.split("?")[0])
                if route is None:
                    route = (404, {}, b"not found")
                if callable(route):
                    return route(self)
                if isinstance(route, (bytes, str)):
                    route = (200, {}, route)
                status, headers, body = route
                body = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                headers = {"Content-Type": "text/html", **headers}
                for key, value in headers.items():
                    self.send_header(key, value)
                if "Content-Length" not in headers:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def allow_loopback(monkeypatch):
    """Real validator, except 127.0.0.1 (the test server) counts as public."""
    real = catalog_http._is_public
    monkeypatch.setattr(catalog_http, "_is_public", lambda ip: ip == "127.0.0.1" or real(ip))


@pytest.fixture
def site_factory(allow_loopback):
    sites: list[Site] = []

    def make(routes):
        site = Site(routes)
        sites.append(site)
        return site

    yield make
    for site in sites:
        site.close()


def make_service(tmp_path, site: Site) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc.index_url = f"{site.base}/sitemap_index.xml"
    svc.allowed_hosts = {"127.0.0.1"}
    return svc


def urlset(*urls: str) -> str:
    rows = "".join(f"<url><loc>{u}</loc><lastmod>2023-11-30T07:54:48+00:00</lastmod></url>" for u in urls)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'


def sitemap_index(*urls: str) -> str:
    rows = "".join(f"<sitemap><loc>{u}</loc></sitemap>" for u in urls)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</sitemapindex>'


def basic_site(site_factory, *, second=None):
    holder = {}

    def routes():
        base = holder["site"].base
        return {
            "/sitemap_index.xml": sitemap_index(
                f"{base}/post-sitemap.xml", f"{base}/post-sitemap2.xml", f"{base}/page-sitemap.xml",
                "https://evil.example/post-sitemap9.xml",
            ),
            "/post-sitemap.xml": urlset(
                f"{base}/pentacore-free-download-vi1/",
                f"{base}/red-dead-redemption-2-download-vi512/",
                f"{base}/pentacore-free-download-vi1/",  # duplicate exact URL
                "https://evil.example/stolen-free-download/",  # off-host record
                f"{base}/search/?s=zelda",  # query/search route is never indexed
            ),
            "/post-sitemap2.xml": second or urlset(
                f"{base}/children-of-the-sun-rune-free-download/", f"{base}/100-percent_orange/"
            ),
            "/page-sitemap.xml": urlset(f"{base}/about/"),
        }

    site = site_factory({})
    holder["site"] = site
    site.routes.update(routes())
    return site


def test_check_url_rejects_dangerous_targets_without_patching():
    for url in (
        "http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest", "http://10.0.0.5/x",
        "http://192.168.1.1/x", "http://[::1]/x", "file:///etc/passwd", "ftp://example.com/x",
        "https://user:pw@example.com/x", "javascript:alert(1)", "https:///nohost",
    ):
        with pytest.raises(GameDockError):
            catalog_http.check_url(url)


def test_sync_indexes_distinct_on_host_pages_and_reports_truthful_counts(tmp_path, site_factory):
    site = basic_site(site_factory)
    svc = make_service(tmp_path, site)
    assert svc.stats() == {"indexed": 0, "last_sync": "", "complete": False}
    events = []
    result = svc.sync_index(progress=events.append)
    assert result["indexed"] == 4
    assert result["sitemaps_total"] == 2 and result["sitemaps_done"] == 2
    assert result["complete"] is False  # the off-host sitemap advertised by the index was refused
    assert any("evil.example" in e for e in result["errors"])
    assert events[-1]["phase"] == "index" and events[-1]["done"] == 2
    assert "/page-sitemap.xml" not in site.hits and "/about/" not in site.hits
    stats = svc.stats()
    assert stats["indexed"] == 4 and stats["last_sync"]


def test_sync_complete_when_every_advertised_sitemap_is_ok(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = urlset(f"{base}/a-free-download/", f"{base}/b-free-download/")
    svc = make_service(tmp_path, site)
    result = svc.sync_index()
    assert result == {"indexed": 2, "sitemaps_done": 1, "sitemaps_total": 1, "complete": True, "errors": [],
                      "changed_sitemaps": 1}  # the index gives no lastmod: the sitemap counts as changed
    assert svc.stats()["complete"] is True
    # survives a new service instance (durable) and a second sync does not duplicate
    again = make_service(tmp_path, site)
    assert again.stats()["indexed"] == 2
    assert again.sync_index()["indexed"] == 2


# #22: repack-games.com prints 14 spaces before <?xml in every sitemap since 2026-12 (measured with curl)
@pytest.mark.parametrize("prefix", [b" " * 14, b"\r\n\t ", b"\xef\xbb\xbf  \n"], ids=["spaces", "mixed", "bom"])
def test_sync_reads_sitemaps_with_whitespace_before_the_xml_declaration(tmp_path, site_factory, prefix):
    site = site_factory({})
    base = site.base
    xml = {"Content-Type": "text/xml; charset=UTF-8"}
    index = sitemap_index(f"{base}/post-sitemap.xml").replace('version="1.0"', 'version="1.0" encoding="UTF-8"')
    pages = urlset(f"{base}/a-free-download/", f"{base}/b-free-download/")
    site.routes["/sitemap_index.xml"] = (200, xml, prefix + index.encode())
    site.routes["/post-sitemap.xml"] = (200, xml, prefix + pages.encode())
    result = make_service(tmp_path, site).sync_index()
    assert result["errors"] == [] and result["complete"] is True and result["indexed"] == 2


def test_whitespace_before_a_dtd_does_not_let_it_through(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml", f"{base}/post-sitemap2.xml")
    hostile = ('<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY a "abcd">]>'
               f"<urlset><url><loc>{base}/&a;-free-download/</loc></url></urlset>")
    site.routes["/post-sitemap.xml"] = (200, {"Content-Type": "application/xml"}, b"    " + hostile.encode())
    site.routes["/post-sitemap2.xml"] = urlset(f"{base}/ok-free-download/")
    svc = make_service(tmp_path, site)
    result = svc.sync_index()
    assert result["complete"] is False and result["indexed"] == 1
    assert result["errors"] == ["post-sitemap.xml: XML con DTD o entidades rechazado"]
    assert svc.search("abcd")["matched"] == 0


@pytest.mark.parametrize("body", [b"   not xml", b"   ", b"  \x00<sitemapindex/>"], ids=["text", "blank", "nul"])
def test_whitespace_then_no_xml_is_still_invalid(tmp_path, site_factory, body):
    site = site_factory({"/sitemap_index.xml": (200, {"Content-Type": "text/xml"}, body)})
    with pytest.raises(GameDockError, match="XML no válido"):
        make_service(tmp_path, site).sync_index()


def test_partial_failure_keeps_earlier_batches_and_retry_completes(tmp_path, site_factory):
    site = basic_site(site_factory)
    site.routes["/sitemap_index.xml"] = sitemap_index(
        f"{site.base}/post-sitemap.xml", f"{site.base}/post-sitemap2.xml"
    )
    good = site.routes["/post-sitemap2.xml"]
    site.routes["/post-sitemap2.xml"] = (500, {}, b"boom")
    svc = make_service(tmp_path, site)
    first = svc.sync_index()
    assert first["indexed"] == 2 and first["sitemaps_done"] == 1 and first["complete"] is False
    assert first["errors"] and "post-sitemap2" in first["errors"][0]
    site.routes["/post-sitemap2.xml"] = good
    second = svc.sync_index()
    assert second["indexed"] == 4 and second["complete"] is True and second["errors"] == []
    # a later total failure never wipes what was indexed
    site.routes["/post-sitemap.xml"] = (500, {}, b"boom")
    site.routes["/post-sitemap2.xml"] = (500, {}, b"boom")
    third = svc.sync_index()
    assert third["indexed"] == 4 and third["complete"] is False
    assert svc.stats()["indexed"] == 4


def test_cancel_stops_between_sitemaps_but_keeps_saved_batch(tmp_path, site_factory):
    import threading as th

    site = basic_site(site_factory)
    site.routes["/sitemap_index.xml"] = sitemap_index(
        f"{site.base}/post-sitemap.xml", f"{site.base}/post-sitemap2.xml"
    )
    svc = make_service(tmp_path, site)
    cancel = th.Event()
    result = svc.sync_index(progress=lambda e: cancel.set() if e["done"] == 1 else None, cancel=cancel)
    assert result["sitemaps_done"] == 1 and result["complete"] is False
    assert result["indexed"] == 2
    assert "/post-sitemap2.xml" not in site.hits


def test_hostile_xml_entities_are_refused_and_do_not_crash(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml", f"{base}/post-sitemap2.xml")
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        f"<urlset><url><loc>&b;{base}/x/</loc></url></urlset>"
    )
    site.routes["/post-sitemap.xml"] = bomb
    site.routes["/post-sitemap2.xml"] = urlset(f"{base}/ok-free-download/")
    svc = make_service(tmp_path, site)
    result = svc.sync_index()
    assert result["indexed"] == 1 and result["complete"] is False
    assert any("post-sitemap.xml" in e for e in result["errors"])


def test_robots_disallow_stops_the_crawl_without_fetching_the_sitemaps(tmp_path, site_factory):
    site = site_factory({})
    site.routes["/robots.txt"] = (200, {"Content-Type": "text/plain"}, "User-agent: *\nDisallow: /post-sitemap\n")
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{site.base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = urlset(f"{site.base}/a-free-download/")
    svc = make_service(tmp_path, site)
    result = svc.sync_index()
    assert result["indexed"] == 0 and result["complete"] is False
    assert "/post-sitemap.xml" not in site.hits
    assert "robots" in result["errors"][0].lower()


def test_index_unreachable_raises_and_preserves_cache(tmp_path, site_factory):
    site = site_factory({"/sitemap_index.xml": (503, {}, b"down")})
    svc = make_service(tmp_path, site)
    with pytest.raises(GameDockError):
        svc.sync_index()
    assert svc.stats()["indexed"] == 0


def indexed_service(tmp_path, site_factory, names):
    site = site_factory({})
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{site.base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = urlset(*[f"{site.base}/{n}/" for n in names])
    svc = make_service(tmp_path, site)
    svc.sync_index()
    return svc, site


def test_search_is_literal_not_sql_wildcard_and_counts_come_from_sql(tmp_path, site_factory):
    svc, _ = indexed_service(
        tmp_path, site_factory, ["a-b-free-download", "axb-free-download", "100-percent-orange", "x_y-game", "xzy-game"]
    )
    assert svc.search("")["matched"] == 5
    assert svc.search("%")["matched"] == 0  # no title or slug contains a literal percent
    assert [i["title"] for i in svc.search("x_y")["items"]] == ["X_y Game"]
    assert svc.search("x_y")["indexed"] == 5
    assert svc.search("ORANGE 100")["matched"] == 1  # every word must match, case-insensitive
    assert svc.search("zzzz") == {"items": [], "matched": 0, "indexed": 5, "next_offset": None}


def test_search_pagination_is_bounded_and_deterministic(tmp_path, site_factory):
    names = [f"game-{i:03d}-free-download" for i in range(25)]
    svc, _ = indexed_service(tmp_path, site_factory, names)
    first = svc.search("game", limit=10)
    assert [i["title"] for i in first["items"]][0] == "Game 000"
    assert len(first["items"]) == 10 and first["matched"] == 25 and first["next_offset"] == 10
    last = svc.search("game", limit=10, offset=20)
    assert len(last["items"]) == 5 and last["next_offset"] is None
    seen = {i["id"] for i in first["items"]} | {i["id"] for i in svc.search("game", limit=10, offset=10)["items"]}
    assert len(seen) == 20
    assert len(svc.search("game", limit=10_000)["items"]) == 25  # clamped, still bounded
    assert svc.search("game", limit=0)["items"] == svc.search("game", limit=1)["items"]
    assert svc.search("game", offset=-5)["items"][0]["title"] == "Game 000"


def test_entries_are_unverified_index_pages_until_details(tmp_path, site_factory):
    svc, site = indexed_service(tmp_path, site_factory, ["pentacore-free-download-vi1", "red-dead-redemption-2-download-vi512"])
    entry = svc.search("pentacore")["items"][0]
    assert set(entry) == {
        "id", "url", "title", "title_verified", "lastmod", "details_loaded", "links",
        "description", "image_urls", "cover_path", "screenshot_paths",  # additive visual media keys
    }
    assert entry["description"] == "" and entry["image_urls"] == []
    assert entry["cover_path"] == "" and entry["screenshot_paths"] == []
    assert entry["title"] == "Pentacore" and entry["title_verified"] is False
    assert entry["details_loaded"] is False and entry["links"] == []
    assert entry["url"] == f"{site.base}/pentacore-free-download-vi1/"
    assert entry["lastmod"].startswith("2023-11-30")
    assert svc.get_entry(entry["id"]) == entry
    assert svc.search("red dead")["items"][0]["title"] == "Red Dead Redemption 2"
    with pytest.raises(GameDockError):
        svc.get_entry("nope")


ARTICLE = """<!doctype html><html><head><title>x</title><script>window.evil=1</script></head><body
onload="document.cookie='x'">
<div class="ad"><a class="gp-download-buttons" href="https://ads.example/outside-article">Ad</a></div>
<article>
 <h1>Pentacore <b>Free</b> Download (v1.2)<script>evil()</script></h1>
 <div id="single-share"><a class="pinbutton" href="https://pinterest.com/pin/create/?url=x">Pin</a></div>
 <a class="enjoy-css gp-download-buttons" href="https://datanodes.to/abc/Pentacore.zip">Download Here</a>
 <a class="gp-download-buttons enjoy-css" href="https://pixeldrain.com/u/kjQzs99y" onclick="steal()">Pixel</a>
 <a class="gp-download-buttons" href="javascript:alert(1)">XSS</a>
 <a class="gp-download-buttons" href="file:///etc/passwd">file</a>
 <a class="gp-download-buttons" href="https://datanodes.to/abc/Pentacore.zip">dup</a>
 <a class="gp-download-buttons" href="https://files.example/direct/game.7z">Direct</a>
 <div class="related"><a href="/other-game-free-download/">Other</a></div>
</article></body></html>"""


def test_details_fetches_real_h1_and_only_article_download_anchors(tmp_path, site_factory):
    svc, site = indexed_service(tmp_path, site_factory, ["pentacore-free-download-vi1"])
    site.routes["/pentacore-free-download-vi1/"] = ARTICLE
    entry_id = svc.search("pentacore")["items"][0]["id"]
    details = svc.details(entry_id)
    assert details["title"] == "Pentacore Free Download (v1.2)"
    assert details["title_verified"] is True and details["details_loaded"] is True
    assert [link["url"] for link in details["links"]] == [
        "https://datanodes.to/abc/Pentacore.zip",
        "https://pixeldrain.com/u/kjQzs99y",
        "https://files.example/direct/game.7z",
    ]
    by_host = {link["host"]: link for link in details["links"]}
    assert by_host["datanodes.to"]["automatic"] is False  # hosted page, not a direct file
    assert by_host["pixeldrain.com"]["automatic"] is True
    assert by_host["files.example"]["automatic"] is True
    assert all(set(link) == {"url", "label", "host", "automatic"} for link in details["links"])
    assert by_host["pixeldrain.com"]["label"] == "Pixel"
    # cached: get_entry needs no network and a fresh instance sees it
    assert svc.get_entry(entry_id) == details
    assert make_service(tmp_path, site).get_entry(entry_id)["links"] == details["links"]
    assert svc.search("pentacore")["items"][0]["title_verified"] is True
    assert svc.search("Free Download v1.2")["matched"] == 1  # real h1 is searchable now


def test_details_refuses_offsite_or_private_redirects_and_keeps_cache(tmp_path, site_factory):
    svc, site = indexed_service(tmp_path, site_factory, ["a-free-download", "b-free-download"])
    site.routes["/a-free-download/"] = (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b"")
    site.routes["/b-free-download/"] = (302, {"Location": "http://evil.example.invalid/x/"}, b"")
    for name in ("a-free-download", "b-free-download"):
        entry = next(i for i in svc.search(name.split("-")[0])["items"])
        with pytest.raises(GameDockError):
            svc.details(entry["id"])
        assert svc.get_entry(entry["id"])["details_loaded"] is False


def test_details_rejects_oversized_pages_and_missing_h1_keeps_unverified(tmp_path, site_factory, monkeypatch):
    svc, site = indexed_service(tmp_path, site_factory, ["big-free-download", "plain-free-download"])
    site.routes["/big-free-download/"] = b"<article>" + b"x" * 5000
    monkeypatch.setattr("gamedock.catalog.MAX_ARTICLE_BYTES", 1000)
    big = svc.search("big")["items"][0]
    with pytest.raises(GameDockError):
        svc.details(big["id"])
    site.routes["/plain-free-download/"] = "<article><p>no heading</p><a class='gp-download-buttons' href='https://x.example/a.zip'>d</a></article>"
    plain = svc.details(svc.search("plain")["items"][0]["id"])
    assert plain["title_verified"] is False and plain["title"] == "Plain"
    assert [link["url"] for link in plain["links"]] == ["https://x.example/a.zip"]


def test_entry_is_json_serializable(tmp_path, site_factory):
    svc, _ = indexed_service(tmp_path, site_factory, ["a-free-download"])
    json.dumps(svc.search("a"))


def test_search_route_is_skipped_but_a_game_slug_starting_with_search_is_kept(tmp_path, site_factory):
    # Real regression: the live sitemap lists the game page /search-free-download-vi1/
    svc, _ = indexed_service(tmp_path, site_factory, ["search-free-download-vi1", "search/zelda", "search"])
    assert [i["title"] for i in svc.search("")["items"]] == ["Search"]


def test_details_uses_the_real_h1_that_sits_outside_the_article_element(tmp_path, site_factory):
    # Real regression: on the live pages the h1 is in div.entry-top, a sibling before <article>
    svc, site = indexed_service(tmp_path, site_factory, ["pentacore-free-download-vi1"])
    site.routes["/pentacore-free-download-vi1/"] = (
        '<body><div class="entry-top"><h1>Pentacore Free Download</h1></div>'
        '<article><a class="enjoy-css gp-download-buttons" href="https://datanodes.to/x/P.zip">Download Here</a>'
        '<h2>Recommended</h2></article><footer><h1>Ad banner</h1></footer></body>'
    )
    details = svc.details(svc.search("pentacore")["items"][0]["id"])
    assert details["title"] == "Pentacore Free Download" and details["title_verified"] is True
    assert [link["host"] for link in details["links"]] == ["datanodes.to"]
