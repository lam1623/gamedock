# Brief: meta child (catalog games, artwork, incremental index, update detection)

Issues: #4 (catalog, artwork) and #6 (update detection). Footer: `Refs #4` (add `Refs #6` on M5 commits).
Branch `feat/4-catalog-games`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-catalog-games`.
Read `docs/redesign-contract.md` and `docs/evidence/2026-11-10-redesign/COMMON.md` first. Your files are the
"meta" row of the ownership table. Local test server port: 18741. Child name for the gate: `meta`.

## Measured facts

- The installed catalog holds 95,780 indexed pages from repack-games.com sitemaps; one game appears under many
  pages, e.g. "007 First Light Build 23531465 HYPERVISOR-P2P Free Online Steam Games for PC", "007 First Light Deluxe
  Edition Free Download (v1.1.1)", "007 First Light Free Download (v1.3.2)", "007 First Light PC game via Direct
  Download Links & Torrent Files, DLCs and instantly Get pre-install Steam", "027-TENOKE Free Online Steam Games for
  PC". Titles start as slug-derived labels (`title_from_slug`); `title_verified` marks pages whose real heading was
  read.
- For a realistic corpus, make a READ-ONLY snapshot of his catalog DB into your scratch dir with sqlite's backup
  API (`sqlite3.connect('file:/home/lino/.local/share/gamedock/catalog/catalog.sqlite3?mode=ro', uri=True)`), never
  open the original for writing. Use the snapshot for measurements and to pick fixture titles.
- Steam store, measured 2026-11-10 without a key: `https://store.steampowered.com/api/storesearch/?term=<q>&l=english&cc=US`
  (items with id, name), `https://store.steampowered.com/api/appdetails?appids=<id>&l=spanish` (short_description,
  genres, release_date, screenshots with path_thumbnail 600x338 and path_full), art at
  `https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/<id>/{library_600x900.jpg,library_hero.jpg,logo.png,header.jpg}`
  (same files at `https://cdn.cloudflare.steamstatic.com/steam/apps/<id>/`). Satisfactory is app 526870: cover 50 KB,
  hero 240 KB, logo 124 KB. Store robots.txt does not disallow `/api/`.
- The existing media pipeline (`catalog_media.py`, `CatalogService.artwork`) already validates and caches images
  safely (4 MiB, 16 MP, raster only, owned files, cooldown). Reuse it; do not write a second image path.

## Milestones (priority order, commit after each)

1. **Title parsing** (`catalog_titles.py`, `tests/test_catalog_titles.py`). `parse_title(raw) -> dict` with `game`,
   `key`, `version`, `edition`, `group`, `build`. Remove site noise ("Free Download", "Free Online Steam Games for
   PC", "PC game via Direct Download Links ...", "Repack", "-TENOKE", "HYPERVISOR-P2P", "(v1.3.2)", "Build 123", ...)
   and keep editions (Deluxe, GOTY, Definitive...) in `edition`, not in the key. Build the test table from about 150
   real snapshot titles covering every form you find. Measure on the whole snapshot: pages, distinct keys, the 30
   largest groups and 30 random groups; read them for over-merging (a base game swallowing "Soundtrack", "Modeler",
   a sequel "II") and under-merging (one game split by leftover noise). Put the numbers in the handoff.
2. **Grouped storage and queries** (`catalog_store.py`, `catalog.py`). Additive migration (new columns on `entries`
   and a `games` table with indexes), backfilled lazily on the first grouped call, never in `__init__` (the UI may
   construct the service on the GUI thread). Implement `search_games`, `get_game`, `set_library` exactly as the
   contract says (sort recent/az, filter all/installed/updates, offset/limit). Measure on the snapshot: backfill
   time, and `search_games` latency for "", "007", "satis", a 1-letter query (target under 150 ms each). New pages
   from `sync_index` must land in their group immediately.
3. **Versions and sources** (`game_details`). Each Version lists the page's links with `kind` from
   `downloads.classify` (`auto` for supported automatic hosts, `manual` otherwise), `host`, `label`, and
   `recommended_link` (direct HTTP over Pixeldrain over MediaFire, else the first manual link). Loading details for a
   version reuses `details()`; nothing is downloaded.
4. **Artwork** (`steam_store.py`, `artwork.py`, `catalog_http.py` allowlist additions only). `game_art(key, hero=,
   screenshots=)`: match by normalized title through storesearch (exact normalized name first; reject soundtrack,
   DLC, demo, modeler, expansion matches unless the title has them), then appdetails for the Spanish description,
   genres, release date and up to six screenshot thumbnails; cover `library_600x900.jpg` (fallback `header.jpg`),
   hero `library_hero.jpg`, `logo.png`. Fall back to the page's own image through the existing `artwork()`; missing
   art returns empty paths and `art_state="missing"`. Rate limit (a token bucket of about 1 request/s, burst 4), a
   long cooldown after 429/5xx, and a persistent negative cache (no match: retry after 7 days). `artwork.library_art`
   for library records: `art_appid` or `app_id` first, else `source_key`, else the record's name; updates only the
   art fields through `service.update_game` and returns the record. Tests use a local server with small recorded
   JSON and generated images (no network). Live probe allowed: at most 10 real Steam requests during the whole run
   (Satisfactory 526870 plus three catalog titles), each listed in the handoff with its result.
5. **Incremental index and update detection**. `sync_index(..., incremental=True)` skips sitemaps whose `lastmod`
   did not change (store each sitemap's lastmod), returns `changed_sitemaps`; `index_age()`;
   `check_game_updates(games)`: a record with `source_key` whose group's latest page is newer than its
   `source_entry_id` page (by lastmod, then version) yields one item in the contract's shape.

Finish: full suite through the gate, ruff, handoff `docs/redesign-meta-handoff.md`, result
`docs/evidence/2026-11-10-redesign/meta-result.json`.

## Limits

- Do not touch UI files, the install pipeline, settings/updates/sandbox modules or `service.py`.
- Never download a game payload; artwork and metadata only, bounded as above.
