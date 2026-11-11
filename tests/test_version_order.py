"""#16: the newest release comes first when a game mixes "Build N" and "vX" pages.

Fixtures are the real slugs and sitemap lastmods of the owner's catalog (copy of 2026-11-11). Project Zomboid
mixes both schemes, 13 of its pages were re-dated by the site in one batch (2026-04-25 10:48:40 to 10:49:18),
and its page `project-zomboid-build-23177452-free-download` was updated in place: its real heading reads
"Project Zomboid Free Download (v42.22.2)". Reading that heading re-parses the page into the version scheme,
which must not bury it below the builds of the April batch.
"""
from __future__ import annotations

import pytest

from gamedock.catalog import CatalogService

SITE = "https://repack-games.com/"

ZOMBOID = [
    ("project-zomboid-build-23177452-free-download", "2026-11-10T13:45:38+00:00"),
    ("project-zomboid-free-download-vi12", "2026-09-23T05:06:40+00:00"),
    ("project-zomboid-v42-20-4-free-download", "2026-08-28T00:25:43+00:00"),
    ("project-zomboid-v42-17-0-0xdeadcode-free-download", "2026-04-29T14:16:39+00:00"),
    ("project-zomboid-v42-13-1-0xdeadcode-free-download", "2026-04-25T10:49:18+00:00"),
    ("project-zomboid-build-21554219-free-download", "2026-04-25T10:49:15+00:00"),
    ("project-zomboid-build-21952923-free-download", "2026-04-25T10:49:12+00:00"),
    ("project-zomboid-build-21984260-free-download", "2026-04-25T10:49:09+00:00"),
    ("project-zomboid-v42-14-1-0xdeadcode-free-download", "2026-04-25T10:49:06+00:00"),
    ("project-zomboid-build-22262693-free-download", "2026-04-25T10:49:03+00:00"),
    ("project-zomboid-build-22278617-free-download", "2026-04-25T10:49:00+00:00"),
    ("project-zomboid-build-22296185-free-download", "2026-04-25T10:48:57+00:00"),
    ("project-zomboid-build-22398652-free-download", "2026-04-25T10:48:54+00:00"),
    ("project-zomboid-build-22430415-free-download", "2026-04-25T10:48:52+00:00"),
    ("project-zomboid-v43-15-3-0xdeadcode-free-download", "2026-04-25T10:48:48+00:00"),
    ("project-zomboid-build-22583186-free-download", "2026-04-25T10:48:45+00:00"),
    ("project-zomboid-build-22695648-free-download", "2026-04-25T10:48:43+00:00"),
    ("project-zomboid-build-22869276-free-download", "2026-04-25T10:48:40+00:00"),
    ("project-zomboid-build-21238897-free-download", "2025-12-20T20:02:15+00:00"),
    ("project-zomboid-build-21143674-free-download", "2025-12-12T15:09:59+00:00"),
    ("project-zomboid-v42-13-0-0xdeadcode-free-download", "2025-12-12T15:06:13+00:00"),
    ("project-zomboid-build-20494977-free-download", "2025-11-01T14:10:45+00:00"),
    ("project-zomboid-build-20469204-free-download", "2025-10-22T16:32:40+00:00"),
    ("project-zomboid-build-20438278-free-download", "2025-10-21T14:48:43+00:00"),
    ("project-zomboid-build-20214914-free-download", "2025-10-03T18:47:45+00:00"),
    ("project-zomboid-build-20125209-free-download", "2025-09-26T21:52:13+00:00"),
    ("project-zomboid-v42-11-free-download", "2025-09-02T12:18:01+00:00"),
    ("project-zomboid-build-19473706-free-download", "2025-08-06T07:52:09+00:00"),
    ("project-zomboid-build-19046763-free-download", "2025-07-01T13:48:49+00:00"),
    ("project-zomboid-build-18810648-free-download", "2025-06-11T19:47:57+00:00"),
    ("project-zomboid-build-18548069-free-download", "2025-05-23T22:18:14+00:00"),
    ("project-zomboid-build-18007835-free-download", "2025-04-08T18:45:50+00:00"),
    ("project-zomboid-build-17812295-free-download", "2025-03-25T15:15:55+00:00"),
    ("project-zomboid-build-17693727-free-download", "2025-03-14T18:31:06+00:00"),
    ("project-zomboid-build-17669940-free-download", "2025-03-12T20:30:44+00:00"),
    ("project-zomboid-build-17594242-free-download", "2025-03-06T15:00:12+00:00"),
    ("project-zomboid-build-17587608-free-download", "2025-03-05T17:00:14+00:00"),
    ("project-zomboid-build-17342164-free-download", "2025-02-15T16:46:07+00:00"),
    ("project-zomboid-build-17323477-free-download", "2025-02-13T13:46:22+00:00"),
    ("project-zomboid-v42-2-0-free-download", "2025-02-12T20:00:32+00:00"),
    ("project-zomboid-build-17147957-free-download", "2025-01-28T13:30:55+00:00"),
    ("project-zomboid-build-17099783-free-download", "2025-01-24T17:01:10+00:00"),
    ("project-zomboid-build-17077174-free-download", "2025-01-23T12:00:13+00:00"),
    ("project-zomboid-v42-0-2-free-download", "2024-12-28T16:46:15+00:00"),
    ("project-zomboid-build-16819420-free-download", "2024-12-22T13:00:51+00:00"),
    ("project-zomboid-build-16526698-free-download", "2024-12-18T14:00:14+00:00"),
]
UPDATED_IN_PLACE = "project-zomboid-build-23177452-free-download"
HEADING = "Project Zomboid Free Download (v42.22.2)"
MISLABELLED = "project-zomboid-v43-15-3-0xdeadcode-free-download"
BATCH_BUILDS = [slug for slug, lastmod in ZOMBOID if lastmod.startswith("2026-04-25") and "-build-" in slug]


