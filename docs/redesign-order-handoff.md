# Handoff: order child (#16, newest release first when a game mixes "Build N" and "vX" pages)

Branch `fix/16-newest-release-order`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-16-newest-release-order`, base main `8ac4490` plus the brief
commit `dd543a1`. Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/16. Nothing pushed.

## What changed (`src/gamedock/catalog.py` only)

`_rank_keys(rows, batches, clock)` is the one order. The card (`games.latest_entry`, `latest_label`, `lastmod`), the
version list (`get_game`, so "Recomendada" too), `recommend_version` (walks `get_game`) and `check_game_updates`
(`_newer` now compares the stored `rank_key`) all read it. `GROUPING_VERSION` 2 -> 3, so stored games regroup once.

The rule:

1. Inside one scheme (build, dotted, number, date) the release value decides, as since #4.
2. Across schemes, dated evidence decides. A page's evidence is:
   - a date-named release (`v20250503`): the day in its name;
   - else its sitemap lastmod, unless that lastmod is in a re-date batch: a minute holding 30+ pages catalog-wide
     (`SITE_BATCH_PAGES`) or a run of 3+ pages of the same game, each at most 10 minutes after the previous
     (`GAME_BATCH_PAGES`, `GAME_BATCH_SECONDS`);
   - but a build page whose real heading was read and names the slug's own build (`_stale`: an old page, not one
     updated in place) counts its lastmod at most 60 days after its build's clock date (`CLOCK_LATE`);
   - a batch-dated build page: its date on the build clock.
3. The build clock (`_order_evidence`): build pages (7+ digits) dated outside site batches, the 25th percentile of each
   100,000-build bucket holding 10+ of them, fitted monotone (pool adjacent violators). Numbers outside the dated
   buckets get no date (Remnant 2's "Build 29022024" is a day).
4. Placement: a release takes the earliest evidence of itself and every higher release of its scheme (a late date on
   an old page, a re-date no batch revealed, cannot lift it); a release with no evidence sits as low as its neighbours
   allow (the latest evidence below it, never above the next dated release); releases above every dated one take the
   latest evidence below them. This keeps the value order inside each scheme and makes the order total.
5. Ties (no evidence at all, e.g. every page in a batch and no clock) fall back to the old whole-scheme ranking (page
   count, then newest lastmod). Pages naming no release stay last. `_newer`: the same release twice is never an
   update; a page naming no release compares by lastmod, as before.

## Decision: which evidence decides (measured, `signals-own.json`, `measure_signals.py`)

- Site batches are unmistakable: 3 minutes hold 24,424 pages (12,758 on 2026-09-06 07:11, 9,668 on 2026-08-27 11:16,
  1,998 on 2026-08-15 11:59); an ordinary minute holds 2, the 99.9th percentile 21; at 30 a minute, 28 minutes and
  25,929 pages are batches (the 2025-12-30 batch adds 25 minutes of 65 to 82 pages).
- The parent's "a lastmod no other page of the game shares" does not catch Project Zomboid's batch: its 13 pages have
  13 different seconds (10:48:40 to 10:49:18, 3 s apart) and the site minute holds only 53 pages over 10 minutes. A
  window is needed. Outside the site minutes: 919 runs of 2 pages within 10 minutes (664 the same release twice, 204
  one release posted in two schemes, 51 two releases), 193 runs of 3+ (the site walking one game). So a run of 2 is
  a normal double post and stays evidence; 3+ is a batch. (The message of `adfa928` says 199; the JSON says 193.)
- The build clock: median error 5 days against 22,418 build pages dated outside batches, 70 % within 30 days (the
  running-maximum fit I tried first: 15 days, 56 %). Project Zomboid's 22869276 dates 2026-04-19 (42.16.3 hotfix:
  2026-04-08), 23177452 dates 2026-05-10, so the page dated 2026-11-10 under that slug was updated in place.
- Running maximum against running minimum: placing a release at the latest evidence of the lower releases (my first
  version) lifted mislabelled or re-dated pages to the top in 120 mixed games (Luma Island's "v1.20139" of
  2025-03 over v1.1.11.26948 of 2026-11; Dredge's "v75194" of 2024); the earliest evidence of itself and the higher
  releases does not. Test: `test_an_old_page_redated_alone_does_not_lift_the_newer_releases_of_its_scheme`.
- Lone late lastmods on build pages: 3,607 of 22,272 build pages dated outside batches sit 90+ days after their clock
  date. Ten read at random (`page-reads.json`, reads 3 to 12): six still hold the slug's build (re-dates), four were
  updated in place (Gedonia 2, Sixtar Gate, Shrines Legacy, We Who Are About To Die). So an unread page keeps its
  lastmod (an in-place update ranks first and is read when the game opens: `game_details` reads the first version),
  and once its heading names the slug's build its lastmod is capped near the clock. Opening such a game corrects it.

## Measured on copies (`order-own.json`, `order-asparent.json`, `regroup-timings.txt`, `measure_order.py`)

- 4,128 games mix schemes; 1,404 change their first page on his catalog's copy (1,405 on the as-parent copy): 597
  because the old first page was dated by a site batch, 755 because the new first page is dated later, 52 by a game
  batch, a date-named release or the clock.
- Regroup (runs once, on his first catalog open after the update; stamp `2:2` -> `2:3`): 1.5 s for 27,618 games
  through the real first call (`search_games`), 1.5 to 1.7 s over six runs while he played (niced): the evidence pass
  0.08 s, ranking every game 0.4 s. Meanwhile the catalog page shows its skeleton cards and «Cargando» (the
  workspace starts the first search at once); a library update check or "Para ti" started then waits on the same
  lock. A later heading read (`_reparse`) takes 0.09 s, the evidence pass included. Second call: 0.002 s.
- Hand checks (`hand-checks.md`): 20 random changed games against Steam news, the clock, dates in names and six read
  headings: 12 right, 4 probably right, 2 the same release either way, 1 slightly less precise (Roots of Yggdrasil:
  the v1.2 page over the build of its hotfix 2), 1 unverified (Two Point Hospital). 18 of the 40 page reads used.
- Project Zomboid on the as-parent copy (heading read): v42.22.2 moves from 37th to 2nd; first is v43.15.3; then
  v42.20.4, v42.17.0, the builds of the April batch by number (clock 2026-01 to 2026-04-19), v42.14.1 and v42.13.1 below them. On his
  own catalog's copy Build 23177452 (the same page, unread) stays first, v43.15.3 moves from 37th to 2nd.

## Correction for the issue's acceptance (for the parent to apply)

"Project Zomboid's v42.22.2 page is first" and "inside one scheme the value order stays" cannot both hold: the
"v43.15.3" page is really labelled so. Its heading reads «Project Zomboid v43.15.3-0xdeadcode Free Online Steam Games
for PC» and all 24 mirror files are `Project.Zomboid.v43.15.3-0xdeadcode.zip` (read 2026-11-11), while Steam news for
app 108600 lists no 43.x at all (42.15.0 to 42.15.2 in March 2026, 42.22.2 STABLE on 2026-11-09): the release group
mislabelled it. Only outside data shows that, so the value order keeps it first. Corrected item:

- [ ] A page whose real heading moves it to another scheme keeps its place in time: Project Zomboid's v42.22.2 page
      (updated 2026-11-10) ranks above every build page and every version page dated before it (2nd on the as-parent
      copy, from 37th); only the mislabelled v43.15.3 page, which the value order keeps above every 42.x, precedes it.

Consequence the owner may meet: once his app reads that page, the card shows "v43.15.3" and, if he installs v42.22.2,
an update to v43.15.3 is offered (it has automatic links, so it would be "Recomendada"). With main it showed "Build
22869276" and no update. A fix needs a rule against labels a release group got wrong (e.g. a major version above every
other page with no dated evidence of its own); I did not add one without the owner's or parent's decision.

## Tests

- New `tests/test_version_order.py`, 13 tests: Project Zomboid with its real slugs and lastmods (slug-only, re-parsed,
  the batch, the mislabelled page, the update check from three installed pages, up to date), Approaching Infinity's
  site batches (#4: re-dated old pages never jump first), a lone re-date, the clock dating batch-dated builds, a
  date-named release with a read old build page (Scene Investigators), and a build number outside the clock.
  RED on the base: 10 failed, 3 passed (`red-on-base.txt`, base `catalog.py` swapped in and restored by sha256);
  the 3 that pass are the #4 guards and the slug-only order.
- Existing tests changed (both in `tests/test_catalog_games.py`, my area):
  - `test_get_game_lists_every_version_newest_first_without_network`: expected order becomes Build 23685521,
    v1.1.1 Deluxe Edition, Build 23531465, v1.0.1, "" (v1.1.1 dated 2026-08-31 is newer than Build 23531465 of
    2026-06-06; it was third only because the build scheme won a 2-2 tie).
  - `test_a_retouched_older_build_is_never_the_latest_cyber_knights_flashpoint`: assertion unchanged; the fixture gains
    80 pages of other games on 2026-09-06 07:11:42 and 2026-08-27 11:16:24, which are site batches in his catalog.
    Without them v1.9.81 (dated 2026-09-06 in the fixture) is newer evidence than the builds.
- Scoped: `tests/test_version_order.py tests/test_catalog_games.py tests/test_catalog_recommend.py
  tests/test_catalog_titles.py tests/test_catalog.py tests/test_recommend_ui.py tests/test_artwork.py
  tests/test_likes.py`: all pass (counts in the result file). Full suite and ruff: see the result file.

## Not verified

- The regroup on his machine through the installed app (measured on copies only, with this branch's code).
- A site batch that a sync saves across several sitemaps: a minute counts as a batch once it holds 30 pages; pages
  saved earlier in that sync keep their rank until their game regroups again. Batches seen hold thousands of pages,
  so the first sitemap carrying one most likely already passes 30; no test produces the split case.
- Two Point Hospital's order (no outside date for v1.30.0). Re-Entry, Academy Love Saga, Wanderstop and Wildmender
  only by consistent dates.

## Found on the way (release identity, `catalog_titles.py`; not changed here: they move the order inside a scheme)

- 549 build pages carry a day as their "build" (`build-29022024-0xdeadc0de`, DDMMYYYY): they compare as numbers inside
  the build scheme (Remnant 2's Build 29022024 ranks above Build 23042024).
- Dotted versions that mix a counter (Luma Island `v1.20139` of 2025 above `v1.1.11.26948` of 2026).
- One version family split between "number" and "dotted" (Killer Bean `v0061` and `v0071h`), so dated evidence
  decides between them.
- Suggest one issue for these; the first page of those games depends on them.

## Requests for the parent

- Update issue #16's acceptance with the corrected item above, and decide on the v43.15.3 consequence.
- Optional: open an issue for the release-identity findings above.
- Nothing needed in files I do not own; no new dependency; `catalog_store.py` untouched (no column added).
