# Handoff: #19 organize the catalog by genre, year, tags and developer (child: facets)

Branch `feat/19-organize-catalog-by-genre-year`, worktree
`apps/worktrees/gamedock/feat-19-organize-catalog-by-genre-year`, base main `f076c36`. Lino, 2026-11-11: «permita
organizar el catalogo por genero ano  y eso»; asked about a developer sort and tags: «si estaru bien tambien».

## Result in one paragraph

One background pass of Steam's store (138 keyless requests, about 5 minutes of transfer) builds a local map of all
137,415 released games; every catalog game is then matched to it locally with the store-search rule, and the matched
apps get their tags, developers, first release and reviews in 111 more requests. On a copy of his catalog that took
the facets from 25 games to 22,045 of 27,668 (79.7 %; 21,920 with a year). The catalog toolbar gains «Género» and
«Año» (single choices with counts, «Todos» first, «Sin clasificar» last), «Etiquetas» (several tags, all must
match, most frequent first, findable by name), and the sorts «Lanzamiento: más nuevos», «Lanzamiento: más
antiguos», «Mejor valorados» and «Desarrollador», under which each card shows its year, rating or developer. The
game page names genres, year and developer from the stored facets.

## Measured (docs/evidence/2026-11-11-facets/)

`facets-probe.py` on a sqlite-backup copy, at the app's Steam pace (`facets-measurements.json`):

- Page order: the default `IStoreQueryService/Query` order is not stable (the same 1,000 window asked twice shared
  no id; a shifted window overlapped 217 of 500). Sort 2 lists app ids ascending and repeats exactly (1,000 of
  1,000, shifted 500 of 500 in order). The full pass with sort 2 read 137,415 ids, 137,415 unique, 0 repeated,
  0 missing, in 138 requests and 305 s (the transfer is the bound; the 1/s bucket never waited).
- Bytes per 1,000 apps: ids only 17 KB, names 659 KB, release 698 KB, release + 20 tags 1.04 MB, + reviews
  1.19 MB, + basic info (developers) 1.55 MB. GetItems with basic info: 1.0 KB per app, 200 ids per request
  (400 refused with HTTP 400). Developers: Query basic info for every app would add 50 MB per pass; GetItems for
  the matched apps only is 22.6 MB, so the app asks GetItems (with tags, release and reviews in the same request)
  and pages the store with release and reviews only.