def seeded(tmp_path, pages) -> CatalogService:
    svc = CatalogService(tmp_path / "data")
    svc._save_batch([(SITE + slug + "/", lastmod) for slug, lastmod in pages])
    return svc


def entry_id(svc, slug) -> str:
    with svc.store.connect() as conn:
        return conn.execute("SELECT id FROM entries WHERE url=?", (SITE + slug + "/",)).fetchone()["id"]


def read_heading(svc, slug, heading) -> None:
    """What details() does once it read a page's real heading: store it, verified, and re-parse the page."""
    svc.get_game("projectzomboid")  # grouped before, as in the app
    with svc.store.write() as conn:
        conn.execute("UPDATE entries SET title=?, title_verified=1 WHERE id=?", (heading, entry_id(svc, slug)))
    svc._reparse(entry_id(svc, slug))


def order(svc, key="projectzomboid") -> list[str]:
    """The game's pages newest first, by slug."""
    return [v["url"].removeprefix(SITE).strip("/") for v in svc.get_game(key)["versions"]]


def without(*slugs):
    return [page for page in ZOMBOID if page[0] not in slugs]


def test_slug_only_the_newest_dated_page_stays_first(tmp_path):
    svc = seeded(tmp_path, ZOMBOID)
    assert order(svc)[0] == UPDATED_IN_PLACE
    assert svc.get_game("projectzomboid")["latest_label"] == "Build 23177452"


def test_a_page_reparsed_into_the_minority_scheme_keeps_its_place_in_time(tmp_path):
    svc = seeded(tmp_path, without(MISLABELLED))
    read_heading(svc, UPDATED_IN_PLACE, HEADING)
    game = svc.get_game("projectzomboid")
    assert game["versions"][0]["label"] == "v42.22.2"
    assert game["latest_label"] == "v42.22.2" and game["latest_date"] == "2026-11-10"
    card = svc.search_games("project zomboid")["items"][0]
    assert card["latest_label"] == "v42.22.2"


