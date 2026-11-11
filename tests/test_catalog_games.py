"""Catalog games: pages grouped into games, grouped search, game pages, versions, update detection.

Pages are written through the real sitemap path (a local http.server, see test_catalog) or through
CatalogService._save_batch, which is what sync_index calls per sitemap. No public host is contacted.
"""
# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
from __future__ import annotations

import json
import sqlite3
import time

import pytest
from test_catalog import (  # noqa: F401  (fixtures are re-exported on purpose)
    allow_loopback,
    make_service,
    site_factory,
    sitemap_index,
)

from gamedock import catalog, catalog_titles
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

SITE = "https://repack-games.com/"

# real slugs of the owner's catalog (2026-11-10 snapshot), with their sitemap lastmod
PAGES = [
    ("007-first-light-hypervisor-p2p-free-download", "2026-05-26T19:01:01+00:00"),
    ("007-first-light-v1-0-1-hypervisor-p2p-free-download", "2026-05-30T01:30:26+00:00"),
    ("007-first-light-build-23531465-hypervisor-p2p-free-download", "2026-06-06T07:07:31+00:00"),
    ("007-first-light-deluxe-edition-v1-1-1-free-download", "2026-08-31T19:30:29+00:00"),
    ("007-first-light-build-23685521-hypervisor-p2p-free-download", "2026-10-30T06:25:27+00:00"),
    ("james-bond-007-blood-stone-free-download-vi12", "2023-12-17T08:57:56+00:00"),
    ("satisfactory-free-download", "2025-09-10T10:00:00+00:00"),
    ("satisfactory-v1-1-1-0-p2p-free-download", "2025-06-01T10:00:00+00:00"),
    ("027-tenoke-free-download", "2026-01-02T03:04:05+00:00"),
    ("elin-build-20335648-free-download", "2026-08-27T11:16:24+00:00"),
    ("elin-build-20335648-free-download-2", "2026-08-27T11:16:24+00:00"),
    ("elin-build-23279836-free-download", "2026-10-22T09:00:00+00:00"),
    ("hollow-knight-free-download", "2024-01-01T00:00:00+00:00"),
    ("hollow-knight-silksong-v1-0-28324-p2p-free-download", "2025-09-05T00:00:00+00:00"),
]


def seeded(tmp_path, pages=PAGES) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc._save_batch([(SITE + slug + "/", lastmod) for slug, lastmod in pages])
    return svc


def entry_id(svc, slug) -> str:
    with svc.store.connect() as conn:
        return conn.execute("SELECT id FROM entries WHERE url=?", (SITE + slug + "/",)).fetchone()["id"]


def titles(result) -> list[str]:
    return [card["title"] for card in result["items"]]


def test_search_games_groups_pages_into_games_with_the_contract_card(tmp_path):
    svc = seeded(tmp_path)
    result = svc.search_games("007")
    assert result["total"] == 2
    card = next(c for c in result["items"] if c["key"] == "007firstlight")
    assert set(card) == {"key", "title", "latest_label", "latest_date", "versions", "cover_path", "art_state",
                         "installed_game_id", "update_available"}
    assert card["title"] == "007 First Light"
    assert card["versions"] == 5
    assert card["latest_date"] == "2026-10-30" and card["latest_label"] == "Build 23685521"
    assert card["cover_path"] == "" and card["art_state"] == "unknown"
    assert card["installed_game_id"] == "" and card["update_available"] is False
    assert svc.search_games("")["total"] == 7  # 14 pages, 7 games
    json.dumps(result)


def test_sort_recent_and_az_offset_and_limit(tmp_path):
    svc = seeded(tmp_path)
    recent = svc.search_games("", sort="recent")
    # "recent" follows each game's latest release date; Satisfactory's latest release is now its versioned page
    # (2025-06-01), not the unversioned page re-dated 2025-09-10
    assert titles(recent)[:4] == ["007 First Light", "Elin", "027", "Hollow Knight Silksong"]
    az = svc.search_games("", sort="az")
    assert titles(az) == sorted(titles(az), key=str.casefold)
    page = svc.search_games("", sort="az", offset=2, limit=2)
    assert page["total"] == 7 and titles(page) == titles(az)[2:4]
    assert svc.search_games("", limit=0)["items"] == svc.search_games("", limit=1)["items"]
    assert len(svc.search_games("", limit=10_000)["items"]) == 7
    assert titles(svc.search_games("", offset=-3)) == titles(recent)
    with pytest.raises(GameDockError):
        svc.search_games("", sort="popular")
    with pytest.raises(GameDockError):
        svc.search_games("", filter="mine")


