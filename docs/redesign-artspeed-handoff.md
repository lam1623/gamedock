# Handoff: #15 covers and screenshots appear fast (child: artspeed)

Branch `fix/15-slow-art`, worktree `apps/worktrees/gamedock/fix-15-slow-art`, base `f5b35f0`. Lino: «ademas se demora
en mostrar las captunas y las caratulas».

## Result in one paragraph

On a second visit the catalog's first screen (1440x900) now shows 16 of its 18 covers 0.25 s after opening (before:
3 of 18, and never more), the next screen 12 of 12 at once (before: 0), and a game page its screenshots in about
0.1 s. On a first visit a never-opened page shows its screenshots in 1.6 to 2.5 s (before: nothing in 15 s; the
art came 30 s and more later), and the full-size screenshot replaces the thumbnail in the larger view 0.5 s after
opening it. The first visit of the grid itself is bounded by Steam's store pace, kept at 1 request per second: one
title search per never-seen game, so about 1 to 1.5 s per new card (16 of 18 first-screen covers after about 25 s).
The two cards that stay title-only are DLC items (Euro Truck Simulator 2 Iceland, Project Motor Racing World
Endurance Pack) that have no 2:3 cover on Steam; the card shows its typographic cover there by design.

## How it was measured

`docs/evidence/2026-11-10-wave2/artspeed-probe.py` (committed first, before any code change): the real
`MainWindow` and services, offscreen, over a sqlite-backup copy of his `gamedock.db` and `catalog.sqlite3` in
`/home/lino/AI/personal/games/.tmp/gamedock-wave2/artspeed/<run>/state` (no art cache copied, so the first run is a
first visit; the second run on the same state is the second visit). It waits 3 s on the library, opens the catalog
and watches the first screen 30 s (captures at 5 s and 15 s), scrolls one screen and watches 20 s, then opens
Satisfactory's page and Project Zomboid's (never opened) for 15 s each, and opens the first screenshot of each.
Every request through `catalog_http.fetch_bytes` is logged with host, kind, the wait in Steam's token bucket, the
transfer time, bytes and status; at most 150 requests per run (30 of them kept for the pages), the rest refused.
Self-update is disabled in the probe; nothing installs, launches or writes his data.
Runs: `bash .tmp/gamedock-wave2/artspeed/run-probe.sh <name> [--art-running N --art-queue N]` (first + second visit).
All summaries: `docs/evidence/2026-11-10-wave2/artspeed-measurements.json` (per run: requests by kind with mean
limiter wait and transfer, per-card times, page times).

## Numbers

Before (base `f5b35f0`), first visit, 89 requests:

| kind | count | mean wait in Steam's bucket | mean transfer | statuses |
|---|---|---|---|---|
| store search | 16 | 1.75 s | 0.52 s | 200 x16 |
| CDN image | 60 | 1.67 s | 0.60 s | 404 x36, 200 x23 |
| appdetails | 9 | 0.99 s | 0.66 s | 200 x9 |
| source page / robots | 4 | 0 | 1.7 s | 200 |

What the numbers named, in order of weight:

1. A new app (most of the "Más recientes" first screen) spent 4 CDN requests that 404 (`library_600x900.jpg` and
   `header.jpg`, each on both mirrors), then appdetails, then its hashed `header.jpg`: 7 requests at 1 per second,
   and the result was a landscape header that the card refuses (`is_landscape`), so 0 of 18 covers ever appeared;
   on the second visit only the 3 older apps with a plain `library_600x900.jpg` showed one.
2. CDN images waited in the store's 1/s bucket (mean 1.67 s each) behind searches.
3. The game page's `game_art` returned only when everything (search, cover, hero, logo, appdetails, six
   screenshots one after another) was done, and queued behind card art: Satisfactory's hero after 12 s, its
   screenshots after about 30 s.
4. On a second visit the next screen stayed title-only: covers decoded while off-screen were never attached when
   scrolled into view (`_on_image` only updated visible rows).

After each fix (first visit / second visit; S1 = first screen of 18 cards, S2 = next screen of 12):

