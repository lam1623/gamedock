"""#17: release names misread inside a naming scheme.

Fixtures are the real slugs and sitemap lastmods of the owner's catalog (copy of 2026-11-11):

- Remnant 2 names three pages "Build DDMMYYYY" (29022024 is 29 Feb 2024): days, not Steam build numbers, so they
  compare as dates and are never dated by the catalog's build clock. Its "v402459" and "v402158" are the patches
  402.459 and 402.158 written without the dot: the same family as v402.015 and v410.790.
- Luma Island's "v1.20139" and "v1.19559" (early 2025) carry the build counter its later versions put last
  (v1.1.0.24608 ... v1.1.11.26948): the counter, not a minor version of 20139.
- Killer Bean's compact "v0059" ... "v0071h" continue the counter of "v0.100.055" (Steam news, app 1597080: v0.100.055
  on 2026-06-09, then v0056, v0057 ... v0071 on 2026-08-21): one family.
"""
from __future__ import annotations

from gamedock import catalog, catalog_titles
from gamedock.catalog import CatalogService

SITE = "https://repack-games.com/"

REMNANT = [
    ("remnant-2-ultimate-edition-v410-790-p2p-free-download", "2024-03-15T05:45:27+00:00"),
    ("remnant-2-ultimate-edition-v409-464-p2p-free-download", "2024-03-06T11:15:26+00:00"),
    ("remnant-2-ultimate-edition-v408-516-p2p-free-download", "2024-03-01T09:16:15+00:00"),
    ("remnant-2-v402-015-p2p-free-download", "2024-01-10T18:00:25+00:00"),
    ("remnant-2-ultimate-edition-v402459-p2p-free-download", "2026-09-06T07:11:43+00:00"),
    ("remnant-2-ultimate-edition-v402158-repack-free-download", "2024-01-15T13:59:45+00:00"),
    ("remnant-2-ultimate-edition-v402158-p2p-free-download", "2024-01-12T06:55:19+00:00"),
    ("remnant-2-build-29022024-0xdeadc0de-free-download", "2026-09-06T07:11:43+00:00"),
    ("remnant-2-build-23042024-0xdeadcode-free-download", "2024-09-25T16:46:15+00:00"),
    ("remnant-2-build-05032024-0xdeadc0de-free-download", "2026-09-06T07:11:43+00:00"),
]

LUMA_VERSIONS = [  # newest first, as the counter says
    "1.1.11.26948", "1.1.7", "1.1.6.25996", "1.1.5.25810", "1.1.4.25459", "1.1.4.25451", "1.1.3.25171",
    "1.1.3.25124", "1.1.2.24913", "1.1.0.24608", "1.20139", "1.19559",
]

LUMA = [  # its dotted pages (real slugs and lastmods); 2026-08-27 11:16:24 is a site batch
    ("luma-island-v1-20139-p2p-free-download", "2025-03-06T02:01:05+00:00"),
    ("luma-island-v1-19559-p2p-free-download", "2026-08-27T11:16:24+00:00"),
    ("luma-island-v1-1-11-26948-p2p-free-download", "2026-11-09T15:34:19+00:00"),
    ("luma-island-v1-1-7-p2p-free-download", "2026-02-08T01:30:50+00:00"),
    ("luma-island-v1-1-6-25996-p2p-free-download", "2026-02-17T01:45:48+00:00"),
    ("luma-island-v1-1-5-25810-p2p-free-download", "2025-12-16T01:17:19+00:00"),
    ("luma-island-v1-1-4-25459-p2p-free-download", "2025-10-01T09:15:22+00:00"),
    ("luma-island-v1-1-0-24608-p2p-free-download", "2025-06-23T00:30:37+00:00"),
]

KILLER_BEAN = [
    ("killer-bean-v0071h-early-access-free-download", "2026-08-22T01:27:00+00:00"),
    ("killer-bean-v0070f-early-access-free-download", "2026-08-19T02:28:39+00:00"),
    ("killer-bean-v0-100-058-early-access-free-download", "2026-08-27T11:16:24+00:00"),
    ("killer-bean-v0-100-57-early-access-free-download", "2026-06-16T00:33:04+00:00"),
    ("killer-bean-v0-100-055-early-access-free-download", "2026-08-27T11:16:24+00:00"),
    ("killer-bean-build-23851687-free-download", "2026-08-27T11:16:24+00:00"),
    ("killer-bean-build-23714312-free-download", "2026-08-27T11:16:24+00:00"),
    ("killer-bean-build-23646890-free-download", "2026-08-27T11:16:24+00:00"),
    ("killer-bean-build-14047013-free-download", "2024-08-20T11:30:19+00:00"),
    ("killer-bean-v0061-early-access-free-download", "2026-10-31T14:41:21+00:00"),
    ("killer-bean-v0059-early-access-free-download", "2026-06-21T02:30:20+00:00"),
    ("killer-bean-free-download", "2026-10-07T09:55:33+00:00"),
    ("killer-bean-early-access-free-download", "2026-06-09T03:48:14+00:00"),
]