def test_search_is_literal_and_every_word_must_match(tmp_path):
    svc = seeded(tmp_path)
    assert titles(svc.search_games("satis")) == ["Satisfactory"]
    assert titles(svc.search_games("LIGHT first")) == ["007 First Light"]
    assert svc.search_games("%")["total"] == 0
    assert svc.search_games("_")["total"] == 0
    assert titles(svc.search_games("hollow knight", sort="az")) == ["Hollow Knight", "Hollow Knight Silksong"]


def test_get_game_lists_every_version_newest_first_without_network(tmp_path):
    svc = seeded(tmp_path)
    game = svc.get_game("007firstlight")
    for field in ("description", "hero_path", "logo_path", "screenshot_paths", "art_appid", "genres",
                  "release_date", "versions"):
        assert field in game
    labels = [v["label"] for v in game["versions"]]
    # across schemes the dated evidence decides (#16): v1.1.1 (2026-08-31) is newer than Build 23531465
    # (2026-06-06); inside each scheme the value order holds; the page naming no release comes last
    assert labels == ["Build 23685521", "v1.1.1 Deluxe Edition", "Build 23531465", "v1.0.1", ""]
    first = game["versions"][0]
    assert set(first) == {"entry_id", "url", "label", "version", "edition", "group", "date", "details_loaded",
                          "links", "recommended_link"}
    assert first["group"] == "HYPERVISOR-P2P" and first["date"] == "2026-10-30"
    assert first["details_loaded"] is False and first["links"] == [] and first["recommended_link"] == ""
    assert game["versions"][1]["edition"] == "Deluxe Edition" and game["versions"][1]["version"] == "1.1.1"
    with pytest.raises(GameDockError):
        svc.get_game("nope")
    for bad in ("", None, "Not A Key", "x" * 400, "a\nb"):
        with pytest.raises(GameDockError):
            svc.get_game(bad)


def test_same_lastmod_falls_back_to_the_version(tmp_path):
    svc = seeded(tmp_path, [
        ("tiny-game-v1-9-free-download", "2026-08-27T11:16:24+00:00"),
        ("tiny-game-v1-10-free-download", "2026-08-27T11:16:24+00:00"),
        ("tiny-game-v1-2-free-download", "2026-08-27T11:16:24+00:00"),
    ])
    assert svc.get_game("tinygame")["latest_label"] == "v1.10"
    assert [v["label"] for v in svc.get_game("tinygame")["versions"]] == ["v1.10", "v1.9", "v1.2"]


def test_grouping_is_lazy_never_in_init_and_runs_once(tmp_path):
    svc = seeded(tmp_path)  # _save_batch parses each page, but nothing is grouped yet
    with svc.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 0
    fresh = CatalogService(tmp_path / "data")
    with fresh.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 0
    assert fresh.search_games("")["total"] == 7
    assert fresh.store.meta("games_parser") == catalog._grouping_stamp()


def test_an_old_database_is_migrated_then_backfilled_on_the_first_grouped_call(tmp_path):
    root = tmp_path / "data" / "catalog"
    root.mkdir(parents=True)
    conn = sqlite3.connect(root / "catalog.sqlite3")  # the schema of the build the owner runs today
    conn.executescript(
        "CREATE TABLE entries (id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,"
        " title_verified INTEGER NOT NULL DEFAULT 0, lastmod TEXT NOT NULL DEFAULT '',"
        " details_loaded INTEGER NOT NULL DEFAULT 0, links TEXT NOT NULL DEFAULT '[]', search TEXT NOT NULL);"
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "INSERT INTO meta VALUES ('complete', '1'), ('last_sync', '2026-11-02T23:28:57+00:00');"
    )
    conn.executemany(
        "INSERT INTO entries (id, url, title, title_verified, lastmod, search) VALUES (?, ?, ?, ?, ?, ?)",
        [("a1", SITE + "satisfactory-free-download/", "Satisfactory Free Download (v1.2.3.1hf + Co-op)", 1,
          "2025-09-10T10:00:00+00:00", "x"),
         ("a2", SITE + "satisfactory-v1-1-1-0-p2p-free-download/", "Satisfactory V1 1 1 0 P2p", 0,
          "2025-06-01T10:00:00+00:00", "x")],
    )
    conn.commit()
    conn.close()
    svc = CatalogService(tmp_path / "data")
    assert svc.stats()["indexed"] == 2
    game = svc.get_game("satisfactory")
    assert game["versions"][0]["label"] == "v1.2.3.1hf" and game["versions"][1]["group"] == "P2P"


