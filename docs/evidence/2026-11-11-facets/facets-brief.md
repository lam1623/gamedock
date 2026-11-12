# Brief: #19 organize the catalog by genre and year (child: facets)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/19 (read its description and acceptance first).
Lino, 2026-11-11: «permita organizar el catalogo por genero ano  y eso»
Then the parent asked whether «y eso» also meant sorting by developer or filtering by tags; Lino: «si estaru bien
tambien» ("sí, estaría bien también"). Items 6 and 7 below come from that answer.

Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety), then the rules of
`docs/evidence/2026-11-10-wave2/WAVE.md` (copies only, no windows, his app may be open; its baseline and ownership
table are replaced below), then the catalog sections of `docs/redesign-contract.md` and
`docs/redesign-artspeed-handoff.md` (#15: `steam_matches`, the Steam pace, covers) and `docs/redesign-likes-handoff.md`
(#14: `steam_items`, tags and their names, the "Para ti" chip). You are the only child running.
Branch `feat/19-organize-catalog-by-genre-year`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-19-organize-catalog-by-genre-year`, base main `f076c36` (the
owner's installed build: full suite 1147 passed, gate `gdgate-parent-wave2k-103617`). Full suites only through
`bash docs/evidence/2026-11-10-redesign/run-gate.sh facets "$PWD"` (exit 3 means the suite was cut). The suite is
offline (`tests/conftest.py` refuses non-loopback connections): network data comes from recorded fixtures.
Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-facets/` (the parent's probes are there:
`probe_steam.py`, `probe_site.py`, `probe_query.py` and their JSON; reuse them).

## Measured (parent, 2026-11-11, installed build `f076c36`, his catalog read-only)

- 27,668 catalog games from one site (repack-games.com, 96,230 pages). Sorts `SORTS = ("recent", "az")`, filters
  `FILTERS = ("all", "installed", "updates")` (`catalog.py`); the toolbar holds `catalogSearchInput`, `catalogSort`
  (a QComboBox: «Más recientes», «A-Z») and the `catalogForYouButton` chip, then `catalogCount`; refresh progress
  shows in `catalogSyncBar` (`ui/catalog_games.py`).
- `games.genres` (JSON list) and `games.release_date` (Spanish text, «27 AGO 2026») exist, filled by `appdetails` when a
  page is opened: 25 of 27,668 games have them. 160 games have a Steam appid (`steam_matches`, one store search per
  title through `steam_store.match`, at `RATE = 1.0` request/s with `BURST = 4`). `steam_items` is empty on his data.
- No keyless app list (`ISteamApps/GetAppList/v2`: 404; `IStoreService/GetAppList`: key required). The site's
  WordPress API is closed (403/401); out of scope.
- `IStoreQueryService/Query` (as `steam_store.similar` calls it, keyless) with filters `released_only` and
  `include_games`: `metadata.total_matching_records` 137,414; `count` up to 1,000 answered (0.7 s, 1.3 MB with
  `include_basic_info`, `include_release` and 12 tags); `start` 50,000 and 120,000 answer. Whether pages keep one order
  across requests (no repeats, no gaps) is NOT measured: measure it, and choose a `sort` that keeps it if the default
  does not. `include_basic_info` brings short descriptions (most of the bytes): measure without it.
- `IStoreBrowseService/GetItems`: 200 ids per request answered (1.4 s; the code caps `MAX_ITEMS = 50`), with
  `release` (`steam_release_date`, `original_release_date`, `is_early_access`), `tags` (tagid, weight), developers,
  publishers, `reviews.summary_filtered` (review_count, percent_positive, review_score 0-9, a Spanish label).
- Tag names: `store.steampowered.com/tagdata/populartags/spanish` (and `/english`), keyless, 429 tags (#14 measured
  `IStoreService/GetTagList` too, see its handoff). Genres are tags: 19 Acción, 21 Aventura, 122 Rol, 9 Estrategia,
  599 Simulación, 597 Casuales, 701 Deportes, 699 Carreras, 128 Multijugador masivo, 492 Indie, 493 Acceso anticipado,
  113 Free to Play; sub-genres and themes are tags too (1662 Supervivencia, 1667 Terror, 1695 Mundo abierto,
  7332 Construcción de bases, ...).

## What to build (his words decide; the parent's reading is marked)

1. **Map and match** (the core: today the facets exist for 25 games). Page the store through Query at the app's Steam
   pace (its existing rate limiter), keeping per app only what the facets and the matching need; measure bytes, time
   and the database growth, and keep the growth small. Match every catalog game LOCALLY with the acceptance rule of
   `steam_store.match` on the game's title (and edition), so a local match accepts exactly what a search match would.
   Ambiguous names (two apps, one normalized name) are decided by evidence (the release before the game's first
   catalog page, then reviews) or left unmatched. Write `steam_matches` for accepted matches only: the 160 games
   already matched by search must keep their appid (hand-check any disagreement and report it).
2. **Facets per game**: genres (parent's reading: Steam's genres without the non-genres Indie, Acceso anticipado and
   Free to Play, plus the sub-genres and themes most frequent in his catalog, at most about 20 menu entries, chosen
   from the measured counts; names from Steam in Spanish and English), the year it first came out (parent's reading:
   `original_release_date` when set and earlier, else `steam_release_date`; check a few against the store) and the
   rating (review score, then review count).
3. **Background job**: on the first catalog open after the update and with each catalog refresh, honouring
   `auto_refresh_catalog` as the refresh does (the automatic refresh is decided in `updates.py`, lines 59-72, with
   `catalog_max_age_hours`; hook the job where the automatic and the manual refresh both pass, inside the catalog
   service, and ask in the handoff if that is impossible); a full store pass at most once a week, new catalog titles
   matched against the stored map in between; resumable after a cancel or a close (pages done are kept); progress as
   one line in the catalog's sync bar; the grid stays usable meanwhile.
4. **Catalog UI**: «Género» and «Año» (decades) as single choices beside the sort, each entry with its count for the
   current search, the active choice on its button, «Todos» first to return; sorts «Lanzamiento: más nuevos»,
   «Lanzamiento: más antiguos» and «Mejor valorados» beside «Más recientes» and «A-Z» (parent's reading of «y eso»);
   filters, sort and search combine and `catalogCount` follows them; «Sin clasificar» as the last entry of both
   choices, so no game is lost. The catalog game page shows its genres and year from the stored facets. "Para ti":
   decide whether the filters apply inside it or are disabled while it is on, and record why.
5. Spanish first, English parity, short labels (the toolbar must fit at 1100x740 beside the search field), the
   existing chip and combo styles, no new accent colour, every control reachable by keyboard.
6. **Etiquetas** (his answer): choose one or more of the Steam tags the catalog's games carry, the most frequent
   first, each with its count for the current search, findable by name (429 tags exist); a game shows when it has
   every chosen tag, as in Steam's store. Keep per game the tags Steam weighs highest (measure how many are worth
   keeping), names from Steam in Spanish and English.
7. **Developer** (his answer): a sort by developer (A-Z by developer, then title); the catalog game page names the
   developer. Developers come with `include_basic_info` (Query or GetItems): measure the bytes of each way and take
   the lighter one.
8. Parent's reading for 4, 6 and 7: under the release, rating and developer sorts each card shows the value it is
   sorted by (the year, the rating, the developer) where it shows its second line today, so the order reads at a
   glance.

Priority when time runs short: 1-5 first (the classification, Género, Año, the release and rating sorts, «Sin
clasificar»), then 6, then 7 and 8; what is left goes in the handoff.

Smallest change that satisfies this; no new module, flag or guard without a failing test that needs it. Never move
the release order of #16-#18, the marks and "Para ti" of #14, or a cover #15 already resolved.

Side measurement for #15 (its open item: the first visit of titles never seen waits about 1 s per title for a store
search): with the local matches in `steam_matches`, measure the first visit of unvisited cards before and after on a
copy (copy `docs/evidence/2026-11-10-wave2/artspeed-probe.py` into your scratch dir), report the numbers; do not
change `artwork.py`.

## Work, in order (commit after each; first commit within about 15 minutes)

1. The measurement probe and its JSON under `docs/evidence/2026-11-11-facets/`, on a copy of his catalog (sqlite
   backup API): one full Query pass (at most two more during the whole work), page-order check, local matching,
   coverage (matched share, with genres, with a year), 40 random matches checked by hand against the store (at most
   60 extra Steam requests in total, at the app's pace), the 160 existing matches compared, the genre list from the
   counts. 2. RED tests (recorded fixtures), the pass, matching and storage, GREEN. 3. `search_games` filters
   (genre, decade, tags) and sorts (release, rating, developer) plus the per-entry counts, GREEN. 4. The UI, GREEN, with fit tests at 1100x740, 1440x900 and 1920x1080 in both
   languages. 5. Captures over a copy of his data after a real classification pass: the toolbar with a genre and a
   decade chosen, each menu open (Etiquetas with two tags chosen), the grid under the release and developer sorts with
   each card's value, a game page with genres, year and developer, «Sin clasificar», the sync line while the pass
   runs; look at every capture and score it honestly. 6. Full suite through the gate, ruff, handoff, result. Stop at a
   clean commit at about five hours, whatever is left, with the handoff saying what is.

## Ownership (anything else: ask in the handoff)

`src/gamedock/steam_store.py` (the store pass and tag names, through its rate limiter), `src/gamedock/catalog_store.py`
(schema additions, in-place migrations like `MEDIA_COLUMNS`), `src/gamedock/catalog.py` (the job, the matching, the
facets, `search_games`), `src/gamedock/ui/catalog_games.py` (toolbar, game page facts), `src/gamedock/ui/catalog_strings.py`
(append keys), your new test files `tests/test_catalog_facets*.py`, `docs/redesign-contract.md` (append a section),
`docs/redesign-facets-handoff.md`, `docs/evidence/2026-11-11-facets/*`. Read-only: `artwork.py`, `recommend.py`,
`window.py`. Existing tests may change only where a new sort entry or filter changes what they count: list each one in
the handoff with the reason.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock` (copies through the sqlite backup
API only); no Proton, Wine, game or installer; offscreen Qt only; never push. Network only from your measurement and
capture probes, to Steam at the app's pace, within the request budgets above; nothing to repack-games.com. Commits end
with `Refs #19`, then a blank line, then the `Co-Authored-By` trailer; never a closing keyword. Handoff
`docs/redesign-facets-handoff.md` and result `docs/evidence/2026-11-11-facets/facets-result.json` committed, then
report as COMMON.md says.