def seeded(tmp_path, pages) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc._save_batch([(SITE + slug + "/", lastmod) for slug, lastmod in pages])
    return svc


def order(svc, key) -> list[str]:
    """The game's pages newest first, by slug."""
    return [v["url"].removeprefix(SITE).strip("/") for v in svc.get_game(key)["versions"]]


def site_batch(lastmod: str, count: int):
    """`count` pages of other games on one lastmod minute: a site-wide re-date, as in his catalog."""
    return [(f"filler-game-{n}-v1-0-free-download", lastmod) for n in range(count)]


def clock_pages(prefix: str, build_hundred_k: int, month: str, count: int = 12):
    """`count` other games' build pages dated in no batch: the catalog's clock puts that 100,000-build bucket there."""
    return [(f"{prefix}-{n}-build-{build_hundred_k}{n:05d}-free-download", f"{month}-{10 + n:02d}T08:00:00+00:00")
            for n in range(count)]


def identity(version: str = "", build: str = "") -> tuple[str, str]:
    return catalog_titles.release_identity(version, build)


# ---- day-shaped builds ---------------------------------------------------------------------------------------------

def test_a_day_shaped_build_reads_as_its_day():
    assert identity(build="29022024") == identity("20240229")
    assert identity(build="23042024") == identity("20240423")
    assert identity(build="05032024")[0] == "date"


def test_steam_build_numbers_stay_builds():
    for build in ("23177452", "21042082", "24648414", "16448108", "14047013"):
        assert identity(build=build)[0] == "build", build


def test_day_shaped_builds_order_by_their_day():
    days = [identity(build=b)[1] for b in ("29022024", "05032024", "23042024")]
    assert days == sorted(days)


def test_remnant_2_day_builds_are_dated_by_their_day_and_the_family_keeps_its_order(tmp_path):
    svc = seeded(tmp_path, REMNANT + site_batch("2026-09-06T07:11:43+00:00", 40))
    pages = order(svc, "remnant2")
    # the newest release is the day 2024-04-23, after v410.790 of 2024-03-15
    assert pages[0] == "remnant-2-build-23042024-0xdeadcode-free-download"
    builds = [p for p in pages if "-build-" in p]
    assert builds == ["remnant-2-build-23042024-0xdeadcode-free-download",
                      "remnant-2-build-05032024-0xdeadc0de-free-download",
                      "remnant-2-build-29022024-0xdeadc0de-free-download"]
    # 5 March 2024 sits between v409.464 (6 March) and v408.516 (1 March)
    assert pages.index("remnant-2-ultimate-edition-v409-464-p2p-free-download") \
        < pages.index("remnant-2-build-05032024-0xdeadc0de-free-download") \
        < pages.index("remnant-2-ultimate-edition-v408-516-p2p-free-download")


def test_remnant_2_numbers_without_the_dot_keep_their_place_in_the_family(tmp_path):
    # passes on the base too: dated evidence already places v402459 and v402158 between v408.516 and v402.015
    svc = seeded(tmp_path, REMNANT + site_batch("2026-09-06T07:11:43+00:00", 40))
    versions = [p for p in order(svc, "remnant2") if "-build-" not in p]
    assert versions == [
        "remnant-2-ultimate-edition-v410-790-p2p-free-download",
        "remnant-2-ultimate-edition-v409-464-p2p-free-download",
        "remnant-2-ultimate-edition-v408-516-p2p-free-download",
        "remnant-2-ultimate-edition-v402459-p2p-free-download",
        "remnant-2-ultimate-edition-v402158-repack-free-download",
        "remnant-2-ultimate-edition-v402158-p2p-free-download",
        "remnant-2-v402-015-p2p-free-download",
    ]


def test_a_day_shaped_build_is_never_dated_by_the_build_clock(tmp_path):
    # the clock dates the 100,000-build bucket 230 in 2026-05 and bucket 50 in 2020-03; Remnant's "Build 23042024"
    # and "Build 05032024" fall in them by number, yet they are days of 2024
    clock = clock_pages("clock-a", 50, "2020-03") + clock_pages("clock-b", 230, "2026-05")
    svc = seeded(tmp_path, REMNANT + clock + site_batch("2026-09-06T07:11:43+00:00", 40))
    with svc.store.connect() as conn:
        _batches, (numbers, _dates) = catalog._order_evidence(conn)
    assert numbers == [50, 230]
    pages = order(svc, "remnant2")
    assert pages[0] == "remnant-2-build-23042024-0xdeadcode-free-download"
    assert pages.index("remnant-2-ultimate-edition-v409-464-p2p-free-download") \
        < pages.index("remnant-2-build-05032024-0xdeadc0de-free-download") \
        < pages.index("remnant-2-ultimate-edition-v408-516-p2p-free-download")


