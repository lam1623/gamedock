# Redesign handoff: meta child (catalog games, artwork, incremental index, update detection)

Branch `feat/4-catalog-games`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-catalog-games`.
Measurements use a read-only sqlite backup of the owner's catalog
(`/home/lino/AI/personal/games/.tmp/gamedock-redesign/meta/snapshot.sqlite3`, taken with the backup API from
`file:...catalog.sqlite3?mode=ro`; the original was never opened for writing).

## M1 Title parsing (`src/gamedock/catalog_titles.py`, `tests/test_catalog_titles.py`)

What works:
- `parse_title(raw, *, from_slug=False) -> {game, key, version, edition, group, build}`; `from_slug` only changes the
  display casing of Roman numerals (the key never depends on it).
- `parse_entry(title, url, verified)`: the real heading when `title_verified`, else the words of the URL slug
  (`slug_text`), which keeps the versions the site puts after `free-download` (`-v1-1-0`) and drops its dedupe suffixes
  (`-2`, `-vi512`, trailing `-v`, `-all-dlc`). 95,762 of 95,780 pages are slug-only, so this matters more than the
  heading path.
- Site noise removed: "Free Download" (and the `Downlaod` typo), "Free Online Steam Games for PC", "PC game via
  Direct Download Links ...", "Torrent", parenthesised versions/notes ("(v1.2.3.1hf + Co-op)", "(v1.50.4 & ALL DLC)").
- Versions: `v1.3.2`, slug `V1 3 2` (both give `1.3.2`), date versions, hotfix suffixes (`1.0.8.hf1`), hashes;
  builds `Build 23531465`; groups (TENOKE, P2P, GOG, RUNE, Repack, HYPERVISOR-P2P, 0xdeadcode, I_KnoW, ...) split even
  when glued (`027-TENOKE`, `HYPERVISOR-Repack`); "Early Access", "MULTi10", "Hotfix 4", "Full Unlocked" dropped.
- Editions leave the key and are kept in `edition`: any trailing `<Word> Edition` (Deluxe, GOTY, Galaxy, ...),
  "Game Of The Year Edition", "Directors Cut", "Final Cut", "Complete/Ultimate/Supporter Bundle",
  "Complete Collection", bare trailing Deluxe/Complete/Enhanced/Ultimate/Uncensored/Unrated.
- Key = casefolded alphanumerics of the game title with `&` read as `and` (so `Command & Conquer` and the slug
  `command-and-conquer` agree) and `™®©` removed before NFKC.
- `version_sort` (zero-padded sortable text; builds after versions) and `label_of` (`v1.3.2`, `Build N`, plus edition).
- `PARSER_VERSION` (now 2, see Steer 1): bump it to re-parse stored pages lazily.

Verification:
- `tests/test_catalog_titles.py`: 156 real snapshot pages (all 18 verified headings plus 6 random pages from each of
  23 forms: build, dotted and date versions, every frequent group, early access, editions, cuts/bundles, `-viN`,
  `-N`, post-download versions, trailing `-v`, percent-encoded unicode, hotfix, MULTi, Roman numerals,
  soundtrack/DLC/demo, slugs without `download`, leading numbers), every row read by hand; plus targeted tests.
  `165 passed`.
- Whole snapshot (`measure_titles.py` in the scratch dir): **95,780 pages -> 27,278 keys** in 1.9 s of parsing.
  Group sizes: 15,739 singletons, 4,414 pairs, largest 305 (Elin, one page per Steam build).
- The 30 largest groups (Elin 305, Hex Of Steel 204, Tunguska The Visitation 155, Caves Of Qud 146, No Mans Sky 137,
  Going Medieval 134, Icarus 119, Farm Together 2 118, Cyber Knights Flashpoint 117, Nevergrind Online 113, ...) each
  hold one game only: every page of a group shows the same display title, and the editions merged into them are
  real editions of that game (Icarus Complete Edition, Stellaris Galaxy Edition, Northgard Definitive Edition,
  Tunguska Final Cut). 30 random groups (seed 20261110) also read as one game each.
- Over-merging check: no key swallowed a "Soundtrack", "Modeler", "Demo", sequel "II", "Remastered", "Remake", "VR"
  or "HD" product; those stay distinct keys (`hollowknight` vs `hollowknightsilksong` vs `hollowknightii`...).
- Under-merging check (pairs of keys where one is the other plus a suffix): before the fixes the noise suffixes were
  `unrated` 43, `voices38` 23, `complete`/`completebundle` 38, `proper` 10, `fullunlocked` 4, `freedownlaod` 4,
  `alldlc`; all are now handled. The remaining suffixes are real title words (`2` 398, `3` 83, `ii` 63,
  `remastered` 34, `vr` 30, `campaign`, `season2`, `ryujinxemulator`).

Not handled (decisions):
- Scene group names that are also English words at the end of a slug title are read as groups: `Mx Nitro Unleashed`
  becomes `Mx Nitro` (group UNLEASHED). The rule is consistent across the game's pages, so grouping is right; only the
  display title loses the word. "Anomaly", "Reloaded", "Venom" are not treated as groups.
- `EMU` and `Ryujinx Emulator` packages stay separate games: they are Switch builds, not editions of the PC game.
- Roman vs Arabic numerals are not unified (`Hellblade II` vs `Hellblade 2`).
- Slug truncations made by the site (`Vagrus The Riven Realms T`) stay as they are.
- A verified heading without a version takes the version its slug still carries
  (`007-first-light-free-download-v1-1-0` with the heading "007 First Light PC game via ..." gives `v1.1.0`).

## M2 Grouped storage and queries (`catalog_store.py`, `catalog.py`)

What works:
- Additive migration: nine columns on `entries` (`game_key`, `game_title`, `version`, `edition`, `grp`, `build`,
  `label`, `vsort`, `parsed`), a `games` table (one row per key: title, search text, latest page, latest label,
  lastmod, page count, plus artwork columns used by M4) with `games_recent (lastmod DESC, key)` and
  `games_az (title COLLATE NOCASE, key)` indexes, and a `sitemaps` table for M5. `__init__` only adds columns
  (metadata-only ALTERs); the `entries_game` index, the parsing and the grouping run on the first grouped call
  (`_ensure_games`, once per service, guarded by a lock and the `games_parser` meta value). Bumping
  `catalog_titles.PARSER_VERSION` re-parses and regroups on the next grouped call.
- `search_games(query, sort=recent|az, offset, limit<=200, filter=all|installed|updates)` -> `{total, items}` with
  the contract's GameCard; every query word must match (literal LIKE with escaping). `cover_path` is the game's own
  art (M4) or, until then, a cover already cached for one of its pages by the existing `artwork()`.
- `get_game(key)` -> GamePage, local only, versions newest first (release identity first since Steer 1, see below).
  Display title: the newest verified heading, else the newest page's parsed title.
- `set_library(records)`: in-memory; `installed_game_id` and `update_available` come from it (update rule: M5).
- `_save_batch` (one sitemap) parses every page it writes and, once grouping exists, regroups the touched keys in the
  same transaction, so new pages join their game immediately; `details()` re-parses a page whose real heading was
  read and regroups its old and new game.

Verification:
- `tests/test_catalog_games.py` (13 tests so far): card shape, grouping, sort/offset/limit and clamping, literal
  search, versions order and tie-break by version, laziness (no `games` row after `__init__`), migration of the
  schema the owner runs today, re-parse on a parser bump, sync adding a page to an existing game, a verified heading
  moving its page, library badges and filters, page-cover fallback, latency on a 12,000-page index.
- Snapshot copy (`measure_games.py`; the owner's old schema, 95,780 pages): `__init__` with migration 166 ms; first
  grouped call (parse + group) 3.2 to 3.8 s on a worker; 27,278 games. `search_games` latency, median / max of 7 on a
  fresh service: `""` 2.7 / 20 ms, `"007"` 20 / 35 ms, `"satis"` 28 / 47 ms, `"a"` 5 / 18 ms, `"first light"`
  17 / 31 ms (target 150 ms). `get_game("elin")` with 305 versions: 3 ms.

## M3 Versions and sources (`game_details`)

What works:
- `game_details(key, entry_id=None, *, cancel=None)` loads the chosen version (default: the latest) through the
  existing `details()` (robots, bounded article read, real heading, media URLs) and returns the game page. Nothing is
  downloaded: only that version's article is requested.
- Each Version's links carry `kind` (`auto` for `downloads.classify` kinds direct/pixeldrain/mediafire, `manual`
  otherwise) and `host` on top of the existing link dict; `recommended_link` is direct HTTP over Pixeldrain over
  MediaFire, else the first manual link, else `""`.
- Refusals: an `entry_id` of another game, an unknown key, a set cancel Event (`GameDockError("Cancelado")` before any
  request).
- Decision: when the real heading moves the page to another game, the page of the game that now holds it is returned
  (its `key` differs from the requested one; the UI should follow `page["key"]`).

Verification: 4 more tests in `tests/test_catalog_games.py` against a local server (kinds and recommendation, host
order, chosen version, cancel with zero requests, a page moved by its heading). `tests/test_catalog_games.py` +
`tests/test_catalog.py`: 34 passed.

## M4 Artwork (`steam_store.py`, `artwork.py`, `catalog.py`, `catalog_http.py` allowlist)

What works:
- `catalog_http.STEAM_HOSTS` (allowlist addition only): store.steampowered.com and the Steam CDN hosts.
- `steam_store.SteamStore`: `search` (storesearch), `appdetails` (Spanish short description cleaned of tags and
  entities, genres, release date, up to six screenshot thumbnails, `header_image`), `image` (CDN file names tried on
  every CDN, or a full Steam image URL). Every request goes through `catalog_http.fetch_bytes` (public addresses,
  bounded, cancellable) and its final URL must stay on the allowlist. A process-wide token bucket (1 request/s,
  burst 4) paces requests; a 429 or 5xx starts a 15-minute process-wide cooldown during which no Steam request is made.
- `steam_store.match`: exact normalized name first, then title plus edition, then a store name that parses to the
  same key once its own edition is removed; soundtrack, OST, DLC, demo, modeler, expansion, season pass, artbook,
  playtest, dedicated server, SDK, editor, pack, prologue and benchmark items are refused unless the title names them.
- `CatalogService.game_art(key, hero=, screenshots=)`: Steam match by title (cached in `steam_matches`: found forever,
  not found retried after 7 days, network failures not cached and retried after 5 minutes), then cover
  `library_600x900.jpg`, else `header.jpg`, else appdetails' `header_image` (newer apps keep their art under hashed
  paths, measured live: see the probe), hero `library_hero.jpg` and `logo.png` with `hero=True`, appdetails metadata
  with `hero` or `screenshots`, six screenshot thumbnails with `screenshots=True`. Images reuse
  `catalog_media.decode_bounded/encode/store` (4 MiB, 16 MP, raster only, owned files) under
  `art/steam-<appid>/`, shared by catalog games and library records; per-image failures are remembered in
  `steam_images` (refused/invalid: 7 days, transient: 5 minutes). When Steam gives no cover the page's own
  og/featured image comes from the existing `artwork()`. Missing everywhere: empty paths and `art_state="missing"`.
  A Steam name that normalizes to the same key replaces the slug-derived display title ("Senua's Saga: Hellblade II"
  instead of "Senuas Saga Hellblade II") and survives regrouping.
- `artwork.library_art(service, game_id)`: `art_appid` or `app_id` first, else `source_key` (through `game_art`),
  else the record's name (parsed, so "(local)" and "(instalador)" are ignored). It writes only empty art fields
  (`cover_path`, `hero_path`, `logo_path`, and `art_appid` when matched by title) through `update_game`, so the
  owner's cover or the Satisfactory splash is never replaced. Cancellation raises `GameDockError("Cancelado")`.

Verification:
- `tests/test_artwork.py` (15 tests, local server on 127.0.0.1:18741 with a free-port fallback, recorded-shape JSON,
  images generated in memory): matching rules, token bucket timing with a fake clock, the default client refusing
  non-Steam hosts, full art (cover from the second CDN, hero, logo, metadata, 6 of 8 screenshots, then zero requests
  when cached), header fallback and better spelling kept on regroup, appdetails `header_image` fallback, negative
  cache for a week then retried, missing everywhere, cooldown after 429 and 503 shared by other games, hostile
  bytes and an off-allowlist redirect storing nothing, cancel before any request, `library_art` by app id (owner's
  cover kept, nothing else changed), by source key then by name (one title search for both), no match.
- Live probe, `live_probe.py` on the scratch copy of the catalog, page fallbacks disabled, hard budget of 10. All 10
  requests were used. The probe's own log was lost when its budget guard raised on the 11th request, so the results
  below are read back from what the run stored (`steam_matches`, `steam_images`, the cached files); the arithmetic
  (3 + 1 + 4 + 1 + 1 = 10, the 11th refused) matches:
  1-3. `shared.akamai.steamstatic.com/.../526870/library_600x900.jpg`, `library_hero.jpg`, `logo.png`: 200, cached
       (re-encoded copies: cover 38,786 B, hero 128,963 B, logo 123,869 B).
  4. storesearch "007 First Light": matched app 3768760 "007 First Light".
  5-8. 3768760 `library_600x900.jpg` and `header.jpg` on both CDNs: 403/404 (stored as refused). This is why the
       appdetails `header_image` fallback was added afterwards; it is covered by a local test, not by a live request.
  9. storesearch "Senuas Saga Hellblade II": no acceptable match (negative cache).
  10. storesearch "Core Keeper": matched app 1621690 "Core Keeper"; its cover request was refused by the budget.

## M5 Incremental index and update detection

What works:
- `sync_index(progress=None, cancel=None, *, incremental=False)`: the sitemap index's per-sitemap `<lastmod>` is
  stored in the `sitemaps` table only after that sitemap's pages were saved. With `incremental=True` a sitemap whose
  lastmod equals the stored one is skipped (counted as done, progress message "<name> sin cambios"); a sitemap that
  failed, is new, changed or has no lastmod is read. `changed_sitemaps` counts those in both modes. The existing
  result keys are unchanged. The first incremental sync after this upgrade reads every sitemap once (no lastmod was
  stored before).
- `index_age()`: seconds since the last complete sync (`complete_at` meta, written on every complete sync); an
  index completed by an older build falls back to its `last_sync` while `complete` is `1`; otherwise `None`. A failed
  later sync does not reset the age.
- `check_game_updates(records)`: one item per record with `source_key` and `source_entry_id` whose game's latest
  page is strictly newer than the installed page by the Steer 1 rule, in the UpdateReport item shape.
  `current_label` is the record's `installed_label`, else the installed page's label, else its date; `new_label` is
  the latest page's label, else its date. The same rule drives `update_available` and the `updates` filter.

Verification: 5 more tests in `tests/test_catalog_games.py` (incremental skips with zero sitemap requests, a changed
sitemap read alone and its new page grouped at once, a full sync reading everything, a failed sitemap read again,
`index_age` for new/complete/failed-after-complete/older-build indexes, update items incl. same-lastmod version
order and records that must give none). `tests/test_catalog.py`'s exact result dict gains `changed_sitemaps`.

Full suite: `run-gate.sh meta` at 14:08 under load average 20 to 28 gave 582 passed, 2 failed, both wall-clock
budget tests of `tests/test_catalog_review_regressions.py` (`test_metadata_budget_bounds_partial_headers_after_a_redirect`,
`test_a_legitimate_transfer_outlives_the_metadata_and_header_budgets`, 0.5 to 1 s budgets that include spawning the
DNS helper interpreter). They passed alone right after (2 passed) and the rerun of the whole gate at 14:16 under load
10 gave **584 passed, 0 failed** (`gdgate-meta-141652.log`). Their code paths (`catalog_http` budgets) are not
changed by this branch apart from the `STEAM_HOSTS` constant.

## Final counts

- After Steer 1 (head of the GREEN commit): scoped (owned test files `test_catalog_titles.py`,
  `test_catalog_games.py`, `test_artwork.py`, `test_catalog.py`, `test_catalog_media.py`) **260 passed, 0 failed**;
  full suite through `run-gate.sh meta` **591 passed, 0 failed** (`gdgate-meta-144738.log`); ruff clean.
- Before Steer 1 (`f2d3810`): scoped 253 passed, full 584 passed (`gdgate-meta-141652.log`).
- `ruff check src scripts tests`: clean.

## Not verified

- The appdetails `header_image` cover fallback against live Steam (added after the probe showed app 3768760 has no
  plain CDN files; covered by a local test only).
- Why live storesearch gave no acceptable match for "Senuas Saga Hellblade II" (the response was not recorded; the
  budget was spent). The title stays negative-cached for 7 days on the scratch copy only.
- A live cover for Core Keeper (1621690): matched, but its cover request was cut by the probe budget.
- Steam's real tolerance for the 1 request/s pace over a long session; the store robots.txt is not re-read at
  runtime (the contract records it as measured on 2026-11-10).
- The page-image fallback against the live source site (exercised only against the local server; it reuses the
  existing, already reviewed `artwork()` path).
- Any UI use of these calls (the UI child integrates them; no screen was rendered here).

## Decisions

- SUPERSEDED by Steer 1 (parent decision, the owner did not state the rule): the contract's "newest page by sitemap
  lastmod, then version" let a re-dated older build show as the latest (Cyber Knights Flashpoint: Build 24742078
  re-touched 2026-09-29 over Build 24971131). A re-dated old build must never show as the latest, and update
  detection must never offer an older build than the one installed. The parent updates the contract.
- `search` text of a game is its display title plus its key, so "007firstlight" and "first light 007" both find it.
- Steam names replace the display title only when they normalize to the same key.
- `GameCard.latest_label` stays `""` for pages without version or build; the UI shows `latest_date` then.

## Requests for the parent

1. `tests/fakes_redesign.py` `FakeCatalog.sync_index` returns `{"pages", "complete", "changed_sitemaps"}` and
   `FakeCatalog.stats` returns `{"pages", "complete", "source", "last_sync": float}`; the real ones return
   `{"indexed", "sitemaps_done", "sitemaps_total", "complete", "errors", "changed_sitemaps"}` and
   `{"indexed", "last_sync": ISO str, "complete"}`. Please align the fakes (the signature test does not cover these).
2. Contract note for `game_details`: when the real heading moves the page to another game, the returned page has a
   different `key`; the UI should follow `page["key"]`.
3. Contract note: `CatalogService` gains two helpers used by `artwork.library_art`, outside the contract:
   `steam_art(appid, *, cover=True, hero=False, cancel=None) -> {"cover_path", "hero_path", "logo_path"}` and
   `steam_appid_for(title, *, cancel=None) -> str`, plus the `steam` attribute (a `steam_store.SteamStore`, replaced
   by tests).
4. UI (via the parent): call `set_library(game_service.list_games())` before using the `installed`/`updates`
   filters and after library changes; the first grouped call on the owner's 95,780 pages takes about 5.2 s
   (one time per parser version), so run it in a worker with a loading state; `game_art` is network work for a worker.
5. `CatalogService.__init__` now adds the new columns with metadata-only `ALTER TABLE`s: 166 ms once on the owner's
   old database, instant afterwards.

## Steer 1: release identity before sitemap lastmod (commits after `f2d3810`)

Rule, one comparator for every consumer (versions order, `latest_*` on cards and the games table, `update_available`,
the `updates` filter, `check_game_updates`):
- `catalog_titles.release_identity(version, build) -> (scheme, value)`: `build` (a build number; wins when a page has
  both), `date` (v20250317), `number` (a single integer, v162837), `dotted` (v1.3.2, v0.9.3p1, 1.0.8.hf1), or none.
- Pairwise (`catalog._newer`, used for updates): same scheme -> strictly higher value; otherwise strictly later
  lastmod. An installed record is outdated only when the latest page is strictly newer than its `source_entry_id`
  page, so a re-dated page with the same or a lower build/version never yields an update.
- Total order inside a game (`catalog._rank_keys`, stored per page as `entries.rank_key`, `get_game` orders by it,
  `games.latest_entry` is its maximum). The pairwise rule is not transitive across schemes, so whole schemes are
  ranked: the scheme most of the game's pages use first, a tie to the scheme of the most recently dated page, pages
  naming no release last; inside a scheme by value, then lastmod, then page id. With one build page and one version
  page this is exactly "the later lastmod decides". Editions do not order by themselves (Deluxe v1.9 sorts between
  v2.0 and v1.5).
- `search_games(sort="recent")` follows each game's latest release date (the date its card shows), so a bulk
  re-dating no longer floods "recent".
- Regrouping: the grouping stamp in meta is now `"<PARSER_VERSION>:<GROUPING_VERSION>"` (`2:2`); any database grouped
  by the old rule (stamp `1`) re-parses and regroups on the next grouped call. `PARSER_VERSION` is 2 because the
  measurement found a `version_sort` bug: letters sorted above numbers, so Resident Evil 2 `v1.0.hf4` (a hotfix of
  1.0) outranked `v1.0.2.0`. Letters now sort below numbers at the same position, while an extension stays newer
  (1.0.8 < 1.0.8.hf1, 0.7.053 < 0.7.053a).

Tests: RED commit `4bb9dcb` (7 failing on the lastmod-first code): Cyber Knights Flashpoint's real five pages and
lastmods (Build 24971131 latest, not the re-touched 24742078), a newer version with an older lastmod (and an edition
between), mixed schemes falling back to lastmod (both directions) and unversioned pages by lastmod, an installed
Build 100 with a re-dated Build 99 and a re-dated duplicate Build 100 giving no update and no badge, Build 101 with
an older lastmod giving one, a database grouped by the old rule regrouped on the next call. GREEN adapts three
expectations that encoded the old rule (007 order: builds before versions; recent sort; a heading-moved page with
v3.0 now first) and adds `release_identity`/`version_sort` unit tests.

Measurement (`measure_steer1.py` on a fresh scratch copy of the snapshot): first grouped call 5.2 s (was 3.5 s: every
page's `rank_key` is written); **4,290 of 27,278 games (15.7 %) change their latest page** versus lastmod-first; in
none of them is the label the same (each change picks another release), and in 1,078 the old latest named no release
at all. 20 random changed games read by hand (seed 20261110): 12 are a re-dated older build or version replaced by
the higher one of the same scheme; 5 swap a build page for a version page by the dominant-scheme rule (Dont Die In
The West, System Shock 2 25th Anniversary Remaster, Driftwood, Eerie 2, Into The Emberlands); 3 replace a page naming
no release by a labelled one (Omori, Volkolak, Monster Jam Showdown). Five of them:

| Game | Old latest (lastmod-first) | New latest |
|---|---|---|
| Space Engineers | v20240523, re-dated 2026-08-27 | v1.207.021, 2025-09-17 |
| Hexarchy | Build 21867816, re-dated 2026-09-06 | Build 24696779, 2026-08-31 |
| Somber Echoes | Build 21603545, re-dated 2026-09-06 | Build 21802321, 2026-02-06 |
| Captain Blood | v82473, re-dated 2026-08-27 | v83901, 2025-10-06 |
| Jet Runner | v1.0.4, re-dated 2026-09-06 | v1.0.5, 2025-09-29 |

Cross-scheme cases stay a judgement of the dominant scheme and can be wrong: Eerie 2's Build 21951321 (2026-05-23)
gives way to v20250421 (2025-04-24) because most of its pages carry date versions, although that build is probably
newer. The site publishes no release date to do better; the parent may prefer to let a cross-scheme page win when
its lastmod is much later, at the cost of letting re-dated pages back in.