def test_a_parser_change_reparses_and_regroups_lazily(tmp_path, monkeypatch):
    svc = seeded(tmp_path)
    assert svc.search_games("")["total"] == 7
    monkeypatch.setattr(catalog_titles, "PARSER_VERSION", catalog_titles.PARSER_VERSION + 1)
    real = catalog_titles.parse_entry

    def merge_hollow(title, url, verified):
        parsed = real(title, url, verified)
        if parsed["key"].startswith("hollowknight"):
            parsed.update(key="hollowknight", game="Hollow Knight")
        return parsed

    monkeypatch.setattr(catalog_titles, "parse_entry", merge_hollow)
    fresh = CatalogService(tmp_path / "data")
    assert fresh.search_games("")["total"] == 6
    assert fresh.get_game("hollowknight")["versions"][0]["label"] == "v1.0.28324"
    with pytest.raises(GameDockError):
        fresh.get_game("hollowknightsilksong")  # its pages moved: the stale game row is gone


def test_new_pages_from_sync_join_their_game_immediately(tmp_path, site_factory):
    site = site_factory({})
    base = site.base

    def urlset(*rows):
        body = "".join(f"<url><loc>{base}/{slug}/</loc><lastmod>{lastmod}</lastmod></url>" for slug, lastmod in rows)
        return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'

    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = urlset(*PAGES[:5])
    svc = make_service(tmp_path, site)
    assert svc.sync_index()["complete"]
    before = svc.get_game("007firstlight")
    assert before["versions"][0]["label"] == "Build 23685521" and len(before["versions"]) == 5
    site.routes["/post-sitemap.xml"] = urlset(*PAGES[:5], ("007-first-light-v1-4-0-p2p-free-download",
                                                            "2026-11-09T00:00:00+00:00"),
                                              ("brand-new-game-tenoke-free-download", "2026-11-09T01:00:00+00:00"))
    svc.sync_index()
    after = svc.get_game("007firstlight")
    assert len(after["versions"]) == 6 and after["latest_label"] == "v1.4.0"
    assert svc.search_games("", sort="recent")["items"][0]["title"] == "Brand New Game"


def test_a_verified_heading_regroups_its_page(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    site.routes["/post-sitemap.xml"] = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{base}/the-odd-slug-free-download/</loc><lastmod>2026-01-01</lastmod></url>"
        f"<url><loc>{base}/real-name-v1-0-free-download/</loc><lastmod>2025-01-01</lastmod></url></urlset>"
    )
    site.routes["/the-odd-slug-free-download/"] = (
        "<h1>Real Name Free Download (v2.0)</h1><article><p>body</p></article>"
    )
    svc = make_service(tmp_path, site)
    svc.sync_index()
    assert svc.search_games("")["total"] == 2
    odd = svc.get_game("theoddslug")["versions"][0]["entry_id"]
    svc.details(odd)
    assert svc.search_games("")["total"] == 1
    game = svc.get_game("realname")
    assert game["title"] == "Real Name" and [v["label"] for v in game["versions"]] == ["v2.0", "v1.0"]


