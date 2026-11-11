"""#18: release names #17 left as they were, decided per kind on the owner's catalog (copy of 2026-11-11).

Fixtures are the real slugs and sitemap lastmods of his catalog; where a game has a single page, one synthetic page
of another scheme (named so) makes the reading visible in the order. Measurements and hand checks:
docs/evidence/2026-11-11-names2/.

- Kind 4: Aooni's "Build 18112020" (posted 2025-05-27) and Idle Fleet's "Build 25012016" (posted 2026-08-30) spell
  days of 2020 and 2016, but the build clock dates those Steam build numbers weeks before each post: Steam builds.
  The 0xdeadcode group names its builds by day (#17), so its pages stay days whatever the clock says (Handball 17's
  "17112016" is 17 Nov 2016, six days after the game's release, though the clock also fits it).
- Kind 3: The Troop's "Build 20241125" (posted 2024-12-04) spells a day nine days before its post, while the clock
  dates Steam build 20,241,125 in 2025-10: a day. Tiny Rogues' "Build 20241007", posted a year after that day and
  days after the clock's date, stays a Steam build.
- Kind 1: in Liar's Bar, Hellish Quart (its 0.x) and Dragon is Dead the page dates follow the decimals (0.956 < 0.98;
  1.0783 < 1.2 < 1.21, Steam news: v1.0783 on 2025-08-30, v1.21 on 2026-03-06). Fears to Fathom's dates follow the
  integers (1.4 < 1.6 < 1.10 < 1.14), so it keeps them.
"""
from __future__ import annotations

from gamedock.catalog import CatalogService

SITE = "https://repack-games.com/"


def seeded(tmp_path, pages) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc._save_batch([(SITE + slug + "/", lastmod) for slug, lastmod in pages])
    return svc


def order(svc, key) -> list[str]:
    """The game's pages newest first, by slug."""
    return [v["url"].removeprefix(SITE).strip("/") for v in svc.get_game(key)["versions"]]


def entry_id(svc, slug: str) -> str:
    with svc.store.connect() as conn:
        return conn.execute("SELECT id FROM entries WHERE url=?", (SITE + slug + "/",)).fetchone()[0]


def site_batch(lastmod: str, count: int = 40):
    """`count` pages of other games on one lastmod minute: a site-wide re-date, as in his catalog."""
    return [(f"filler-{lastmod[:10]}-{n}-v1-0-free-download", lastmod) for n in range(count)]


def clock_pages(prefix: str, build_hundred_k: int, month: str, count: int = 12):
    """`count` other games' build pages dated in no batch: the catalog's clock puts that 100,000-build bucket there."""
    return [(f"{prefix}-{n}-build-{build_hundred_k}{n:05d}-free-download", f"{month}-{10 + n:02d}T08:00:00+00:00")
            for n in range(count)]


# ---- kind 4: day-shaped Steam builds -------------------------------------------------------------------------------

AOONI = "aooni-the-horror-of-blueberry-onsen-build-18112020-free-download"
AOONI_OLDER = "aooni-the-horror-of-blueberry-onsen-v1-0-free-download"  # synthetic: a release posted in 2023


def test_aooni_build_18112020_posted_weeks_after_its_clock_date_is_a_steam_build(tmp_path):
    # the clock dates bucket 181 (builds 18,100,000 to 18,199,999) in April 2025; the post is of 2025-05-27, four and
    # a half years after the day 18 Nov 2020 the number also spells
    svc = seeded(tmp_path, clock_pages("clock", 181, "2025-04") + [
        (AOONI, "2025-05-27T06:01:56+00:00"),
        (AOONI_OLDER, "2023-06-01T10:00:00+00:00"),
    ])
    assert order(svc, "aoonithehorrorofblueberryonsen") == [AOONI, AOONI_OLDER]
    installed = {"id": "g", "name": "Aooni", "source_key": "aoonithehorrorofblueberryonsen",
                 "source_entry_id": entry_id(svc, AOONI)}
    assert svc.check_game_updates([installed]) == []