| run | change | S1 at 5 s / 15 s / end, first visit | S1 second visit | S2 second visit | Satisfactory shots, first visit | Zomboid shots, first visit |
|---|---|---|---|---|---|---|
| before | | 0 / 0 / 0 | 3 at 0.43 s, then never | 0 | none in 15 s | none in 15 s |
| fixA | Steam fixes only, old grid (2 at once, queue 8) | 3 / 5 / 16 (29.8 s) | 16 at 0.25 s | 0 | 2.57 s | 1.81 s |
| fixB | + grid 4 at once, next screen prefetched | 1 / 7 / 16 (27.9 s) | 16 at 0.23 s | 0 | 7.53 s | 2.31 s |
| fixC | + card art on its own threads, cancelled for a page; cached covers on scroll | 0 / 8 / 16 (24.6 s) | 16 at 0.25 s | 12 at 0.07 s | none in 15 s (one 16 s CDN answer) | 0.95 s |
| fixD | + page art shown as it arrives | 3 / 8 / 16 (24.0 s) | 16 at 0.25 s | 12 at 0.07 s | 3.64 s | 1.19 s |
| fixE | + two store tokens kept for the page | 1 / 5 / 16 (27.9 s) | 16 at 0.25 s | 12 at 0.08 s | 2.46 s | 2.00 s |
| fixF | + full-size screenshot on open (final head) | 1 / 4 / 16 (25.4 s) | 16 at 0.55 s* | 12 at 0.07 s | 2.08 s (full view 0.60 s) | 1.63 s (full view 0.45 s) |

\* fixF's second visit ran while the full suite ran on the same machine; fixA to fixE measured 0.23 to 0.25 s.

After (fixF, first visit, 147 requests): store search 43, GetItems batches in between, appdetails 2-3, CDN images
84 with 0 s wait in any bucket (their own 8/s pace never filled), 26-28 CDN 404s (one per new app, one mirror).
The page's search and appdetails waited 0 s in the bucket (fixE on); what remains on a page is CDN transfer time,
which varied from 0.2 s to 4.6 s per image on his line during the runs.

Targets:

- Matched covers of the first screen within 5 s after a first visit: met, 16/16 matched at 0.25 s (0.55 s under load),
  no request needed.
- A game page's screenshots within 3 s: met, 1.6 to 2.5 s on a never-opened page (two store requests and the CDN),
  about 0.1 s on a page opened before.