def test_set_library_drives_installed_and_update_badges_and_filters(tmp_path):
    svc = seeded(tmp_path)
    old_007 = entry_id(svc, "007-first-light-deluxe-edition-v1-1-1-free-download")
    latest_sat = entry_id(svc, "satisfactory-free-download")
    svc.set_library([
        {"id": "g-007", "name": "007 First Light", "source_key": "007firstlight", "source_entry_id": old_007,
         "installed_label": "v1.1.1"},
        {"id": "g-sat", "name": "Satisfactory", "source_key": "satisfactory", "source_entry_id": latest_sat},
        {"id": "g-local", "name": "Local game", "source_key": ""},
        "not a record",
    ])
    cards = {c["key"]: c for c in svc.search_games("")["items"]}
    assert cards["007firstlight"]["installed_game_id"] == "g-007" and cards["007firstlight"]["update_available"]
    assert cards["satisfactory"]["installed_game_id"] == "g-sat"
    assert cards["satisfactory"]["update_available"] is False
    assert cards["elin"]["installed_game_id"] == ""
    assert sorted(titles(svc.search_games("", filter="installed"))) == ["007 First Light", "Satisfactory"]
    assert titles(svc.search_games("", filter="updates")) == ["007 First Light"]
    assert svc.search_games("satis", filter="updates") == {"total": 0, "items": []}
    assert svc.get_game("007firstlight")["update_available"] is True
    svc.set_library([])
    assert svc.search_games("", filter="installed") == {"total": 0, "items": []}
    with pytest.raises(GameDockError):
        svc.set_library("nope")


def test_cached_page_cover_is_the_card_cover_until_game_art_exists(tmp_path):
    svc = seeded(tmp_path)
    svc.search_games("")
    eid = entry_id(svc, "satisfactory-free-download")
    art = svc.root / "art" / eid
    art.mkdir(parents=True)
    (art / "cover.jpg").write_bytes(b"\xff\xd8\xff fake but owned")
    with svc.store.write() as conn:
        conn.execute("UPDATE entries SET cover_path=? WHERE id=?", (f"art/{eid}/cover.jpg", eid))
    card = svc.search_games("satis")["items"][0]
    assert card["cover_path"] == str(art / "cover.jpg") and card["art_state"] == "cached"
    (art / "cover.jpg").unlink()
    assert svc.search_games("satis")["items"][0]["cover_path"] == ""


def test_grouped_queries_stay_fast_on_a_larger_index(tmp_path):
    pages = [(f"game-{i % 3000}-v1-{i // 3000}-free-download", f"2026-{1 + i % 12:02d}-01") for i in range(12000)]
    svc = seeded(tmp_path, pages)
    started = time.perf_counter()
    assert svc.search_games("")["total"] == 3000
    backfill = time.perf_counter() - started
    for query in ("", "game", "12", "g"):
        started = time.perf_counter()
        svc.search_games(query)
        assert time.perf_counter() - started < 0.15, query
    assert backfill < 10


# ---- M3: versions and sources -----------------------------------------------------------------


def article(*links: tuple[str, str], heading: str = "") -> str:
    anchors = "".join(f'<a class="gp-download-buttons" href="{href}">{label}</a>' for href, label in links)
    title = f"<h1>{heading}</h1>" if heading else ""
    return f"<html><body>{title}<article><p>Body text of the page.</p>{anchors}</article></body></html>"


def details_site(site_factory, pages: dict[str, str]):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = sitemap_index(f"{base}/post-sitemap.xml")
    rows = "".join(
        f"<url><loc>{base}/{slug}/</loc><lastmod>2026-0{i + 1}-01</lastmod></url>" for i, slug in enumerate(pages)
    )
    site.routes["/post-sitemap.xml"] = (
        f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'
    )
    for slug, html in pages.items():
        site.routes[f"/{slug}/"] = html
    return site


