# Redesign handoff: recommend child (#8, "Recomendada" must point at a version that installs in one click)

Branch `feat/8-recomendada-manual-only`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-8-recomendada-manual-only`, base `813a036`
(plus the brief commit `10324e1`). Lino, 2026-11-10: «que la interfaz permita instalar todo de forma automatica o
dando click».

## M1 Backend: `CatalogService.recommend_version` (`src/gamedock/catalog.py`)

`recommend_version(key, *, cancel=None) -> {"key", "entry_id", "link", "checked", "loaded", "page"}`

- Walks the game's versions newest first (the `get_game` order) and returns the first one whose links include a
  `"kind": "auto"` link (direct, Pixeldrain, MediaFire); `link` is that version's `recommended_link`, which is then
  always automatic (`_recommended` ranks the automatic kinds first).
- A version whose page was never read is loaded through `details()`: the newest one always, at most
  `catalog.RECOMMEND_PAGES = 5` older ones per call (the parent's assumption from the brief; the owner did not set
  it). Pages already read (`details_loaded`) cost no request and do not use the bound. The walk stops at the first
  automatic version, or at the first unread page once the bound is spent.
- Cancellable: the event is checked before each read and passed to `details()`; both raise
  `GameDockError("Cancelado")`. Nothing is downloaded: only the version pages are read.
- A page whose real heading moves it to another game is not a candidate (counted in `loaded`, not in `checked`).
- No automatic version among those checked: `entry_id == link == ""`. `checked` counts versions examined,
  `loaded` pages read by this call, `page` is the refreshed `get_game` page (so the UI gets every link just read).
- Errors of `details()` other than cancellation propagate (the UI then hides its checking line and keeps the page as
  it is).

Verification: `tests/test_catalog_recommend.py`, 9 tests over a local `http.server` site (test_catalog fixtures):
walk to the newest automatic version (reads exactly v1.4, v1.3, v1.2 and nothing else, no mirror URL hit), newest
automatic with no read, the bound (newest + 5 reads, the 7th page never requested), cached pages free, nothing
automatic, cancel before and between pages, a moved page, refused keys, and the signature against the fake.
RED commit `84430dd` (9 failed), GREEN `40a7b5d`.

## M2 UI (`src/gamedock/ui/catalog_games.py`, `src/gamedock/ui/catalog_strings.py`)

- "Recomendada" marks only the newest version with an automatic link: judged locally from the pages already read
  (`GamePageView._known_recommendation`: stop at the first unread version), then from the `recommend_version`
  answer. A manual-only version is never marked; before the newest page is read no row is marked.
- After the page opens and the newest version's details come back (`load_details(key, None)`), when that version
  has no automatic link the workspace runs `recommend_version` in a worker (`recommend:<key>:<open token>`), with
  its own cancel event; one muted line under the hero actions says «Buscando una versión que se instale sola».
- The answer preselects the recommended version (source line and Instalar follow) unless the reader already picked
  a version (`_choose` sets `_picked`): then only the chip moves. Rows are never rebuilt for a recommendation: each
  `VersionRow` builds its chip hidden and `set_recommended` only shows or hides it (accessible name follows).
- The newest manual-only version stays in the list, selectable, with «Esta versión solo tiene enlaces manuales» and
  «Abrir en el navegador» (unchanged code paths).
- No automatic version among those checked: «Ninguna de las {count} versiones revisadas se instala sola» («La única
  versión no se instala sola» for a single version) in the same line; the selection stays on the newest version, so
  «Abrir en el navegador» stays. English parity in `catalog_strings.py`.
- Leaving the page (Volver, another game, closing) sets the run's cancel event; a late answer for a page that was
  left is dropped by the open token.

Verification: `tests/test_recommend_ui.py`, 6 offscreen tests over the fakes: preselection with the checking line,
no chip on the manual-only row, Instalar and the automatic source, the newest row still opening the browser; a
reader's pick survives the late answer with identical row geometry; the none line in Spanish and English; no check
for an automatic newest version; Volver stops a 30 s check at once. RED commit `82fcc02` (6 failed), GREEN
`70b6374`. The existing `test_manual_only_version_says_so_and_another_version_installs` and
`test_game_page_shows_versions_and_the_recommended_source` pass unchanged (5 repeated runs, no flake).

`tests/fakes_redesign.py` (additive): `FakeCatalog.recommend_version` with the real signature; each unread page costs
`recommend_page_seconds` (0.2 s, cancellable), like a real read. That wait is what keeps the old manual-only UI test
meaningful: it sees the newest version selected before the answer arrives.

## M3 Real data (copies of the owner's data, real services, branch `70b6374`)

Runs: `cd /home/lino/AI/personal/games/.tmp/gamedock-redesign && rm -rf rec-1-<size> && QT_QPA_PLATFORM=offscreen
PYTHONPATH=<worktree>/src /home/lino/.venv/bin/python realpreview.py --out rec-1-<size> --size <size> --game
satisfactory --game-wait 40`, one per size, both exit 0 (111.9 s for 1100x740), module printed = this worktree.

Captures (not committed; pictures go on the issue):
- `/home/lino/AI/personal/games/.tmp/gamedock-redesign/rec-1-1100x740/catalog-game-1100x740.png`
- `/home/lino/AI/personal/games/.tmp/gamedock-redesign/rec-1-1440x900/catalog-game-1440x900.png`

What both show (looked at by me): Satisfactory, 47 versions; primary action «Instalar» plus «Solo descargar», no
«Abrir en el navegador»; Fuente «Download Here, automática»; Versiones v1.2.4.1 (15 oct, first row, unmarked, not
selected), v1.2.4.0 P2P (13 ago, selected, «Recomendada»), v1.2.3.1hf, v1.2.3.1 P2P, v1.2.3.0 P2P, «Ver las 47
versiones». No checking or none line left (the walk had finished), no overlap or clipping at either size.

The copied catalog after the run (read-only query) explains it: v1.2.4.1 links are datanodes.to and gofile.io, both
manual; v1.2.4.0 has pixeldrain.com, www.mediafire.com and fileditchfiles.st (direct, `.iso`) among 26 mirrors, so
its recommended link is the fileditch direct link. The owner's original catalog had two Satisfactory pages read
(`satisfactory-free-download/`, `...-vi12/`); this run read v1.2.4.1 (the page's usual load) and v1.2.4.0 (one
`recommend_version` read).

## Totals

- Scoped: `tests/test_catalog_recommend.py tests/test_recommend_ui.py tests/test_catalog_games.py
  tests/test_redesign_ui.py tests/test_catalog_ui.py tests/test_redesign_contract.py`: 154 passed.
- Full suite through the gate (`gdgate-recommend-173141`, same tree as `70b6374`): 881 passed in 257.6 s
  (baseline 866 + 15 new). Its "network blocked" list is identical to the baseline gate's
  (`gdgate-parent-final2-164545`): the same six entries, none from this branch's tests.
- `ruff check src scripts tests`: clean.

## Not verified

- On real data: the checking line while the walk runs, the none line, and clicking the newest manual-only row
  (realpreview does not click; covered only by the fake-based UI tests).
- That fileditchfiles.st's direct link really downloads through the install pipeline (classified "direct" by its
  `.iso` path by the existing `downloads.classify`; nothing was downloaded here).
- The brief says `details()` is rate-limited; it is not: `catalog_http` has no pacing for source pages (only Steam
  has a token bucket). The walk reads at most 6 pages one after another per page open.

## Decisions

- The bound counts reads, not positions: cached manual-only pages are walked for free; the newest page's read does
  not count against the 5.
- A failed page read stops the walk with the error (no skipping), so a network outage never reads as "no version
  installs by itself".
- The checking and none lines sit in the hero under the actions (fixed hero height), so they never push the version
  rows down while the reader is choosing.

## Requests for the parent

1. `tests/test_redesign_contract.py`: add `"recommend_version"` to `CONTRACT_CATALOG` (the signature is pinned
   meanwhile by `test_recommend_version_signature_matches_the_fake` in `tests/test_catalog_recommend.py`).
2. Decide whether `details()` page reads need a pace (the brief assumed one exists).
3. UI copy, outside #8's scope: the source line shows the page's anchor text, and every Satisfactory mirror is
   labelled «Download Here», so the line reads «Download Here, automática» and the source menu lists 26 identical
   «Download Here, ...» rows. Showing the host (`pixeldrain.com, automática`) when the anchor text is generic would
   tell them apart; say if you want it in `catalog_games._link_text`.
4. Post the two captures on issue #8 (pictures go on the issue, not in commits).