def test_builds_redated_in_one_batch_never_outrank_versions_dated_after_it(tmp_path):
    svc = seeded(tmp_path, without(MISLABELLED))
    read_heading(svc, UPDATED_IN_PLACE, HEADING)
    pages = order(svc)
    assert pages[:3] == [UPDATED_IN_PLACE, "project-zomboid-v42-20-4-free-download",
                         "project-zomboid-v42-17-0-0xdeadcode-free-download"]
    builds = [p for p in pages if "-build-" in p and p != UPDATED_IN_PLACE]
    assert builds == sorted(builds, key=lambda p: int(p.split("-build-")[1].split("-")[0]), reverse=True)
    assert pages[-1] == "project-zomboid-free-download-vi12"  # a page naming no release stays last
    # v42.14.1 and v42.13.1 are only dated by the batch: they sit as low as their neighbours allow (v42.13.0 of
    # 2025-12-12), not at v42.17.0's date, so the batch builds (at least 2025-12-20) stay above them
    for undated in ("project-zomboid-v42-14-1-0xdeadcode-free-download", "project-zomboid-v42-13-1-0xdeadcode-free-download"):
        assert all(pages.index(undated) > pages.index(build) for build in BATCH_BUILDS)


def test_a_mislabelled_release_unchanged_since_before_a_proven_release_is_not_newer(tmp_path):
    # The page, its heading and its file names all say v43.15.3 (read 2026-11-11); Project Zomboid never shipped a
    # 43.x (Steam news). Its page has not changed since the batch of 2026-04-25, while the heading proves v42.22.2
    # was posted on 2026-11-10: a lastmod is always at or after its content, so v43.15.3 sits at its last change
    # (parent's review of #16; the child's rule kept it first by value).
    svc = seeded(tmp_path, ZOMBOID)
    read_heading(svc, UPDATED_IN_PLACE, HEADING)
    pages = order(svc)
    assert pages[:3] == [UPDATED_IN_PLACE, "project-zomboid-v42-20-4-free-download",
                         "project-zomboid-v42-17-0-0xdeadcode-free-download"]
    assert pages[3] == MISLABELLED  # at its own last change, 2026-04-25 10:48:48, below v42.17.0 of 04-29
    assert all(pages.index(UPDATED_IN_PLACE) < pages.index(build) for build in BATCH_BUILDS)
    game = svc.get_game("projectzomboid")
    assert game["latest_label"] == "v42.22.2"
    record = {"id": "g", "name": "Project Zomboid", "source_key": "projectzomboid",
              "source_entry_id": entry_id(svc, UPDATED_IN_PLACE)}
    assert svc.check_game_updates([record]) == []  # v42.22.2 installed: no "update" to the mislabelled page


def test_slug_only_the_mislabelled_release_keeps_the_value_order(tmp_path):
    # Before the heading is read nothing proves a date below it (v42.20.4's lone lastmod may be a re-date), so the
    # value order of the version scheme stands, as in the child's rule.
    svc = seeded(tmp_path, ZOMBOID)
    pages = order(svc)
    assert pages[:2] == [UPDATED_IN_PLACE, MISLABELLED]


def test_an_undated_newer_release_above_an_unproven_date_keeps_the_value_order(tmp_path):
    """Only a proven date caps: an unread page's lone lastmod can be a re-date, so a higher release dated by a batch
    only stays above it (the child's measured case: re-dated pages must not lift or bury the newest release)."""
    pages = [("some-game-v2-0-free-download", "2026-09-06T07:11:42+00:00"),
             ("some-game-v1-9-free-download", "2026-10-20T09:00:00+00:00"),
             ("some-game-v1-8-free-download", "2026-06-01T09:00:00+00:00")]
    batch = [(f"other-game-{n}-v1-0-free-download", "2026-09-06T07:11:42+00:00") for n in range(40)]
    svc = seeded(tmp_path, pages + batch)
    assert order(svc, "somegame")[:2] == ["some-game-v2-0-free-download", "some-game-v1-9-free-download"]


@pytest.mark.parametrize("installed", [
    "project-zomboid-build-22869276-free-download",  # the highest build, re-dated in the April batch
    "project-zomboid-v42-20-4-free-download",
    "project-zomboid-v42-17-0-0xdeadcode-free-download",
])
def test_the_update_check_follows_the_same_order(tmp_path, installed):
    svc = seeded(tmp_path, without(MISLABELLED))
    read_heading(svc, UPDATED_IN_PLACE, HEADING)
    record = {"id": "g", "name": "Project Zomboid", "source_key": "projectzomboid",
              "source_entry_id": entry_id(svc, installed)}
    items = svc.check_game_updates([record])
    assert [(i["entry_id"], i["new_label"]) for i in items] == [(entry_id(svc, UPDATED_IN_PLACE), "v42.22.2")]