- Local matching (`steam_store.match`'s three tests over the map) on 27,668 games in 4 s: 22,043 accepted
  (21,316 exact, 323 title plus edition, 115 parsed store name, 289 decided by evidence: 131 by a release after the
  game's first catalog page, 158 by five times the reviews), 93 ambiguous left unmatched, 5,532 without any app.
- The games already matched by store search (338 on the copy, 160 when the parent measured): 334 agree, 0 differ,
  4 have no local match (two DLC, which the games-only map lacks, and CoffeeShop Simulator and Pathos, ambiguous)
  and keep their search match. The first rule disagreed on Voidbreaker: VOID/BREAKER left early access without an
  original date, so its store date (2026) ruled it out; an app with that shape now has an unknown first release,
  which never rules it out, and both agree.
- 40 random local matches against the store's own search (`check`, 50 requests): 40 agree. Years of 8 checked
  against appdetails: 7 equal; Spellcaster University reads 2019 (its early access, `original_steam_release_date`)
  where the store page shows its 2021 release. The 40 were drawn before the Voidbreaker change; all were plain
  exact matches, which that change does not touch.
- Tags per matched app: 15,315 of 22,045 have the full 20; 426 distinct tags already appear in the top five. The
  app keeps all 20 (Steam's own set, so «Etiquetas» filters as the store does).

Real classification on another copy (`facets-realpass.py`, `facets-realpass.json`): cut after 30 pages (58.8 s,
next page 30,000 kept), resumed by a new service: 108 more pages, matching, 111 GetItems requests, tag names; 251
requests, 158.5 MB, 8.3 min in total; 22,047 games with an app, 22,045 described. Database: 77.5 MB -> 95.3 MB
(+17.9 MB: the 137,415-app map with its two indexes is most of it). Query times on that copy: facets() 119 ms,
search_games 2 ms (recent) to 66 ms (rating sort), all in workers.

Genre counts that chose the menu (matched games): Aventura 10,404, Acción 9,848, Casuales 7,437, Simulación 6,558,
Exploración 5,647, Rol 5,606, Estrategia 5,214, Fantasía 4,210, Puzles 3,965, Terror 3,606, Anime 3,298, Ciencia
ficción 3,000, Mundo abierto 2,809, Arcade 2,758, Disparos 2,676, Gestión 2,533, Sandbox 2,520, Deportes 893,
Carreras 765, Multijugador masivo 140; Sin clasificar 5,643. Decades: 2020s 17,909, 2010s 3,640, 2000s 308,
1990s 61, 1980s 2; no year 5,748.

Side measurement for #15 (`artspeed-probe.py` copied to the scratch dir, source site refused in-process): the
first visit of the "Más recientes" first screen and the next one on a fresh copy (before) and on a copy holding the
classification's matches (after): store searches 25 -> 4, requests 125 -> 82, first-screen covers first at 1.62 s
-> 0.84 s and last at 4.49 s -> 2.48 s (15 of 18 both times; the other 3 have no Steam match). Caveat: in the
before run the catalog's automatic classification started (the probe leaves the refresh setting on) and paged 17
store pages beside the card art, so part of the before time is that contention; the search count is the clean
number (`facets-side-artspeed.json`). `artwork.py` was not changed.

## What changed (commits)

- `steam_store.py`: `match` and the new `match_local` share their tests (`_match_tests`); `match_local` decides two
  apps of one name by a release after the game's first catalog page, then `REVIEW_LEAD` (5) times the reviews,
  else None. `first_release(release)`. `SteamStore.store_page(start)` (Query, `PASS_SORT` 2, `PASS_COUNT` 1,000,
  release and reviews), `facets(appids)` (GetItems, `FACET_COUNT` 200: 20 tags, developers, release, reviews),
  `tag_names(language)` (store `tagdata/populartags`), `_json(..., limit)` (`MAX_PAGE_BYTES` 4 MiB).
- `catalog_store.py`: tables `steam_apps` (the map: appid, name, key, pkey, released, reviews, seen; indexes on key
  and pkey) and `steam_facets` (tags as ",id,...,", developer, developers, released, score, percent, reviews).
  Created if missing; nothing is migrated.
- `catalog.py`: `classify(progress, cancel)` (the job: pass when no complete pass is younger than a week or one was
  cut, resumable at its next page; local matching; facets of matched apps not described since the last pass; tag
  names weekly; one run per database through a process-wide lock; background store pace); `sync_index` runs it once
  the catalog was classified (key `"facets"`; its errors never fail the sync). `search_games(..., genre, decade,
  tags)` with sorts `newest`, `oldest`, `rating`, `developer` (cards of these carry `year`, `rating`,
  `developer`); `facets(...)` counts; `get_game` adds `genre_tags`, `year`, `rating`, `developer(s)`. `GENRES` /
  `GENRE_NAMES` (20 entries).
- `ui/catalog_games.py`: `SortCombo` (as wide as its current entry), the Género and Año chips with QMenus (counts
  after a tab), `TagPicker` (popup: find field, checkable list with counts, «Quitar etiquetas»), captions by sort,
  the choices on a second toolbar row when they do not fit beside the search, "Para ti" disabling the choices, the
  classification (first catalog open of a session when `auto_refresh_catalog` is on, `CLASSIFY_DELAY_MS` after the
  first results; a manual refresh starts it when it never ran) with its progress in `catalogSyncNote` under the
  sync bar, the game page's facts.
- `ui/catalog_strings.py`: keys appended in both languages.
- `docs/redesign-contract.md`: section "Genre, year, tags, rating and developer (#19, facets child)".
- Tests: `tests/test_catalog_facets.py` (18, local Steam stand-in), `tests/test_catalog_facets_ui.py` (18, fakes
  extended in the file). Existing test support changed: `tests/fakes_redesign.py`, `FakeCatalog.search_games` takes
  `genre`, `decade`, `tags` (ignored), because `test_redesign_contract.py` pins the fake's signature to the real
  one. No existing test was edited: `test_catalog_games.py` pins the default card's keys, so cards carry the facet
  values only under the facet sorts.

## Verification

- RED commit `a802159`: 4 failed, 14 errors (no implementation). GREEN `d51d6fb`: 18 passed.
- Scoped: `tests/test_catalog_facets.py tests/test_catalog_facets_ui.py`: 36 passed (18 + 18).
- Neighbours run after the change: test_catalog_games, test_likes, test_likes_enrich, test_art_speed, test_artwork,
  test_redesign_contract, test_catalog, test_catalog_recommend, test_catalog_review_regressions, test_likes_ui,
  test_redesign_ui, test_recommend_ui, test_ui, test_visual_ui: all passed.
- Full suite: `bash docs/evidence/2026-11-10-redesign/run-gate.sh facets "$PWD"` on `aa325a2` (plus this handoff's
  draft): 1183 passed, 0 failed in 437 s (gate `gdgate-facets-233555`; base 1147 + 36 new). Its network-blocked list
  has the six entries of the existing offline-guard and catalog tests; none from this branch's code.
- `ruff check src scripts tests` (and the evidence scripts): clean.
- Captures (offscreen, real window and services over copies of his data, Steam art at the app's pace, the source
  site refused in-process; `facets-capture.py`), each looked at, in
  `/home/lino/AI/personal/games/.tmp/gamedock-facets/cap/` (pictures are not committed):
  - `genre-decade-1440x900-es.png`: one toolbar row, «Simulación» and «2010-2019» on their checked chips, «962
    juegos», real covers. 8/10.
  - `menu-genre-1440x900-es.png`: «Todos 27.668» first, 20 genres by count, «Sin clasificar 5.643» after a
    separator. Counts sit in Qt's shortcut column (aligned left, not right). 8/10.
  - `menu-decade-1440x900-es.png` and the English menus: decades newest first with counts.
  - `menu-tags-1440x900-es.png`: «Construcción de bases» and «Gestión de recursos» checked at the top, counts at
    the right, «Quitar etiquetas». The unchecked boxes are hard to see (no indicator style for tree views). 7/10.
  - `sort-newest`, `sort-rating`, `sort-developer` (1440 es, 1100 en): years, «96 % · 1.100.942 reseñas»,
    developers (".GRAVITY", "02 studios", "10ft Games"... ASCII order puts digits and dots first). With the long
    sort label the choices take the second row at 1440 in Spanish. 8/10.
  - `unclassified-1440x900-es.png`: «Sin clasificar», 5.643 games, typographic covers. 8/10.
  - `game-page-1440x900-es.png` (Factorio): «Sandbox, Estrategia, Gestión · 2016 · Wube Software LTD. · 63
    versiones». The red line under the actions is the capture's own refusal of the source site. 8/10.
  - `pass-running-1100x740-es.png` (fresh copy): two toolbar rows, the bar, «Clasificando con Steam: 5.000 de
    137.418», grid usable. The line was pressed against the grid: fixed (10 px below), not re-captured. 7/10.
  - `tags-grid-1100x740-en.png`, `sort-rating-1100x740-en.png`: «Simulation», «2010-2019», «Tags (2)», «66
    games», «96% · 1,100,942 reviews»; no Spanish left. 8/10.

## Not verified

- The installed app (never run); the automatic refresh through `updates.check_all` on real data (covered by the
  `sync_index` hook test; that run uses its own CatalogService, so the catalog UI shows no progress line for it).
- The weekly re-pass in real time and the removal of apps the store dropped (unit tests set the stamp back).
- "Para ti" after classification: `enrich_recommendations` describes up to 200 matched apps per run, so with
  22,000 matches its pool will grow run by run; not measured.
- Satisfactory reads 2024: Steam gives only its 1.0 date (no original or early-access date) for it.
- The third pass is only fragments: 5 pages in the capture of the running pass and 17 in the side measurement's
  before run (the automatic start), 22 of 138.

## Decisions (parent's readings applied, his to change)

- Genre menu: 9 Steam genres (Indie, Early Access, Free to Play left out) and the 11 most frequent sub-genres and
  themes, leaving out tags inside a kept one (Psychological Horror, Roguelite, Action-Adventure) and descriptors
  (Singleplayer, 2D, Atmospheric...). «Sin clasificar» = no menu genre (unmatched games included).
- Year = earliest of original, original Steam and Steam release; unknown after an early-access exit without an
  original date. Rating = review score, then review count. Developer = the first Steam developer.
- "Para ti": the choices are disabled while it is on (it ranks at most 60 games by likeness; a filter would hide
  what it recommends); the sort already was.
- No negative rows from local matching (a title the map lacks still gets its store search for art).
- The toolbar wraps the choices to a second row when they do not fit beside a 240 px search.

## Requests for the parent

1. `ui/styles.py` (not mine): a `QTreeWidget::indicator` rule like `QCheckBox::indicator` would make the tag
   picker's unchecked boxes visible; optionally right-aligned counts in menus.
2. `tests/fakes_redesign.py`: I extended `FakeCatalog.search_games`' signature (additive, ignored); keep or redo.
3. Decide whether #14's `steam_items` should be fed from `steam_facets` (tags without weights) so "Para ti" can
   compare the whole matched catalog, or stay as it is.
4. Post the captures listed above on issue #19.
