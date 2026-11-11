# Brief: #14 Me gusta / Me encanta, and recommendations from them (child: likes)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/14 (read its acceptance list first).
Lino, 2026-11-10: «y marcar me encata me gusta y que te recomiende en base a eso».
Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety). `docs/evidence/2026-11-10-wave2/WAVE.md`
holds this wave's rules; its ownership table is replaced by the one below (you are the only child running).
Branch `feat/14-likes`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-14-likes`, base main `a9e29dc`
(the owner's installed build: full suite 1007 passed, gate `gdgate-parent-wave2e-230358`). Full suites only through
`bash docs/evidence/2026-11-10-redesign/run-gate.sh likes "$PWD"`. The suite is offline (`tests/conftest.py`).

## Measured (parent, his real catalog, read-only, 2026-11-10 23:15)

- 27,618 grouped games. Steam data is sparse: 39 games carry `art_appid`, `steam_matches` holds 45 rows (39 with an appid),
  21 games have `genres` (Spanish names from appdetails, e.g. `["Casual", "Simuladores", "Acceso anticipado"]`).
- A title is matched to Steam by one store search at 1 request per second (`steam_store.RATE`, kept for politeness); no
  public batch matcher answers (`ISteamApps/GetAppList/v2` is 404). `IStoreBrowseService/GetItems` on
  `api.steampowered.com` (keyless, up to 50 appids per request) is already allow-listed and used for images
  (`steam_store.items`); check whether its `data_request` also returns store tags (`include_tag_count`) and what it costs.
- The library has one game (Satisfactory, catalog key `satisfactory`, appid 526870). The library game page (#12,
  `ui/game_view.py`) knows its catalog key (`artwork.catalog_key_for`).
- Pages: catalog game page `GamePageView` in `ui/catalog_games.py`; library game page `GameView` in `ui/game_view.py`;
  catalog grid in `CatalogWorkspace` (`ui/catalog_games.py`).

## What to build

1. Marks: "Me gusta" and "Me encanta" on a game (one click sets, one clears; one mark per game), on the catalog game page
   and on the library game page (by its catalog key; a library game with no catalog match shows no marks). Stored in the
   catalog's database per game key, kept across restarts. Glyphs: thumbs-up and heart drawn in muted ink (Lucide set,
   `ui/icons.py`), no sparkle, no new accent colour; the set state uses the app's existing selected style.
2. "Para ti" in the catalog: a row or filter that lists recommended games, each with its reason in a few words ("Porque te
   encanta Satisfactory" / "Porque te gusta X"), "Me encanta" weighing more than "Me gusta". Leave out installed games and
   games already marked. Empty state when nothing is marked: one line saying what to do.
3. The data behind it: measure first, then decide and write the decision in the handoff. Candidates must have real data
   to compare (genres, Steam store tags, developer/publisher, ...). Give coverage numbers: how many catalog games the
   recommender can score today, and after the enrichment you add. Any enrichment from Steam runs in a worker, bounded and
   polite (store and item API at 1 request per second, the existing buckets), cached in the catalog database, cancellable,
   and never blocks the UI. Prefer what one GetItems request gives for 50 apps over per-app requests. No new dependency.
4. Contract: new `CatalogService` methods named by you, added to `docs/redesign-contract.md` and `CONTRACT_CATALOG`
   (`tests/test_redesign_contract.py`), with matching fakes in `tests/fakes_redesign.py` (additive, real signatures).

## Work, in order (commit after each; first commit within about 15 minutes)

1. RED tests for marks (storage, one click set/clear on both pages, kept across a restart) and for the recommender on
   fixture data (weights, reasons, exclusions, empty state). Then marks.
2. The measurement of item 3 (bounded real-network probe over a copy of his catalog, at most about 100 requests; commit it
   under `docs/evidence/2026-11-10-wave2/`), then the recommender and its enrichment.
3. "Para ti" in the catalog, Spanish first with English parity, 1100x740, 1440x900 and 1920x1080 without sideways scroll.
4. Real-data captures over copies of his data (copy `/home/lino/AI/personal/games/.tmp/gamedock-redesign/realpreview.py`
   into your scratch dir `/home/lino/AI/personal/games/.tmp/gamedock-wave2/likes/` and extend it): Satisfactory marked
   "Me encanta" in the COPY, then "Para ti" with its reasons; look at every capture and score it honestly.

## Ownership (anything else: ask in the handoff)

`src/gamedock/catalog.py`, `src/gamedock/catalog_store.py`, `src/gamedock/steam_store.py` (additive), a new
`src/gamedock/recommend.py`, `src/gamedock/ui/catalog_games.py`, `src/gamedock/ui/game_view.py` (the marks only),
`src/gamedock/ui/catalog_strings.py` and `src/gamedock/ui/strings.py` (append keys), `src/gamedock/ui/icons.py` (add
names), `src/gamedock/ui/styles.py` (append one block at the end, headed `# --- #14 ---`), new files under
`src/gamedock/assets/icons/` (Lucide, with PROVENANCE), `tests/fakes_redesign.py` (additive), your own new test files,
`docs/redesign-contract.md` (append a section), `tests/test_redesign_contract.py` (`CONTRACT_CATALOG` only),
`docs/redesign-likes-handoff.md`, `docs/evidence/2026-11-10-wave2/likes-*`.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock`, his entries or Steam's folders; no
Proton, Wine, game or installer; offscreen Qt only; never push. Handoff `docs/redesign-likes-handoff.md` and result
`docs/evidence/2026-11-10-wave2/likes-result.json` committed, then report as COMMON.md says.
