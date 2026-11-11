# Handoff: names2 child (#18, release names #17 left as they were)

Branch `fix/18-release-names-left`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-18-release-names-left`, base main `3f7a5c0` plus the brief
commit `c070bc2`. Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/18. Nothing pushed.

## What changed

`src/gamedock/catalog.py` (only where release identity, evidence and the clock meet):

- New `_identities(rows, trusted, clock)`: `release_identities` (#17), then `catalog_titles.decimal_identities`, then
  two clock readings for builds shaped like days, each only on a page whose lastmod is trusted (in no site batch and
  no game batch):
  - kind 4: a "date" read from a DDMMYYYY build becomes the Steam build when its lastmod is within `CLOCK_LATE` of the
    clock's date for that number and more than `YEAR` after the day it spells, unless the page's group is in
    `DAY_GROUPS` (0xdeadcode / 0xdeadc0de);
  - kind 3: a "build" shaped YYYYMMDD becomes that day when its lastmod is 0 to `DAY_LATE` (60 days) after the day
    and the clock dates the number (if at all) more than `CLOCK_LATE` after the lastmod.
- `_rank_keys` computes the trusted set before the identities (the same rule as before, moved up) and takes its
  identities from `_identities`. `_regroup` selects `grp` too. `GROUPING_VERSION` 4 -> 5.

`src/gamedock/catalog_titles.py`: new `decimal_identities(identities, releases)` (pure). In a major whose dotted
versions all have two numeric parts, every pair the two readings order differently (compared three-way on the
actual values: the dotted value against the decimal value, so 1.01/1.1 counts and 1.1/1.10 does not), dated on two
different days by trusted lastmods, votes for the reading its dates follow. With 2+ decimal votes and at least 5
times as many as integer votes, those versions get decimal values (minor right-padded, its length as tie-break, so
3.2 < 3.20).

`_newer`, `_updated_in_place`, `_order_evidence` and every API shape are unchanged.

## Decisions per kind (priority 4, 3, 1, 2), each with its evidence

Measured on a copy of his catalog (sqlite backup API; 96,171 pages, 27,618 games, stamp `2:2`):
`names2-base.json` (base tree), `names2-change.json` (branch against base), `measure_names2.py`.

1. Kind 4, day-shaped Steam builds: SHIPPED. 507 build pages in 259 games read as days; 501 are 0xdeadcode pages, 6
   are not; 120 were posted more than a year after the day they spell. Four pages also sit within 60 days of the
   clock's date for their number: Aooni 18112020 and Idle Fleet 25012016 (no group) and two 0xdeadcode pages: Melty
   Blood Type Lumina 24052024 and Handball 17 17112016. Handball 17 was released on 11 Nov 2016 (Wikipedia; one web
   search), so 17 Nov 2016 is six days after its launch, while the build reading would make it a January 2025 Steam
   build of a 2016 game: the clock fit is a coincidence, so the group decides, as #17 measured (502 of its 507
   day-shaped builds are days). Changes: 0 first pages, 0 reorders today (Aooni and Idle Fleet have one release page
   each, as the issue said). The reading shows in the next pages and in the update check (tests).
2. Kind 3, YYYYMMDD builds: SHIPPED. 46 pages in 43 games; 26 spell a day after their post (Steam builds, unchanged);
   the rule reads 3 as days, exactly the three the issue named (Noita 20240812, Arizona Sunshine 2 20240430, The
   Troop 20241125). The Troop's 20250929 (posted 7 days after that day, 1 day after its clock date) fits both
   readings and stays a build. Changes: 0 first pages, 2 reorders (The Troop, Noita; `hand-checks.md`).
3. Kind 1, decimal-style versions: SHIPPED. 88 games, 766 two-part pages where the two readings disagree on some
   pair; 57 games' dates favour the decimals, 10 the integers, 21 tie (most with no dated pair). Variants measured:
   any decimal majority changes 24 first pages (adds four games on a single date pair and Heading Out at 3 to 1), no
   contrary vote at all changes the same 19 but leaves Liar's Bar (27 to 1: its only contrary vote comes from its
   v0.86 page re-dated alone on 2026-04-29), the shipped 5-to-1 margin changes 19 first pages and reorders 40 games.
   Hand checks: 19 of 19, 11 right by Steam news, 8 probably right by dates, 0 wrong. Of the issue's examples: Liar's
   Bar, Hellish Quart and 1000xResist are fixed; Night Runners Prologue (one date pair, 0.9973 vs 0.998, three days
   apart) stays below the 2-vote floor, so it keeps its order (first page unaffected); Pyrene's 1.50476 (2024) is
   not a decimal (as a decimal it is still above 1.21 of 2025): both readings agree, no rule applies.
4. Kind 2, numbers beside dotted versions: NO RULE. 889 pages in 374 games: 14 pages (7 games) share the digits of a
   dotted sibling (one release posted in two names), 30 pages (13 games) fit a sibling's digit count and first part
   (dot dropped), 845 pages (363 games) fit no dotted sibling at all (store or GOG ids, other widths). Re-reading
   the dot-dropped 30 with the sibling's widths changes 2 first pages: Cyberpunk 2077's v208 becomes "2.08", a
   version Steam news never names (2.0 ... 2.13, 2.2, 2.21, 2.3, 2.31, 2.5); Luna Abyss's v1300 becomes 1.3.0.0, its
   page dated only by a site batch and Steam naming no 1.3. The rule invents one version and cannot check the other,
   so dated evidence keeps ordering this kind across schemes, as #17 left it (Remnant 2's guard stays green).

Never moved, as required: the 0xdeadcode days (the rule excludes the group; Remnant 2's tests green), the #16
Project Zomboid cases (`tests/test_version_order.py` green), the #17 families (`tests/test_release_names.py` green).

## Measured on copies

- Branch against base (`names2-change.json`): 42 games reorder, 19 change their first page, all from kind 1. The
  probe's candidates on the base predicted exactly these 42 games (checked set equality).
- Regroup (`regroup-timings.txt`): on his first catalog open after the update, in the first grouped call
  (`search_games`, off the UI thread on the catalog workspace's pool): 1.86 to 1.94 s on this branch against 1.61 to
  1.66 s on main, from his copy as it is (`2:2`) and from a copy stamped `2:4` (what the installed build leaves);
  second call 0.001 to 0.006 s. Meanwhile the catalog page shows its skeleton cards and «Cargando», as with #16/#17.
  A first pass gave 3.3 s from `2:4`; alternated runs showed that was load from his session.

## Tests

- New `tests/test_release_names_left.py`, 9 tests from the real slugs and lastmods (Aooni, Idle Fleet and Handball 17
  each get one synthetic page of another scheme, named so, because a single page cannot show its reading):
  Aooni (order and update check), Idle Fleet, the Handball 17 0xdeadcode guard, The Troop, the Tiny Rogues guard,
  Liar's Bar, Hellish Quart, Dragon is Dead (order, card label, update check), the Fears to Fathom guard.
- RED on the base (`red-on-base.txt`, the base implementation as committed): 6 failed, 3 passed (the three guards).
- Existing tests changed: none.
- Scoped (`tests/test_release_names_left.py tests/test_release_names.py tests/test_version_order.py
  tests/test_catalog_games.py tests/test_catalog_titles.py tests/test_catalog_recommend.py tests/test_catalog.py
  tests/test_recommend_ui.py tests/test_artwork.py tests/test_likes.py`): 310 passed. Full suite and ruff: see
  `docs/evidence/2026-11-11-names2/names2-result.json`.

## Not verified

- The regroup through the installed app on his machine (copies only, this branch's code).
- 8 of the 19 changed first pages rest on page dates only (their Steam news names no version, or no app matched:
  Beneath); `hand-checks.md` lists them.
- Kind 3 days still feed the build clock (deciding a day needs the clock first); 3 pages in buckets of hundreds.
- Night Runners Prologue keeps v0.9973 above v0.998 (one date pair is below the rule's floor).

## Budget

- Steam: 41 requests, one over the brief's 40. `hand_checks2.py` looked for app ids in the copy's `steam_matches`
  (45 rows, none for these games), then searched the store for all 21 games (21 searches) and fetched news for the
  20 it matched (20). No other Steam request was made. Catalog page reads: 0 of 30.
- Commit `cf1ac88`'s message says "Luma Abyss"; the game is Luna Abyss (`hand-checks.md` is right). Commit
  `5512f79`'s message calls Handball 17's 17112016 "the game's 2016 release day": it is six days after the release
  (11 Nov 2016); the files say so.

## Requests for the parent

- Issue #18's acceptance: item 2 holds as written, with "outside the 0xdeadcode group" made explicit (Handball 17's
  day, six days after its release, also fits the clock). Item 1: kinds 4, 3 and 1 shipped and kind 2 left with its measurement (above).
- Nothing needed in files I do not own; no new dependency; no existing test changed.
