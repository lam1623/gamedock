# Redesign handoff: likes child (#14, Me gusta / Me encanta and "Para ti")

Branch `feat/14-likes`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-14-likes`, base main
`a9e29dc` plus the brief commit `5b40a20`. Lino, 2026-11-10: «y marcar me encata me gusta y que te recomiende en
base a eso».

## M1 Marks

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
- Caption fit (found in the real captures): at 1440x900 a card is 170 px and «Porque te encanta Satisfactory» needs
  176 px, so the grid cut the name («Satisfact...»). The caption is the whole reason when it fits the card (1100x740:
  it does), else «Como Satisfactory» / «Similar to Satisfactory»; tooltip and accessible text always carry the
  whole reason; the fit is recomputed when the cards resize. Test: `test_a_reason_that_fits_the_card_is_shown_whole`
  and the reason checks of the Para ti tests.

## M4 Real-data captures (copies of his data, real services, real Steam)

Script: `docs/evidence/2026-11-10-wave2/likes-realpreview.py` (a copy of the redesign's `realpreview.py` extended;
also in `/home/lino/AI/personal/games/.tmp/gamedock-wave2/likes/`). It copies `gamedock.db` and `catalog.sqlite3`
with the sqlite backup API, writes a `settings.json` in the COPY that turns off the update checks, clicks «Me
encanta» on Satisfactory's catalog page (stored in the copy), opens «Para ti», then Satisfactory's library page.
Report of the four runs: `docs/evidence/2026-11-10-wave2/likes-captures.json`. Module printed = this worktree.

Captures (not committed; pictures go on the issue), each looked at:
- `/home/lino/AI/personal/games/.tmp/gamedock-wave2/likes/real/out/catalog-game-marked-1440x900-es.png`: the logo
  hero, Instalar, Solo descargar, then thumbs-up (outline, muted) and heart (solid white on the selected fill); no
  overlap, no sideways scroll. 8/10.
- `.../real/out/foryou-1440x900-es.png`: «Para ti» chip on, «60 para ti», sorting greyed; Chocolate Factory, Eden
  Crafters, Terrafactor, Factorio, The Planet Crafter, Nova Lands, Sandustry, Star Crafter, Foundry, Prospector,
  Skyformer, Hydroneer with real Steam covers, each «Como Satisfactory». 8/10: the list is right for a factory
  game, but one mark makes every caption the same, and the most similar game by tags (Chocolate Factory) is less
  known than Factorio.
- `.../real1100/out/foryou-1100x740-es.png` (fresh copy, the whole flow: click, enrichment 10.1 s including the
  covers of the first screen): the toolbar fits (search 246 px), whole reasons «Porque te encanta Satisfactory»;
  the second row still showed typographic covers when captured (art arriving, #15's area). 7/10.
- `.../real/out/foryou-1920x1080-es.png`: nine columns, every cover real, «Como Satisfactory». 8/10.
- `.../real/out/foryou-1440x900-en.png`: «For you», «60 for you», «Similar to Satisfactory», no Spanish left. 8/10.
- `.../real/out/library-game-1440x900-es.png` and `.../real1100/out/library-game-1100x740-es.png`: «Satisfactory
  (local)», matched to catalog key `satisfactory`, heart set (the mark made on the catalog page), after Jugar,
  Preparar and the menu; no sideways scroll. 8/10.
- Marks across processes: the 1920 and English runs were new processes on the same copy and opened with the mark
  already «love» (`mark_before` in the report).
- Coverage grows as the app is used: each run's card art matches more games to Steam and the next enrichment
  describes them (scored 146, 149, 153, 157, 163 over the five runs on one copy).

## Totals

- Scoped: `tests/test_likes.py tests/test_likes_enrich.py tests/test_likes_ui.py tests/test_redesign_contract.py`:
  63 passed.
- Full suite through the gate (`gdgate-likes-002630`, tree `d3f9de3`; the commit after it adds only this handoff
  and the result file): 1052 passed in 303.8 s (base 1007 + 45 new).
  Its "network blocked" list is identical to the base gate's (`gdgate-parent-wave2e-230358`): the same six entries.
- `ruff check src scripts tests`: clean (the evidence scripts too).

## Not verified

- A restart of the installed app (never run): marks were checked across `CatalogService` instances on one
  database and across separate capture processes on one copy.
- «Me gusta» on real data (only «Me encanta» was captured); several marks at once on real Steam (one measured).
- Sort 12 of `IStoreQueryService/Query` is undocumented; it was measured (best sellers first) and may change.
- The weekly refresh of look-alikes in real time (covered by the unit tests' cache checks).
- Exclusion of installed games on real data: his only library game (Satisfactory) is marked anyway, so the
  installed rule ran on fixtures only.

## Decisions

- Marks live in the catalog database keyed by catalog game key (a library game marks its matched key), so both
  pages and «Para ti» read one store.
- Data: Steam store tags (measured above), not genres alone; candidates are the store's own look-alikes of each
  marked game, never the whole catalog matched title by title (7.7 h at Steam's pace).
- Look-alikes found by exact title key are written to `steam_matches` (a free Steam match for their card art);
  only exact keys, never the edition-stripped fallback, so a wrong match cannot enter.
- «Para ti» shows at most 60 games (one grid page) and never searches; typing leaves it.
- Short caption form when the whole reason does not fit the card (above).

## Requests for the parent

1. `ui/window.py` `_build_game_page`: set `page.catalog_provider = self.catalog_service`; today `GameView` finds
   the catalog through `self.window().catalog_service`, which works but is implicit.
2. `src/gamedock/assets/icons/PROVENANCE.txt` names the tarball generically; `thumbs-up.svg` and `heart.svg` come
   from the same `lucide-static-1.71.0.tgz` (sha256 checked). Add their names if you want an explicit list.
3. `ui/covers.py` (not mine): a two-line caption, or a small glyph in the caption, would let «Porque te encanta X»
   show whole on 170 px cards instead of the «Como X» fallback.
4. Optional ranking change for you or the owner: use the store's best-seller order as a tie-breaker so Factorio
   ranks above Chocolate Factory at nearly equal similarity.
5. Post the captures listed in M4 on issue #14 (pictures go on the issue, not in commits).