def test_idle_fleet_build_25012016_posted_days_after_its_clock_date_is_a_steam_build(tmp_path):
    svc = seeded(tmp_path, clock_pages("clock", 250, "2026-08") + [
        ("idle-fleet-build-25012016-free-download", "2026-08-30T10:33:06+00:00"),
        ("idle-fleet-v1-0-free-download", "2024-01-15T10:00:00+00:00"),  # synthetic: a release posted in 2024
    ])
    assert order(svc, "idlefleet")[0] == "idle-fleet-build-25012016-free-download"


def test_a_0xdeadcode_day_stays_a_day_when_the_clock_also_fits_it(tmp_path):
    # passes on the base too: Handball 17's "Build 17112016" (posted 2025-02-21) is 17 Nov 2016, six days after the
    # game's release (11 Nov 2016);
    # the clock dates bucket 171 in January 2025, yet the group writes days
    svc = seeded(tmp_path, clock_pages("clock", 171, "2025-01") + [
        ("handball-17-build-17112016-0xdeadcode-free-download", "2025-02-21T20:46:51+00:00"),
        ("handball-17-v1-1-free-download", "2018-03-01T10:00:00+00:00"),  # synthetic: a release posted in 2018
    ])
    assert order(svc, "handball17")[0] == "handball-17-v1-1-free-download"


# ---- kind 3: builds shaped YYYYMMDD --------------------------------------------------------------------------------

TROOP = [
    ("the-troop-v20251218-p2p-free-download", "2025-12-29T00:30:24+00:00"),
    ("the-troop-build-20250929-repack-free-download", "2025-10-06T15:15:22+00:00"),
    ("the-troop-build-20241125-repack-free-download", "2024-12-04T08:17:19+00:00"),
    ("the-troop-build-20182560-free-download", "2026-08-27T11:16:24+00:00"),
    ("the-troop-build-16927485-free-download", "2026-08-27T11:16:24+00:00"),
]


def test_the_troop_build_20241125_posted_a_year_before_its_clock_date_is_a_day(tmp_path):
    # the clock: bucket 169 in January 2025, 201 in September 2025, 202 in October 2025. Builds 20182560 and 16927485
    # were re-dated in the site batch of 2026-08-27, so the clock dates them; 20241125 is 25 Nov 2024, older than both
    clock = clock_pages("clock-a", 169, "2025-01") + clock_pages("clock-b", 201, "2025-09") \
        + clock_pages("clock-c", 202, "2025-10")
    svc = seeded(tmp_path, clock + TROOP + site_batch("2026-08-27T11:16:24+00:00"))
    builds = [p for p in order(svc, "thetroop") if "-build-" in p]
    assert builds == ["the-troop-build-20250929-repack-free-download", "the-troop-build-20182560-free-download",
                      "the-troop-build-16927485-free-download", "the-troop-build-20241125-repack-free-download"]


def test_a_day_shaped_build_posted_a_year_after_that_day_stays_a_steam_build(tmp_path):
    # passes on the base too: Tiny Rogues' "Build 20241007" was posted 2025-10-04, right after the clock's date for it
    svc = seeded(tmp_path, clock_pages("clock", 202, "2025-09") + [
        ("tiny-rogues-build-20241007-free-download", "2025-10-04T14:37:55+00:00"),
        ("tiny-rogues-v1-0-free-download", "2025-06-01T10:00:00+00:00"),  # synthetic: a release posted in 2025-06
    ])
    assert order(svc, "tinyrogues")[0] == "tiny-rogues-build-20241007-free-download"


# ---- kind 1: decimal-style versions --------------------------------------------------------------------------------