def test_day_shaped_builds_do_not_feed_the_build_clock(tmp_path):
    # twelve games naming 15 March of 2014 ... 2025 as their build: bucket 150 by number, but no Steam build among them
    days = [(f"day-game-{n}-build-1503{2014 + n}-free-download", f"{2014 + n}-03-20T08:00:00+00:00")
            for n in range(12)]
    svc = seeded(tmp_path, days)
    with svc.store.connect() as conn:
        _batches, (numbers, _dates) = catalog._order_evidence(conn)
    assert numbers == []


# ---- counters inside dotted versions -------------------------------------------------------------------------------

def test_luma_island_counter_versions_rank_by_their_counter():
    values = catalog_titles.release_identities([(v, "") for v in LUMA_VERSIONS])
    assert {scheme for scheme, _value in values} == {"dotted"}
    assert [v for _s, v in values] == sorted((v for _s, v in values), reverse=True)


def test_luma_island_v1_20139_of_2025_is_not_above_v1_1_11_26948_of_2026(tmp_path):
    svc = seeded(tmp_path, LUMA + site_batch("2026-08-27T11:16:24+00:00", 40))
    versions = [p for p in order(svc, "lumaisland") if "-v1-" in p]
    assert versions[0] == "luma-island-v1-1-11-26948-p2p-free-download"
    assert versions[-2:] == ["luma-island-v1-20139-p2p-free-download", "luma-island-v1-19559-p2p-free-download"]


def test_a_two_part_version_without_a_counter_family_keeps_the_dotted_reading():
    # Wildermyth's "1.16551" is 1.16+551 beside 1.16.539: 551 is no counter of 3+ digits that 16551 could continue
    values = catalog_titles.release_identities([("1.16551", ""), ("1.16.539", ""), ("1.16.543", "")])
    assert values == [identity("1.16551"), identity("1.16.539"), identity("1.16.543")]


# ---- one family split between the number and dotted schemes --------------------------------------------------------

def test_killer_bean_compact_versions_continue_the_dotted_counter(tmp_path):
    svc = seeded(tmp_path, KILLER_BEAN + site_batch("2026-08-27T11:16:24+00:00", 40))
    versions = [p for p in order(svc, "killerbean") if "-v0" in p]
    assert versions == [
        "killer-bean-v0071h-early-access-free-download",
        "killer-bean-v0070f-early-access-free-download",
        "killer-bean-v0061-early-access-free-download",
        "killer-bean-v0059-early-access-free-download",
        "killer-bean-v0-100-058-early-access-free-download",
        "killer-bean-v0-100-57-early-access-free-download",
        "killer-bean-v0-100-055-early-access-free-download",
    ]
    assert svc.get_game("killerbean")["latest_label"] == "v0071h"


def test_a_compact_version_and_its_letter_hotfix_share_one_scheme():
    assert identity("0061")[0] == identity("0071h")[0]
    assert identity("0061") < identity("0070f") < identity("0071h")
    assert identity("0071") < identity("0071h")


def test_a_day_after_the_page_was_posted_is_a_steam_build(tmp_path):
    # Back to the Dawn's "Build 15012039" (page of 2024-07-14) would be 15 Jan 2039: it is Steam build 15,012,039
    assert catalog_titles.release_identity("", "15012039", "2024-07-14T10:02:36+00:00")[0] == "build"
    assert catalog_titles.release_identity("", "29022024", "2026-09-06T07:11:43+00:00")[0] == "date"
    svc = seeded(tmp_path, [
        ("back-to-the-dawn-v2-0-0-32-free-download", "2026-10-22T11:42:15+00:00"),
        ("back-to-the-dawn-build-15012039-free-download", "2024-07-14T10:02:36+00:00"),
        ("back-to-the-dawn-v2-0-0-31-p2p-free-download", "2026-03-06T00:45:41+00:00"),
        ("back-to-the-dawn-v1-3-81-8-free-download", "2026-08-15T11:59:13+00:00"),
    ] + site_batch("2026-08-15T11:59:13+00:00", 40))
    assert order(svc, "backtothedawn")[0] == "back-to-the-dawn-v2-0-0-32-free-download"


def test_a_number_far_from_every_counter_of_the_family_keeps_its_scheme():
    # Skyrim Anniversary Edition: the GOG "v70738" beside v1.6.1170 and the GOG v0.1.3905696
    versions = ["1.6.1170", "1.6.1179.0.8", "0.1.3905696", "1.6.640.0.8", "70738"]
    values = catalog_titles.release_identities([(v, "", "") for v in versions])
    assert values[-1] == identity("70738") and values[-1][0] == "number"