def test_game_details_loads_the_latest_version_links_with_kinds_and_recommendation(tmp_path, site_factory):
    site = details_site(site_factory, {
        "tiny-quest-v1-0-free-download": article(("https://gofile.io/d/old", "Gofile")),
        "tiny-quest-v1-1-free-download": article(
            ("https://datanodes.to/abc/TinyQuest.zip", "Datanodes"),
            ("https://www.mediafire.com/file/abc/TinyQuest.zip/file", "MediaFire"),
            ("https://pixeldrain.com/u/kjQzs99y", "Pixeldrain"),
            ("https://files.example/direct/TinyQuest.7z", "Direct"),
        ),
    })
    svc = make_service(tmp_path, site)
    svc.sync_index()
    game = svc.game_details("tinyquest")
    latest, older = game["versions"]
    assert latest["label"] == "v1.1" and latest["details_loaded"] is True
    assert older["details_loaded"] is False and older["links"] == []
    kinds = {link["host"]: link["kind"] for link in latest["links"]}
    assert kinds == {"datanodes.to": "manual", "www.mediafire.com": "auto", "pixeldrain.com": "auto",
                     "files.example": "auto"}
    assert all({"url", "label", "host", "automatic", "kind"} <= set(link) for link in latest["links"])
    assert latest["recommended_link"] == "https://files.example/direct/TinyQuest.7z"  # direct first
    paths = [hit.split("?")[0] for hit in site.hits]
    assert paths.count("/tiny-quest-v1-1-free-download/") == 1
    assert "/tiny-quest-v1-0-free-download/" not in paths  # only the chosen version is read
    assert not any(hit.startswith("/u/") or "direct" in hit for hit in paths)  # nothing is downloaded
    assert svc.get_game("tinyquest")["versions"][0]["links"] == latest["links"]  # cached, local


def test_game_details_recommends_by_host_order_then_first_manual(tmp_path, site_factory):
    site = details_site(site_factory, {
        "aaa-free-download": article(("https://www.mediafire.com/file/x/A.zip/file", "MF"),
                                     ("https://pixeldrain.com/u/abcd1234", "PD")),
        "bbb-free-download": article(("https://www.mediafire.com/file/x/B.zip/file", "MF")),
        "ccc-free-download": article(("https://gofile.io/d/one", "Gofile"), ("https://mega.nz/file/two", "Mega")),
        "ddd-free-download": article(),
    })
    svc = make_service(tmp_path, site)
    svc.sync_index()
    rec = {key: svc.game_details(key)["versions"][0]["recommended_link"] for key in ("aaa", "bbb", "ccc", "ddd")}
    assert rec == {"aaa": "https://pixeldrain.com/u/abcd1234", "bbb": "https://www.mediafire.com/file/x/B.zip/file",
                   "ccc": "https://gofile.io/d/one", "ddd": ""}


def test_game_details_for_a_chosen_version_and_refusals(tmp_path, site_factory):
    import threading

    site = details_site(site_factory, {
        "tiny-quest-v1-0-free-download": article(("https://gofile.io/d/old", "Gofile")),
        "tiny-quest-v1-1-free-download": article(("https://gofile.io/d/new", "Gofile")),
        "other-game-free-download": article(),
    })
    svc = make_service(tmp_path, site)
    svc.sync_index()
    older = svc.get_game("tinyquest")["versions"][1]["entry_id"]
    game = svc.game_details("tinyquest", older)
    assert game["versions"][1]["details_loaded"] is True and game["versions"][0]["details_loaded"] is False
    assert game["versions"][1]["recommended_link"] == "https://gofile.io/d/old"
    foreign = svc.get_game("othergame")["versions"][0]["entry_id"]
    with pytest.raises(GameDockError):
        svc.game_details("tinyquest", foreign)
    with pytest.raises(GameDockError):
        svc.game_details("nosuchgame")
    cancel = threading.Event()
    cancel.set()
    hits = len(site.hits)
    with pytest.raises(GameDockError, match="Cancelado"):
        svc.game_details("tinyquest", cancel=cancel)
    assert len(site.hits) == hits


def test_game_details_follows_a_page_that_its_heading_moves(tmp_path, site_factory):
    site = details_site(site_factory, {
        "odd-slug-free-download": article(("https://gofile.io/d/x", "Gofile"), heading="Real Game Free Download (v3.0)"),
        "real-game-v2-0-free-download": article(),
    })
    svc = make_service(tmp_path, site)
    svc.sync_index()
    game = svc.game_details("oddslug")
    # release identity first (steer 1): v3.0 is newer although its page carries the older lastmod
    assert game["key"] == "realgame" and [v["label"] for v in game["versions"]] == ["v3.0", "v2.0"]


# ---- M5: incremental index and update detection -----------------------------------------------


def dated_index(base: str, *rows: tuple[str, str]) -> str:
    body = "".join(f"<sitemap><loc>{base}/{name}</loc><lastmod>{lastmod}</lastmod></sitemap>" for name, lastmod in rows)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</sitemapindex>'