LIARS_BAR = [  # its v0.x and v1.092 pages; 2026-08-27 11:16:24 and 2026-09-06 07:11:43 are site batches
    ("liars-bar-v1-092-free-download", "2025-01-21T15:16:10+00:00"),
    ("liars-bar-v0-8822-0xdeadcode-free-download", "2024-10-17T11:34:49+00:00"),
    ("liars-bar-v0-985-free-download-2", "2026-04-30T15:30:44+00:00"),
    ("liars-bar-v0-985-free-download", "2026-04-24T17:00:36+00:00"),
    ("liars-bar-v0-956-0xdeadcode-free-download", "2025-08-01T12:35:23+00:00"),
    ("liars-bar-v0-884-free-download", "2026-09-06T07:11:43+00:00"),
    ("liars-bar-v0-884-0xdeadcode-free-download", "2024-11-07T10:18:41+00:00"),
    ("liars-bar-v0-883-0xdeadc0de-free-download", "2026-08-27T11:16:24+00:00"),
    ("liars-bar-v0-883-free-download", "2024-10-23T07:15:18+00:00"),
    ("liars-bar-v0-881-free-download", "2024-10-11T11:30:51+00:00"),
    ("liars-bar-v0-98-free-download", "2025-12-28T14:46:10+00:00"),
    ("liars-bar-v0-97-free-download", "2025-10-31T17:22:47+00:00"),
    ("liars-bar-v0-93-0xdeadcode-free-download", "2025-03-21T15:16:36+00:00"),
    ("liars-bar-v0-92-free-download", "2024-12-30T07:49:09+00:00"),
    ("liars-bar-v0-86-free-download", "2026-08-27T11:16:24+00:00"),
    ("liars-bar-v0-86-0xdeadcode-free-download", "2026-08-27T11:16:24+00:00"),
    ("liars-bar-free-download-v0-86", "2026-04-29T03:34:10+00:00"),  # re-dated alone: the one date against
    ("liars-bar-v0-9-0xdeadcode-free-download", "2024-12-03T12:34:32+00:00"),
]


def labels(svc, key, prefix: str) -> list[str]:
    """The game's release labels starting with `prefix`, newest first, each once."""
    out: list[str] = []
    for version in svc.get_game(key)["versions"]:
        if version["label"].startswith(prefix) and version["label"] not in out:
            out.append(version["label"])
    return out


def test_liars_bar_versions_follow_their_decimals(tmp_path):
    svc = seeded(tmp_path, LIARS_BAR + site_batch("2026-08-27T11:16:24+00:00")
                 + site_batch("2026-09-06T07:11:43+00:00"))
    assert labels(svc, "liarsbar", "v0.") == ["v0.985", "v0.98", "v0.97", "v0.956", "v0.93", "v0.92", "v0.9",
                                              "v0.884", "v0.883", "v0.8822", "v0.881", "v0.86"]


HELLISH_QUART = [  # its 0.x pages beside its date-shaped versions (a 2026.01.09.0 has four parts)
    ("hellish-quart-v20260626-early-access-free-download", "2026-11-01T16:31:19+00:00"),
    ("hellish-quart-v2026-01-09-0-free-download", "2026-01-11T15:00:19+00:00"),
    ("hellish-quart-v2025-12-19-0-free-download", "2025-12-27T20:32:05+00:00"),
    ("hellish-quart-v2025-11-10-1-free-download", "2025-11-12T16:20:04+00:00"),
    ("hellish-quart-v0-4363-free-download", "2025-02-22T05:31:02+00:00"),
    ("hellish-quart-v0-4352-free-download", "2026-08-27T11:16:24+00:00"),
    ("hellish-quart-v0-454-free-download", "2026-02-19T18:45:27+00:00"),
    ("hellish-quart-v0-401-free-download", "2024-07-17T18:30:38+00:00"),
    ("hellish-quart-v0-353-free-download", "2024-05-04T14:46:14+00:00"),
    ("hellish-quart-v0-352-free-download", "2024-04-19T21:17:57+00:00"),
    ("hellish-quart-v0-336-free-download", "2026-08-15T11:59:12+00:00"),
    ("hellish-quart-v0-41-free-download", "2024-08-20T15:00:57+00:00"),
    ("hellish-quart-v0-35-free-download", "2024-04-02T13:00:48+00:00"),
]