- What a first visit costs and why: one Steam store search per never-seen title (Steam's store pace, kept at 1/s,
  burst 4), plus one GetItems request per batch of new apps that need their hashed cover; images themselves cost
  nothing in that pace. So about 1 to 1.5 s per new card: the first screen fills in about 25 s, the next one,
  prefetched while the reader looks at the first, is complete within 15 s of scrolling. Every answer is kept
  (matches forever, "no match" a week, the item API's answer a week), so it is paid once per game.

Captures (1440x900, reviewed): `.tmp/gamedock-wave2/artspeed/before/before-{first,second}-catalog-{5s,15s}-1440x900.png`
and `.tmp/gamedock-wave2/artspeed/fixF/fixF-{first,second}-catalog-{5s,15s}-1440x900.png`, plus `-catalog-scrolled`,
`-game-satisfactory` and `-game-projectzomboid` for each run. Before, second visit at 5 s: twelve title-only
cards. After, second visit at 5 s: ten real portrait covers and the two DLC cards title-only; first visit at 15 s:
Shrek 2, Takeover 2, Wilderdark, Ashes of the Singularity II and War Room Football with covers, the rest still
title-only. Project Zomboid's never-opened page after 15 s: hero, logo, genres, description and six screenshots.

## What changed (commits)

- `steam_store.py`: CDN images on their own bucket (`CDN_RATE` 8/s, burst 8, own 2-minute cooldown); the store and
  the new item API keep 1/s, burst 4 (`RATE`, `BURST` unchanged). A 403/404 on the first CDN mirror is final for that
  file; only a transport failure asks the next mirror. `items(appids)`: `IStoreBrowseService/GetItems` (keyless,
  up to 50 apps per request) returns the hashed `library_capsule(_2x)`, `library_hero` and `header` URLs, refused
  unless they stay on Steam. `background()` context: store requests inside it only take a token while two more
  stay (`BACKGROUND_RESERVE`), same sustained rate. `full_screenshot_url()`: the 1920x1080 file of a thumbnail
  (appdetails' `path_full` shape). `ALLOWED_HOSTS` = `catalog_http.STEAM_HOSTS` + `api.steampowered.com`.
- `catalog.py`: cover chain `library_600x900.jpg` (one CDN request) -> the item API's portrait (stem `portrait`) ->
  the header (stem `header`, landscape, never stored as the cover any more; an older build's landscape `cover.jpg`
  is treated as a header and gives way to a portrait). The item API is asked once for the app and every other app
  whose plain cover is known missing (`steam_assets`, a week; a refused request a week; a transient failure 5 min).
  Hero falls back to the hashed one. A page's cover, hero + logo and appdetails + screenshots run at once (4 threads
  per call), screenshots download in parallel, and each piece is stored as soon as it is cached. Card art
  (`game_art` without hero/screenshots) runs as background store work. New `game_screenshot(key, index, *,
  cancel=None) -> str`. `steam_matches` is unchanged: every title-to-appid answer is still kept per game key (#14).
- `catalog_store.py`: table `steam_assets (appid, cover, hero, header, tried)` (created if missing; nothing migrated).
- `catalog_media.py`: `aspect(path)` and `LANDSCAPE`.
- `ui/catalog_games.py`: `ART_RUNNING` 4 (was 2), `ART_QUEUE` 48 (was 8): the visible cards first, then the next
  screen; a card whose cached cover is landscape is asked once per session for a portrait. Card art has its own
  threads (`_art_runner`); opening a game page cancels the running card art (re-asked on browse) and starts none
  while the page is open. A scroll attaches cached cover pixmaps to the newly visible cards. While a page's Steam art
  runs, the page re-reads `get_game` every 400 ms and shows what is cached. The larger screenshot view shows the
  thumbnail, then the full-size file via `game_screenshot`.
- Tests: new `tests/test_art_speed.py` (19 tests, local servers on 127.0.0.1 and the fakes); `tests/test_artwork.py`
  fixtures moved to the one-mirror rule (cover/header on the first CDN, header stored as `header.jpg`, two plain CDN
  hits instead of four); `tests/test_redesign_ui.py` art-queue bounds now read the module constants and allow the
  next screen; `tests/fakes_redesign.py` gains `game_screenshot` (additive, real signature).

## Verification

- Scoped: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m pytest tests/test_art_speed.py tests/test_artwork.py
  tests/test_redesign_ui.py tests/test_workspace_parity.py tests/test_catalog_games.py
  tests/test_catalog_review_regressions.py tests/test_redesign_contract.py -q -p no:cacheprovider`: 197 passed,
  0 failed (on `62929ab`).
- RED before GREEN: the RED commit `f9d4195` failed all 10 of its tests; each later test was run against the
  previous head's implementation files (copied aside, `git show HEAD:<file>`, restored and checked with
  `sha256sum -c`) and failed there.
- Full suite: `bash docs/evidence/2026-11-10-redesign/run-gate.sh artspeed "$PWD"` on `62929ab`: 885 passed,
  0 failed in 257 s (gate `gdgate-artspeed-221220`; base 866 + 19 new).
- `ruff check src scripts tests`: clean.
- Real-data probe runs before and after every fix (table above), and the captures reviewed.

## Not verified

- The real app as he opens it (the probe builds the same window and services offscreen over copies; it never ran
  the installed app).
- Long-term behaviour of Steam's CDN at 8 requests per second sustained: the runs peaked at a few per second and
  got no 429/5xx; a 429/5xx would stop CDN requests for 2 minutes.
- `IStoreBrowseService/GetItems` is an undocumented public endpoint (keyless, measured 2026-11-10); if Steam
  removes it the code falls back to the plain header and appdetails (the old path), tested with a 404.
- The old batch title list (`ISteamApps/GetAppList/v2`) is gone (404, measured): there is no public way to match
  many titles in one request, so the per-title store search stays the only matcher.

## Decisions

- The store's politeness is unchanged (1/s, burst 4, 15-minute cooldown); only CDN images left that bucket.
- The landscape header stays a fallback for apps without a 2:3 cover; the card keeps refusing it (typographic cover).
- No background matching before the reader opens the catalog (it would add network work at startup).
- Partial screenshot lists are shown in Steam's order as they arrive, so a late one can shift the ones after it.

## Requests for the parent

1. Contract (`docs/redesign-contract.md`, "Artwork"): add `IStoreBrowseService/GetItems` on `api.steampowered.com`
   (allowed by `steam_store.ALLOWED_HOSTS`, not by `catalog_http.STEAM_HOSTS`), the cover chain
   `library_600x900.jpg` -> GetItems `library_capsule` -> header (`header.jpg`), the CDN's own pace, and
   `CatalogService.game_screenshot(key, index, *, cancel=None) -> str`.
2. `tests/test_redesign_contract.py`: add `game_screenshot` to `CONTRACT_CATALOG` (my test
   `test_the_fake_keeps_the_real_game_screenshot_signature` pins it meanwhile).
3. For #14: the title-to-appid answers stay in `steam_matches` (key -> appid, found forever, none for a week);
   `steam_assets` holds the item API's image URLs per appid.
4. Seen, not mine (game page): on Project Zomboid's page the selected version "v42.22.2 · 10 nov" is listed after
   five "Build ... · 25 abr" rows (`.tmp/gamedock-wave2/artspeed/fixF/fixF-first-game-projectzomboid-1440x900.png`);
   it may be the intended rank order, worth a look by the #11/#12 child.