def test_the_newest_release_installed_is_up_to_date(tmp_path):
    svc = seeded(tmp_path, without(MISLABELLED))
    read_heading(svc, UPDATED_IN_PLACE, HEADING)
    record = {"id": "g", "name": "Project Zomboid", "source_key": "projectzomboid",
              "source_entry_id": entry_id(svc, UPDATED_IN_PLACE)}
    assert svc.check_game_updates([record]) == []


# ---- #4 still holds: a page the site re-dated never jumps first -------------------------------------------------

# Approaching Infinity (real slugs): 62 old build pages re-dated in the site-wide batch of 2026-08-27 11:16:24, one
# old build re-dated alone in the batch of 2026-09-06 07:11:42, and a version page in the batch of 2026-08-15.
APPROACHING = [
    ("approaching-infinity-build-15256060-free-download-2", "2026-09-06T07:11:42+00:00"),
    ("approaching-infinity-build-14565254-free-download", "2026-08-27T11:16:24+00:00"),
    ("approaching-infinity-build-16883480-free-download", "2026-08-27T11:16:24+00:00"),
    ("approaching-infinity-build-22439930-free-download", "2026-08-27T11:16:24+00:00"),
    ("approaching-infinity-v1-8i3-free-download", "2026-08-15T11:59:10+00:00"),
    ("approaching-infinity-build-22336775-free-download", "2026-03-15T12:45:48+00:00"),
    ("approaching-infinity-build-20999458-free-download", "2025-12-02T09:17:19+00:00"),
    ("approaching-infinity-v1-9a1h-free-download", "2024-06-15T14:30:54+00:00"),
    ("approaching-infinity-v1-9a1e-free-download", "2024-06-10T08:31:00+00:00"),
]


def site_batch(stamp: str, count: int):
    """`count` pages of other games that the site re-dated to the same second (its batches touch thousands)."""
    return [(f"filler-game-{n}-v1-{n}-free-download", stamp) for n in range(count)]


def test_a_single_old_page_in_a_site_wide_redate_never_jumps_first(tmp_path):
    pages = APPROACHING + site_batch("2026-09-06T07:11:42+00:00", 300) \
        + site_batch("2026-08-27T11:16:24+00:00", 300) + site_batch("2026-08-15T11:59:10+00:00", 300)
    svc = seeded(tmp_path, pages)
    first = order(svc, "approachinginfinity")
    assert first[0] == "approaching-infinity-build-22439930-free-download"  # the highest build
    assert first.index("approaching-infinity-build-22336775-free-download") \
        < first.index("approaching-infinity-build-15256060-free-download-2")


def test_an_old_page_redated_alone_does_not_lift_the_newer_releases_of_its_scheme(tmp_path):
    # v1.0 re-dated alone (in no batch, so its lastmod looks like evidence): its scheme's newest release is still v1.1
    # of March, older than the June build. A release is dated by the earliest evidence of itself and the releases
    # above it, never by a later date of a lower one.
    svc = seeded(tmp_path, [
        ("lone-redate-v1-0-free-download", "2026-09-01T10:00:00+00:00"),
        ("lone-redate-v1-1-free-download", "2026-03-01T10:00:00+00:00"),
        ("lone-redate-build-23000000-free-download", "2026-06-01T10:00:00+00:00"),
    ])
    assert order(svc, "loneredate") == ["lone-redate-build-23000000-free-download",
                                        "lone-redate-v1-1-free-download", "lone-redate-v1-0-free-download"]
    old = {"id": "g", "name": "Lone", "source_key": "loneredate",
           "source_entry_id": entry_id(svc, "lone-redate-v1-1-free-download")}
    assert [i["new_label"] for i in svc.check_game_updates([old])] == ["Build 23000000"]