def test_hellish_quart_0x_versions_follow_their_decimals_beside_its_date_versions(tmp_path):
    svc = seeded(tmp_path, HELLISH_QUART + site_batch("2026-08-27T11:16:24+00:00")
                 + site_batch("2026-08-15T11:59:12+00:00"))
    assert labels(svc, "hellishquart", "v0.") == ["v0.454", "v0.4363", "v0.4352", "v0.41", "v0.401", "v0.353",
                                                  "v0.352", "v0.35", "v0.336"]


DRAGON_IS_DEAD = [
    ("dragon-is-dead-v1-0783-p2p-free-download", "2025-08-31T01:33:04+00:00"),
    ("dragon-is-dead-v1-067-p2p-free-download", "2025-07-05T03:06:00+00:00"),
    ("dragon-is-dead-v1-21-p2p-free-download", "2026-03-07T03:30:18+00:00"),
    ("dragon-is-dead-v1-03-p2p-free-download", "2025-06-08T01:46:35+00:00"),
    ("dragon-is-dead-v1-2-p2p-free-download", "2026-02-04T03:45:15+00:00"),
    ("dragon-is-dead-build-18753311-free-download", "2025-06-07T09:15:54+00:00"),
    ("dragon-is-dead-build-17792419-free-download", "2025-03-26T11:16:36+00:00"),
    ("dragon-is-dead-build-17615800-free-download", "2025-03-11T04:47:55+00:00"),
    ("dragon-is-dead-v0-693-free-download", "2024-06-10T08:31:50+00:00"),
    ("dragon-is-dead-build-14640341-free-download", "2024-06-08T07:01:30+00:00"),
    ("dragon-is-dead-skidrow-free-download", "2025-06-06T21:15:26+00:00"),
]


def test_dragon_is_dead_v1_21_of_2026_is_its_newest_release(tmp_path):
    svc = seeded(tmp_path, DRAGON_IS_DEAD)
    assert order(svc, "dragonisdead")[0] == "dragon-is-dead-v1-21-p2p-free-download"
    assert svc.get_game("dragonisdead")["latest_label"] == "v1.21"
    assert labels(svc, "dragonisdead", "v1.") == ["v1.21", "v1.2", "v1.0783", "v1.067", "v1.03"]
    installed = {"id": "g", "name": "Dragon is Dead", "source_key": "dragonisdead",
                 "source_entry_id": entry_id(svc, "dragon-is-dead-v1-0783-p2p-free-download")}
    assert [u["new_label"] for u in svc.check_game_updates([installed])] == ["v1.21"]


def test_versions_whose_dates_follow_the_integers_keep_them(tmp_path):
    # passes on the base too: Fears to Fathom - Woodbury Getaway posted 1.4, 1.6, 1.10, 1.11, 1.13, 1.14 in that order
    svc = seeded(tmp_path, [
        ("fears-to-fathom-woodbury-getaway-v1-14-p2p-free-download", "2025-03-30T01:33:19+00:00"),
        ("fears-to-fathom-woodbury-getaway-v1-13-p2p-free-download", "2024-11-02T01:00:14+00:00"),
        ("fears-to-fathom-woodbury-getaway-v1-11-free-download", "2024-09-23T03:30:14+00:00"),
        ("fears-to-fathom-woodbury-getaway-v1-10-free-download", "2024-09-18T11:31:10+00:00"),
        ("fears-to-fathom-woodbury-getaway-v1-6-free-download", "2024-09-15T16:45:30+00:00"),
        ("fears-to-fathom-woodbury-getaway-v1-4-free-download", "2024-09-14T16:15:28+00:00"),
    ])
    assert labels(svc, "fearstofathomwoodburygetaway", "v1.") == ["v1.14", "v1.13", "v1.11", "v1.10", "v1.6",
                                                                  "v1.4"]