def pages_set(base: str, *rows: tuple[str, str]) -> str:
    body = "".join(f"<url><loc>{base}/{slug}/</loc><lastmod>{lastmod}</lastmod></url>" for slug, lastmod in rows)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'


def sitemap_hits(site) -> list[str]:
    return [h for h in site.hits if h.startswith("/post-sitemap")]


def test_incremental_sync_reads_only_sitemaps_whose_lastmod_changed(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = dated_index(base, ("post-sitemap.xml", "2026-11-01T00:00:00+00:00"),
                                                    ("post-sitemap2.xml", "2026-11-02T00:00:00+00:00"))
    site.routes["/post-sitemap.xml"] = pages_set(base, *PAGES[:5])
    site.routes["/post-sitemap2.xml"] = pages_set(base, *PAGES[5:])
    svc = make_service(tmp_path, site)
    first = svc.sync_index(incremental=True)  # nothing known yet: everything is read
    assert first["changed_sitemaps"] == 2 and first["complete"] and first["indexed"] == len(PAGES)
    assert len(sitemap_hits(site)) == 2
    assert svc.get_game("007firstlight")["latest_label"] == "Build 23685521"
    events = []
    again = svc.sync_index(progress=events.append, incremental=True)
    assert again["changed_sitemaps"] == 0 and again["complete"] and again["sitemaps_done"] == 2
    assert len(sitemap_hits(site)) == 2  # no sitemap was requested
    assert events[-1]["done"] == 2 and "sin cambios" in events[-1]["message"]
    site.routes["/sitemap_index.xml"] = dated_index(base, ("post-sitemap.xml", "2026-11-09T00:00:00+00:00"),
                                                    ("post-sitemap2.xml", "2026-11-02T00:00:00+00:00"))
    site.routes["/post-sitemap.xml"] = pages_set(base, *PAGES[:5], ("007-first-light-v1-4-0-p2p-free-download",
                                                                    "2026-11-09T00:00:00+00:00"))
    third = svc.sync_index(incremental=True)
    assert third["changed_sitemaps"] == 1 and third["complete"]
    assert sitemap_hits(site)[2:] == ["/post-sitemap.xml"]
    assert svc.get_game("007firstlight")["latest_label"] == "v1.4.0"  # grouped at once
    full = svc.sync_index()
    assert full["changed_sitemaps"] == 0 and len(sitemap_hits(site)) == 5  # a full sync reads everything


def test_a_failed_sitemap_is_read_again_by_the_next_incremental_sync(tmp_path, site_factory):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = dated_index(base, ("post-sitemap.xml", "2026-11-01"),
                                                    ("post-sitemap2.xml", "2026-11-01"))
    site.routes["/post-sitemap.xml"] = pages_set(base, *PAGES[:2])
    site.routes["/post-sitemap2.xml"] = (503, {}, b"down")
    svc = make_service(tmp_path, site)
    first = svc.sync_index(incremental=True)
    assert first["complete"] is False and first["sitemaps_done"] == 1
    site.routes["/post-sitemap2.xml"] = pages_set(base, *PAGES[2:4])
    second = svc.sync_index(incremental=True)
    assert second["complete"] and second["changed_sitemaps"] == 1
    assert sitemap_hits(site).count("/post-sitemap.xml") == 1  # the good one was not read again
    assert second["indexed"] == 4


def test_index_age_counts_from_the_last_complete_sync(tmp_path, site_factory, monkeypatch):
    site = site_factory({})
    base = site.base
    site.routes["/sitemap_index.xml"] = dated_index(base, ("post-sitemap.xml", "2026-11-01"))
    site.routes["/post-sitemap.xml"] = pages_set(base, *PAGES[:2])
    svc = make_service(tmp_path, site)
    assert svc.index_age() is None
    svc.sync_index()
    assert 0 <= svc.index_age() < 5
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 3600)
    site.routes["/post-sitemap.xml"] = (500, {}, b"boom")
    site.routes["/sitemap_index.xml"] = dated_index(base, ("post-sitemap.xml", "2026-11-05"))
    assert svc.sync_index()["complete"] is False
    assert 3595 < svc.index_age() < 3700  # a failed sync does not reset the age