def test_build_pages_redated_in_a_batch_are_dated_by_the_build_clock(tmp_path):
    # Other games' build pages, dated in no batch, put builds 22,6xx,xxx to 22,8xx,xxx in February to April 2026
    # (the catalog's own clock). The game's three builds were re-dated together, so their lastmods say nothing; the
    # clock still dates them after the v2.0 page of June 2025 (the versions are the majority scheme).
    clock = clock_pages("clock-a", 226, "2026-02") + clock_pages("clock-b", 227, "2026-03") \
        + clock_pages("clock-c", 228, "2026-04")
    svc = seeded(tmp_path, clock + [
        ("batch-builds-v2-0-free-download", "2025-06-01T10:00:00+00:00"),
        ("batch-builds-v1-9-free-download", "2025-05-01T10:00:00+00:00"),
        ("batch-builds-v1-8-free-download", "2025-04-01T10:00:00+00:00"),
        ("batch-builds-v1-7-free-download", "2025-03-01T10:00:00+00:00"),
        ("batch-builds-build-22800000-free-download", "2026-10-01T10:00:00+00:00"),
        ("batch-builds-build-22700000-free-download", "2026-10-01T10:00:03+00:00"),
        ("batch-builds-build-22600000-free-download", "2026-10-01T10:00:06+00:00"),
    ])
    assert order(svc, "batchbuilds")[:4] == ["batch-builds-build-22800000-free-download",
                                             "batch-builds-build-22700000-free-download",
                                             "batch-builds-build-22600000-free-download",
                                             "batch-builds-v2-0-free-download"]


def clock_pages(prefix: str, build_hundred_k: int, month: str, count: int = 12):
    """`count` other games' build pages dated in no batch: the catalog's clock puts that 100,000-build bucket there."""
    return [(f"{prefix}-{n}-build-{build_hundred_k}{n:05d}-free-download", f"{month}-{10 + n:02d}T08:00:00+00:00")
            for n in range(count)]


# Scene Investigators (real slugs): five date-named pages in the site batch of 2026-09-06, one build page dated
# 2025-10-21 whose build 16448108 the clock dates 2024-11, and its heading (read 2026-11-11) names that same build.
SCENE = [
    ("scene-investigators-v20240708-p2p-free-download", "2026-09-06T07:11:43+00:00"),
    ("scene-investigators-v20240830-p2p-free-download", "2026-09-06T07:11:43+00:00"),
    ("scene-investigators-v20240325-p2p-free-download", "2026-09-06T07:11:43+00:00"),
    ("scene-investigators-v20250503-tenoke-free-download", "2026-09-06T07:11:43+00:00"),
    ("scene-investigators-v20250503-repack-free-download", "2026-09-06T07:11:43+00:00"),
    ("scene-investigators-build-16448108-free-download", "2025-10-21T14:46:19+00:00"),
    ("scene-investigators-v79275-free-download", "2025-02-01T17:45:15+00:00"),
]


def test_a_date_named_release_is_dated_by_its_name_and_a_read_old_build_page_by_the_clock(tmp_path):
    svc = seeded(tmp_path, SCENE + clock_pages("clock-filler", 164, "2024-11")
                 + site_batch("2026-09-06T07:11:43+00:00", 40))
    build = "scene-investigators-build-16448108-free-download"
    assert order(svc, "sceneinvestigators")[0] == build  # unread: its lastmod may be an in-place update
    with svc.store.write() as conn:
        conn.execute("UPDATE entries SET title=?, title_verified=1 WHERE id=?",
                     ("Scene Investigators Build 16448108 Free Online Steam Games for PC", entry_id(svc, build)))
    svc._reparse(entry_id(svc, build))
    pages = order(svc, "sceneinvestigators")
    assert pages[0].startswith("scene-investigators-v20250503-")  # 2025-05-03, after the build of 2024-11
    assert pages[2:4] == ["scene-investigators-v79275-free-download", build]  # v79275 is dated 2025-02-01


def test_a_build_number_outside_the_clock_gets_no_clock_date(tmp_path):
    # Remnant 2's "Build 29022024" is a day (29 Feb 2024) written as a build: beyond every number the catalog dates
    svc = seeded(tmp_path, clock_pages("clock-filler", 228, "2026-04") + [
        ("day-build-build-29022024-0xdeadc0de-free-download", "2026-09-06T07:11:43+00:00"),
        ("day-build-v1-0-free-download", "2025-01-10T10:00:00+00:00"),
    ] + site_batch("2026-09-06T07:11:43+00:00", 40))
    assert order(svc, "daybuild")[0] == "day-build-v1-0-free-download"
