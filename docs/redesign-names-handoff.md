# Handoff: names child (#17, release names misread inside a naming scheme)

Branch `fix/17-misread-release-names`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-17-misread-release-names`, base main `07c80b6` plus the brief
commit `39729a1`. Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/17. Nothing pushed.

## What changed

`src/gamedock/catalog_titles.py`:

- `release_identity(version, build, posted="")`: a day written DDMMYYYY (as a "build" or a plain number) or DD.MM.YYYY
  is the "date" scheme, value YYYYMMDD. It is not a day when its year is before 2014 or when the day is after `posted`
  (the page's lastmod). A date name may carry a letter ("20260415a"). A plain number with a letter hotfix ("0071h")
  is the "number" scheme (it was "dotted").
- New `release_identities([(version, build, posted), ...])` for ONE game: as above, plus a bare counter (a plain number
  of 3+ digits, or major.counter with 4+ digits and a major the family uses) within a factor two of one of the
  counters that end the game's dotted versions (3+ numeric parts, last part 3+ digits) reads as the version of the
  family member with the highest counter not above it (else the lowest), with its own counter.

`src/gamedock/catalog.py` (only where identity and the clock meet):

- `_rank_keys` takes its identities from `release_identities` (with each page's lastmod), and a date-scheme page's
  evidence is the day of its identity (a day build has no version text), through `_version_date(value[:8])`.
- `_order_evidence`: a "build" that reads as a day never feeds the build clock. `_clock_date` is only reached for the
  build scheme, so a day is never dated by the clock.
- `GROUPING_VERSION` 3 -> 4.

`_newer` and `_updated_in_place` keep the per-page `release_identity` (no test needs more; see "Not changed").

## Decisions, each with its evidence (`names-base.json`, `names-change.json`, `hand-checks.md`)

1. Day-shaped builds read as days. 513 build pages in 265 games are DDMMYYYY with a year from 2014; 502 of the 507
   build pages of the 0xdeadcode group are such days; no page reads only as MMDDYYYY. Under the base rule the build
   clock dated 470 of them, and they formed 7 clock buckets of their own ("40", "50", "70", "241", "270", "290",
   "300"); removing them moves 54 of the 162 remaining buckets by more than 7 days (up to 73 days at the newest
   buckets, 258-265), median 0. Remnant 2's "v402459 Ultimate Edition": yes, the same family read as a plain number
   (402.459, like "v402158" = 402.158); dated evidence already places both between v408.516 and v402.015 on the base
   and on this branch (`test_remnant_2_numbers_without_the_dot_keep_their_place_in_the_family`, a guard), so no rule
   for numbers that drop the dot was added.
2. The year floor 2014: the three day-shaped builds with earlier years (Dyson Sphere Program 13102004, Ultimate Ragdoll
   Game 21082005, Chrono Ark 18112012) are Steam builds of games that did not exist then; the earliest real day seen is
   Sonic & All-Stars Racing Transformed's 15012014 (0xdeadcode).
3. A day after its page's lastmod is a Steam build: six pages name a day after they were posted, five of them in 2038
   and 2039 (Back to the Dawn's "Build 15012039" of 2024-07-14, Bloons TD 6's 20042039, It Has My Face's 21072038),
   which the first version of the fix put at the top of their game; plus Undercover Fools' 08082025 posted 2025-06-13.
   So 507 build pages read as days in his catalog.
4. DD.MM.YYYY dotted versions and DDMMYYYY plain numbers (found while measuring): 266 pages in 65 games and 17 pages in
   16 games; 141 dotted ones can only be DD.MM, none only MM.DD; two-digit day and month are required ("1.2.2078" is a
   counter version, not a date).
5. Counters: the measured examples split three ways. (a) Luma Island's "v1.20139"/"v1.19559" and Killer Bean's
   "v0059" ... "v0071h" continue the counter that ends their dotted family (Steam news: v0.100.055 on 2026-06-09, then
   v0056 ... v0071 on 2026-08-21), and so do The Universim's "v46191" (= 1.0.0.46191), Aliens: Fireteam Elite's
   "v114949" (= 1.0.5.114949), Space Marine's "v4326" (= 1.0.1041.4326). (b) Two-part versions whose long second
   part is a minor or a date, with no counter family to join: Wildermyth "1.16551" (1.16+551 beside 1.16.539),
   Realpolitiks 3 "1.250911", House Flipper "1.26173", Hades II "0.125588", Pyrene "1.50476". (c) Numbers far from
   any counter: Skyrim's GOG "v70738" beside v1.6.1170 and v0.1.3905696. A rule that reads every major.NNNNN as a
   counter below any minor (tried on paper) breaks (b): House Flipper's first page would become 1.2524; so the counter
   reading needs a family of counters and a counter within a factor two of one of them, which keeps (b) and (c) as
   they were. Pyrene and 1000xResist stay as on the base (their two-part pages read as minors; see Not fixed).
6. Plain numbers with a letter: 80 pages in 24 games; 19 of those games also have plain numbers (Escape Simulator
   34992r beside 33085, Darkest Dungeon 26186a beside 27890), 1 has dotted versions only. So "0071h" joins the number
   scheme.
7. `GROUPING_VERSION` instead of `PARSER_VERSION` (the brief asked for a PARSER_VERSION bump): the fix changes no
   parsed column (version, build, label and vsort come out the same), only how stored pages are ranked, which the
   grouping stamp covers. A PARSER_VERSION bump would re-parse all 96,171 pages for identical results: 4.2 s instead of
   1.7 s (`regroup-timings.txt`). The parent can still bump PARSER_VERSION if he prefers; nothing else changes.

## The one-time regroup (measured on copies of his catalog, `regroup-timings.txt`)

- Runs on his first catalog open after the update, in the first grouped call (`search_games`), on the catalog
  workspace's worker pool (`CatalogWorkspace` runs every backend call off the UI thread). From his copy as it is
  (stamp `2:2`): 1.70 to 1.80 s over three runs; from a copy the #16 build already regrouped (`2:3`): 1.68 to 1.75 s;
  main does 1.50 to 1.56 s. Second call: 0.004 s. Meanwhile the catalog page shows its skeleton cards and «Cargando»
  (`_show_skeleton`, `catalog.loading`); the window stays responsive. A library update check or "Para ti" started then
  waits on the same lock, as with #16.

## What changes for him (`names-change.json`)

110 games change their first page: 62 because their old or new first page is a day build, 10 a DD.MM.YYYY version, 3
a DDMMYYYY number, 9 a counter, 2 a number with a letter or another number beside dotted versions, and 24 because the
evidence of their other pages moved (the cleaner build clock, or a counter no longer capping its family: Luma Island's
v1.1.11.26948 was capped at 2025-03-06 by v1.20139 and is now first).

Hand checks (`hand-checks.md`, Steam news, 17 requests, no catalog page read): 15 games, 11 right, 3 probably right
(Enshrouded, Baldur's Gate 3, Luma Island), 1 unverified (Grand Theft Auto V: its news has no version numbers), 0 wrong.

## Tests

- New `tests/test_release_names.py`, 14 tests from the real slugs and lastmods: Remnant 2 (day builds read as days,
  their order, never dated by nor feeding the clock, the v402459 placement guard), Luma Island (counter order through
  `release_identities`, its dotted pages in `get_game`), Killer Bean (compact counters continue v0.100.x, the card shows
  v0071h; v0071 < v0071h), Steam builds stay builds, Back to the Dawn's 2039 "day", Wildermyth and Skyrim guards.
- RED on the base (`red-on-base.txt`: base `catalog_titles.py` and `catalog.py` swapped in, restored by sha256): 12
  failed, 2 passed (the Steam-build guard and the Remnant v402459 placement guard). Three of the 12 fail on the base
  only because the new API is missing (`test_a_two_part_version_without_a_counter_family_keeps_the_dotted_reading`,
  `test_a_number_far_from_every_counter_of_the_family_keeps_its_scheme`, and the first assertion of
  `test_a_day_after_the_page_was_posted_is_a_steam_build`, which takes `posted`); they guard the rule's limits. The
  first RED commit (`a3a2951`) had 11 tests (9 failed); the two Luma identity tests then moved to
  `release_identities` (a family rule cannot be per page) and three tests were added with the rule's limits.
- Existing tests changed: none. `tests/test_version_order.py`, `tests/test_catalog_games.py` and
  `tests/test_catalog_titles.py` pass unchanged (Project Zomboid's v43.15.3 cap included).
- Scoped and full counts, ruff: see `docs/evidence/2026-11-11-names/names-result.json`.

## Not fixed (measured, left for a decision)

- Plain numbers beside dotted versions that are not counters: 888 pages in 373 games still compare across schemes by
  evidence. Kinds seen: the dot dropped (Remnant 2 v402459 = 402.459, The Thaumaturge v72719 = 72.719, Cartel Tycoon
  v1096429 = 1.0.9.6429), likely store or GOG build ids (Skyrim's GOG v70738, Hollow Knight v7442300), others. Reading the dot back
  in needs per-game width rules; no hand-checked example needed it (dated evidence orders Remnant 2 right).
- Decimal-style versions: Liar's Bar 0.93, 0.956, 0.97, 0.98, 0.985 (its page dates follow the decimals; the dotted
  order puts 0.956 above 0.98), Night Runners 0.9973 (2024-02-24) above 0.998 (2024-02-27), Hellish Quart 0.4363
  (2025-02) above 0.454 (2026-02), Pyrene 1.50476 (2024) above 1.21, 1000xResist 1.16488 above 1.30 (2026). "1.16"
  against "1.9" means the opposite in other games, so no rule without a per-game decision.
- YYYYMMDD builds: 46 pages are shaped like days, but real Steam builds 20,0xx,xxx to 20,3xx,xxx have the same shape
  (Microtopia's 20000520 of 2025-09). Three are provably days (posted long before the clock date of that number):
  Arizona Sunshine 2 20240430 (posted 2024-05-01), Noita 20240812 (2024-08-19), The Troop 20241125 (2024-12-04).
  They stay Steam builds.

## Not verified

- The regroup through the installed app on his machine (copies only, this branch's code).
- Six day-read builds come from other groups than 0xdeadcode and could be Steam builds that look like days: Aooni
  18112020 (posted 2025-05-27, which also fits Steam build 18.1M of 2025-04), Cyber Knights: Flashpoint 17042021,
  Hunt the Night 04052023, Idle Fleet 25012016, and the two Marvel Ultimate Alliance repacks 30082016 (the 0xdeadcode
  pages of both games name the same day). A random 8-digit Steam build reads as such a day with odds of about 3 in
  10,000, so a few of the 35,857 build pages may be misread; none was found among the hand checks.
- Grand Theft Auto V's first page (v1.73 over build 3351): no outside source checked.

## Requests for the parent

- Accept `GROUPING_VERSION` 4 instead of a PARSER_VERSION bump (decision 7), or bump PARSER_VERSION yourself (4.2 s
  regroup instead of 1.7 s, same result).
- Issue #17's acceptance: the counter item can say "within a factor two of a counter that ends the game's dotted
  family"; the split-family item holds for counters (Killer Bean) and leaves the dot-dropped numbers (Remnant 2's
  v402459, ordered right by evidence) to a later issue if wanted. Optional new issues: decimal-style versions,
  dot-dropped numbers, provable YYYYMMDD days (lists above).
- Nothing needed in files I do not own; no new dependency; no existing test changed.