def test_index_age_of_an_index_completed_by_an_older_build(tmp_path):
    svc = CatalogService(tmp_path / "data")
    with svc.store.write() as conn:
        svc.store.set_meta(conn, "complete", "1")
        svc.store.set_meta(conn, "last_sync", "2026-11-02T23:28:57+00:00")
    from datetime import datetime

    expected = time.time() - datetime.fromisoformat("2026-11-02T23:28:57+00:00").timestamp()
    assert abs(svc.index_age() - expected) < 5
    with svc.store.write() as conn:
        svc.store.set_meta(conn, "complete", "0")
    assert svc.index_age() is None


def test_check_game_updates_reports_newer_pages_in_the_contract_shape(tmp_path):
    svc = seeded(tmp_path, [*PAGES, ("tiny-game-v1-9-free-download", "2026-08-27T11:16:24+00:00"),
                            ("tiny-game-v1-10-free-download", "2026-08-27T11:16:24+00:00")])
    old_007 = entry_id(svc, "007-first-light-v1-0-1-hypervisor-p2p-free-download")
    new_007 = entry_id(svc, "007-first-light-build-23685521-hypervisor-p2p-free-download")
    records = [
        {"id": "g1", "name": "007 First Light", "source_key": "007firstlight", "source_entry_id": old_007,
         "installed_label": "v1.0.1"},
        {"id": "g2", "name": "Up to date", "source_key": "007firstlight", "source_entry_id": new_007},
        {"id": "g3", "name": "Tiny", "source_key": "tinygame",
         "source_entry_id": entry_id(svc, "tiny-game-v1-9-free-download")},
        {"id": "g4", "name": "Gone", "source_key": "nosuchgame", "source_entry_id": "abc"},
        {"id": "g5", "name": "Local", "source_key": "", "source_entry_id": ""},
        {"id": "g6", "name": "Unknown page", "source_key": "elin", "source_entry_id": "deadbeef"},
    ]
    items = svc.check_game_updates(records)
    assert items == [
        {"game_id": "g1", "name": "007 First Light", "key": "007firstlight", "entry_id": new_007,
         "current_label": "v1.0.1", "new_label": "Build 23685521"},
        {"game_id": "g3", "name": "Tiny", "key": "tinygame",
         "entry_id": entry_id(svc, "tiny-game-v1-10-free-download"), "current_label": "v1.9",
         "new_label": "v1.10"},  # same lastmod: the higher version is newer
    ]
    assert svc.check_game_updates([]) == []
    with pytest.raises(GameDockError):
        svc.check_game_updates("nope")


# ---- steer 1: release identity before sitemap lastmod --------------------------------------------


def labels(svc, key) -> list[str]:
    return [v["label"] for v in svc.get_game(key)["versions"]]


def test_a_retouched_older_build_is_never_the_latest_cyber_knights_flashpoint(tmp_path):
    # the real pages and lastmods of the owner's snapshot (2026-11-10)
    svc = seeded(tmp_path, [
        ("cyber-knights-flashpoint-build-24742078-free-download", "2026-09-29T17:32:30+00:00"),
        ("cyber-knights-flashpoint-free-download", "2026-09-14T06:27:33+00:00"),
        ("cyber-knights-flashpoint-v1-9-81-free-download", "2026-09-06T07:11:42+00:00"),
        ("cyber-knights-flashpoint-build-24971131-free-download", "2026-08-28T12:25:34+00:00"),
        ("cyber-knights-flashpoint-build-20625807-free-download", "2026-08-27T11:16:24+00:00"),
        # #16: in his catalog 2026-09-06 07:11:42 and 2026-08-27 11:16:24 are site-wide re-date batches (12,758 and
        # 9,668 pages on that minute), so those two lastmods date nothing
        *[(f"other-game-{n}-{day}-free-download", stamp) for n in range(40)
          for day, stamp in enumerate(("2026-09-06T07:11:42+00:00", "2026-08-27T11:16:24+00:00"))],
    ])
    card = svc.search_games("cyber knights")["items"][0]
    assert card["latest_label"] == "Build 24971131" and card["latest_date"] == "2026-08-28"
    assert labels(svc, "cyberknightsflashpoint")[:3] == ["Build 24971131", "Build 24742078", "Build 20625807"]


