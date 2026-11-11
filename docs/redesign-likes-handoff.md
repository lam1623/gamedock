# Redesign handoff: likes child (#14, Me gusta / Me encanta and "Para ti")

Branch `feat/14-likes`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-14-likes`, base main
`a9e29dc` plus the brief commit `5b40a20`. Lino, 2026-11-10: «y marcar me encata me gusta y que te recomiende en
base a eso».

## M1 Marks (in progress record, updated per milestone)

- `CatalogService.set_mark(key, mark) -> {"key", "mark"}` (`"like"`, `"love"` or `""` to clear; one mark per game),
  `marks() -> {key: mark}`, and `get_game(key)["mark"]`. Stored in the catalog database (`marks` table), so they
  survive restarts. Unknown games, bad keys and other marks raise `GameDockError`.
- `ui/catalog_games.MarkButtons`: thumbs-up and heart (Lucide 1.71.0, `assets/icons/thumbs-up.svg` and `heart.svg`,
  copied unmodified from the same tarball `PROVENANCE.txt` names, sha256 checked) in muted ink (`TEXT_2`); the set
  mark takes the selected style (white 8 % fill, `TEXT_3` hairline) and a solid white glyph. No accent colour.
- Catalog game page: the two buttons after the actions (`catalogLikeButton`, `catalogLoveButton`); writes run in a
  one-thread runner (click order kept); a refused write reverts the buttons and says so in the status line.
- Library game page (`GameView`): the same pair (`libraryLikeButton`, `libraryLoveButton`) for the matched catalog
  key (`info["key"]` of `artwork.library_details`), hidden without a match. The page reaches the catalog through
  `GameView.catalog_provider`, or the window's `catalog_service` when it is unset (request 1 below).

## M2 Measurement, decision, recommender and enrichment

Probe: `docs/evidence/2026-11-10-wave2/likes-probe.py` over a sqlite-backup copy of his catalog, 24 real requests
at 1 per second (cap 100), output `likes-measurements.json`:

- His catalog: 27,618 games; 39 with a Steam app id (`art_appid`, all also in `steam_matches`); 21 with genres.
  Recommender coverage today: 21 games (genres only), 0 with store tags.
- `IStoreBrowseService/GetItems` (keyless) with `include_tag_count: 20` and `include_basic_info: true`: one request
  answered all 39 known apps (72 KB) with up to 20 store tags and vote weights, developers and publishers.
- `IStoreService/GetTagList` gives the tag names (446): used to pick the generic tags left out of comparisons
  (Indie, Early Access, Singleplayer, Multiplayer, Free to Play, Co-op, Online Co-Op, Great Soundtrack; Co-op is
  in Satisfactory's top five, Great Soundtrack in Hollow Knight's).
- `IStoreQueryService/Query` (keyless) returns released games carrying given tags, with the same tags, developers
  and publishers in the answer (so look-alikes need no further request). Sort 12 lists best sellers first; of the
  first 100 games with Satisfactory's two strongest defining tags, 92 are in the catalog by exact title key (sort
  0: 53, mostly obscure). Hollow Knight: 92 of 100; Stardew Valley: 78 of 100.
- No batch title matcher exists (the parent's note: `GetAppList` is 404), and one store search per title at 1 per
  second would take 7.7 hours for the whole catalog.

Decision: compare Steam store tags (cosine of the vote weights, generic tags removed), genres when a side has no
tags, plus a small bonus for a shared developer (0.15) or publisher (0.05). Candidates come from the store's own
look-alikes of each marked game, matched to the catalog by exact title key: two Query requests per marked app and
week (its two and three strongest defining tags), plus GetItems for the marked apps and every catalog game already
matched to Steam (50 per request, at most 4 per run). Me encanta weighs 2, Me gusta 1; a marked game contributes
only from similarity 0.25. A look-alike found this way is also recorded in `steam_matches`, which gives the card
art a free match. Everything runs in `enrich_recommendations` (worker, store pace with the background reserve,
cached a week, Steam failures reported, cancellable); `recommend_games` is local and takes 12 ms on his catalog.

Coverage after (`likes-coverage.py` on another copy, Satisfactory "Me encanta" in the COPY, real Steam,
`likes-coverage.json`): one enrichment made 4 requests in 3.9 s (GetItems for the 40 known apps, two queries; the
store search was not needed, the app was matched already), described 40 apps and found 107 catalog look-alikes:
the recommender scores 146 catalog games (21 before). First recommendations: Chocolate Factory, Eden Crafters,
Terrafactor, Factorio, The Planet Crafter, Nova Lands, Sandustry, Star Crafter, Foundry, Prospector, Skyformer,
Hydroneer, Terratech Worlds, Astro Colony, Shapez, each «Porque te encanta Satisfactory».

Tests: `tests/test_likes.py` (marks, recommender on fixture data, fakes' signatures) and
`tests/test_likes_enrich.py` (8 tests against a local Steam stand-in: requests, defining tags, sort, weekly cache,
store search for an unmatched mark, batches of 50, a 429 keeping what was stored, cancellation, the shared pace).
The enrichment tests were written with the code, not before it (the measurement decided the API).

## M3 "Para ti" in the catalog

- Toolbar chip «Para ti» / «For you» (`catalogForYouButton`, heart in muted ink, the chip's selected style when on)
  after the sort menu. On: the grid shows `recommend_games(limit=60)`, each card captioned with its reason
  («Porque te encanta Satisfactory», «Porque te gusta X»; «Because you love X» / «Because you like X»), the count
  reads «N para ti», sorting is disabled. Typing a search or clicking the chip again returns to every game.
- Empty states, one line each: nothing marked «Marca juegos con Me gusta o Me encanta para ver aquí otros
  parecidos»; marks but nothing yet while Steam answers «Buscando juegos parecidos a los que marcaste»; after it
  «Aún no hay juegos parecidos en el catálogo».
- Opening «Para ti» after a mark changed runs `enrich_recommendations` once in a worker (its own cancel event,
  set by `cancel_all`), then reloads the list; the reload does not ask Steam again. A mark set on a game page
  refreshes the list on Volver. Steam failures show «No se pudo consultar Steam: ...» in the message line.
- Tests: `tests/test_likes_ui.py` (16 offscreen tests on the fakes): one-click set/replace/clear on both pages,
  stored mark shown on open, glyph names, library page without a match, Para ti reasons, empty state, installed
  and marked games left out, English, the searching and none lines, refresh after a page mark, cancel on close,
  and toolbar plus marks inside the window without overlap at 1100x740, 1440x900 and 1920x1080.
