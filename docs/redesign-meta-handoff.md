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
