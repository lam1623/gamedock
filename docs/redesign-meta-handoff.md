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
- `PARSER_VERSION = 1`: bump it to re-parse stored pages lazily.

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
- `get_game(key)` -> GamePage, local only, versions newest first (sitemap lastmod, then `version_sort`, then id).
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