def test_a_newer_version_with_an_older_lastmod_is_the_latest(tmp_path):
    svc = seeded(tmp_path, [
        ("tiny-quest-v2-0-free-download", "2026-01-01T00:00:00+00:00"),
        ("tiny-quest-v1-5-free-download", "2026-03-01T00:00:00+00:00"),  # re-dated older release
        ("tiny-quest-deluxe-edition-v1-9-free-download", "2026-04-01T00:00:00+00:00"),
    ])
    assert labels(svc, "tinyquest") == ["v2.0", "v1.9 Deluxe Edition", "v1.5"]  # editions compare by version
    assert svc.get_game("tinyquest")["latest_label"] == "v2.0"


def test_pages_without_comparable_identity_fall_back_to_lastmod(tmp_path):
    svc = seeded(tmp_path, [
        ("mixed-game-build-500-free-download", "2026-02-01T00:00:00+00:00"),
        ("mixed-game-v1-0-free-download", "2026-03-01T00:00:00+00:00"),
        ("other-mix-build-500-free-download", "2026-03-01T00:00:00+00:00"),
        ("other-mix-v1-0-free-download", "2026-02-01T00:00:00+00:00"),
        ("plain-game-free-download", "2026-01-01T00:00:00+00:00"),
        ("plain-game-free-download-2", "2026-05-01T00:00:00+00:00"),
    ])
    assert labels(svc, "mixedgame") == ["v1.0", "Build 500"]
    assert labels(svc, "othermix") == ["Build 500", "v1.0"]
    plain = svc.get_game("plaingame")["versions"]
    assert [v["date"] for v in plain] == ["2026-05-01", "2026-01-01"]


def test_a_redated_same_or_lower_build_never_offers_an_update(tmp_path):
    svc = seeded(tmp_path, [
        ("knight-run-build-100-free-download", "2026-01-01T00:00:00+00:00"),
        ("knight-run-build-99-free-download", "2026-05-01T00:00:00+00:00"),  # older build, re-dated
        ("knight-run-build-100-free-download-2", "2026-06-01T00:00:00+00:00"),  # same build, re-dated copy
    ])
    installed = entry_id(svc, "knight-run-build-100-free-download")
    record = {"id": "g", "name": "Knight Run", "source_key": "knightrun", "source_entry_id": installed}
    assert svc.check_game_updates([record]) == []
    svc.set_library([record])
    card = svc.search_games("knight")["items"][0]
    assert card["latest_label"] == "Build 100" and card["update_available"] is False
    assert svc.search_games("", filter="updates") == {"total": 0, "items": []}


def test_a_higher_build_offers_an_update_even_with_an_older_lastmod(tmp_path):
    svc = seeded(tmp_path, [
        ("knight-run-build-100-free-download", "2026-05-01T00:00:00+00:00"),
        ("knight-run-build-101-free-download", "2026-01-01T00:00:00+00:00"),
    ])
    installed = entry_id(svc, "knight-run-build-100-free-download")
    newer = entry_id(svc, "knight-run-build-101-free-download")
    record = {"id": "g", "name": "Knight Run", "source_key": "knightrun", "source_entry_id": installed}
    assert svc.check_game_updates([record]) == [{
        "game_id": "g", "name": "Knight Run", "key": "knightrun", "entry_id": newer,
        "current_label": "Build 100", "new_label": "Build 101"}]
    svc.set_library([record])
    assert [c["key"] for c in svc.search_games("", filter="updates")["items"]] == ["knightrun"]


def test_the_new_rule_regroups_a_database_grouped_by_the_old_one(tmp_path):
    svc = seeded(tmp_path, [
        ("knight-run-build-100-free-download", "2026-01-01T00:00:00+00:00"),
        ("knight-run-build-99-free-download", "2026-05-01T00:00:00+00:00"),
    ])
    svc.search_games("")
    with svc.store.write() as conn:  # what the lastmod-first build stored
        old = entry_id(svc, "knight-run-build-99-free-download")
        conn.execute("UPDATE games SET latest_entry=?, latest_label='Build 99' WHERE key='knightrun'", (old,))
        conn.execute("UPDATE meta SET value='1' WHERE key='games_parser'")
        conn.execute("UPDATE entries SET parsed=1")
    assert CatalogService(tmp_path / "data").get_game("knightrun")["latest_label"] == "Build 100"
