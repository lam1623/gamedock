# Brief: #16 newest release first when a game mixes "Build N" and "vX" pages (child: order)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/16 (read its body and acceptance first).
Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety), then the rules of
`docs/evidence/2026-11-10-wave2/WAVE.md` (copies only, no windows, his app may be open; its baseline and ownership
table are replaced below). You are the only child running.
Branch `fix/16-newest-release-order`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-16-newest-release-order`,
base main `8ac4490` (the owner's installed build: full suite 1064 passed, gate `gdgate-parent-wave2g-004633`). Full
suites only through `bash docs/evidence/2026-11-10-redesign/run-gate.sh order "$PWD"`. The suite is offline.
Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-order/`.

Not the owner's report: the #15 child noticed Project Zomboid's newest version listed below builds of April, and the
parent traced it. The earlier rule (release identity before the sitemap lastmod, `_rank_keys` in `catalog.py`) is a
deliberate fix from #4: the catalog site re-dates old pages in batches, so a plain lastmod order put old releases
first (it corrected 4,290 games). Keep that property; fix the burying of a new page whose naming is in the minority.

## Measured (parent, his catalog read-only, 2026-11-10 23:30 to 2026-11-11 00:57)

- 96,171 pages in 27,618 games: 36,022 named by a Steam build, 37,434 by a version; only 26 pages have their real
  heading read (`title_verified = 1`), the rest are parsed from the URL slug. Opening a game page reads its heading
  and re-parses the page (`_reparse`), which can move it to another scheme.
- Project Zomboid: 46 pages (36 builds, 9 versions, 1 with neither). Today its first page is
  `project-zomboid-build-23177452-free-download` (lastmod 2026-11-10 13:45, the newest). Its heading reads «Project
  Zomboid Free Download (v42.22.2)»: the site updated that page in place. Once re-parsed it is a version page and drops
  to 37th, behind 35 build pages and "v43.15.3"; the game's latest becomes "Build 22869276". 13 of its pages share
  the lastmod minute 2026-04-25 10:48-10:49 (a re-date batch). Seen on a copy where a probe opened the page
  (`.tmp/gamedock-wave2/as-parent/state/catalog/catalog.sqlite3`); his own catalog still shows the slug title.
- "Project Zomboid V43 15 3 0xdeadcode" (slug title, lastmod in the April batch) outranks v42.22.2 inside the version
  scheme; by date its neighbours are 42.14.1 and 42.17.0. The issue says both "inside one scheme the value order
  stays" and "v42.22.2 is first": on this game both cannot hold if that page is really v43.15.3. Read its heading (one
  page read) and decide from evidence; if a rule in the acceptance must change, write the corrected rule and its
  measurement in the handoff (the parent updates the issue).
- 4,128 games have pages in more than one scheme. A quick count of "the newest-dated page is not first" gave 934 but
  is inflated by single re-dated pages (approachinginfinity: an old Build 15256060 re-dated 2026-09-06).

## What to deliver

1. A measurement over a copy of his catalog (sqlite backup API; never open `~/.local/share/gamedock` for writing):
   for the games that mix schemes, how many change their first page under your rule, and 20 of them checked by hand
   (real headings read for those whose slug is ambiguous: at most 40 page reads in total, at the catalog's own pace
   through `catalog_http`), each with the old first page, the new one and why the new one is right. Commit the probe
   and its JSON under `docs/evidence/2026-11-11-order/`.
2. The ordering: one rule used by `_rank_keys` (stored order, the card, the version list with Recomendada),
   `_newer` (`check_game_updates`), `recommend_version` and the game's latest. Evidence a re-date cannot fake decides
   across schemes: the parent's candidates are a lastmod no other page of the same game shares (not in a batch) and
   Steam build numbers as a global clock (the catalog's own dated build pages map numbers to dates). Measure them,
   choose, write the decision in the handoff. Bump `GROUPING_VERSION` so stored games regroup, and measure that regroup
   on a copy of his catalog (it runs once, on his first catalog open after the update): report the seconds and what the
   reader sees meanwhile.
3. Tests first (RED on the base): fixtures shaped like Project Zomboid (both schemes, a re-date batch, a page re-parsed
   after its heading is read), the earlier #4 cases still green (re-dated old pages never jump first), and the update
   check following the same order. Smallest change that satisfies this; no new module, flag or guard without a failing
   test that needs it.

## Work, in order (commit after each; first commit within about 15 minutes)

1. RED tests from the facts above. 2. The measurement probe and its JSON. 3. The rule, GREEN, the regroup measured.
4. The 20 hand checks and a before/after table for Project Zomboid on the copy where its heading was read
   (`as-parent`), plus his own catalog's copy. 5. Full suite through the gate, ruff, handoff, result.

## Ownership (anything else: ask in the handoff)

`src/gamedock/catalog.py` (ordering, regroup, the update and recommendation paths), `src/gamedock/catalog_titles.py`
(release identity), `src/gamedock/catalog_store.py` (only if a column is needed; added in place like `MEDIA_COLUMNS`),
your own new test files (`tests/test_version_order.py`, fixtures beside it), `docs/redesign-contract.md` (append a
section), `docs/redesign-order-handoff.md`, `docs/evidence/2026-11-11-order/*`. Existing tests may change only where the
new rule changes an expected order: list each one in the handoff with the reason.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock`; no Proton, Wine, game or
installer; offscreen Qt only; never push. Commits end with `Refs #16` and the `Co-Authored-By` trailer, never a closing
keyword. Handoff `docs/redesign-order-handoff.md` and result `docs/evidence/2026-11-11-order/order-result.json`
committed, then report as COMMON.md says.
