# Brief: #11 one-click cards and #12 the game's own page (child: gamepage)

Issues: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/11 and
https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/12 (read both acceptance lists).
Read `docs/evidence/2026-11-10-redesign/COMMON.md`, then `docs/evidence/2026-11-10-wave2/WAVE.md`. Branch
`feat/12-game-page`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-12-game-page`. Commits for the
one-click fix say `Refs #11`, the page `Refs #12`.

## Facts (parent, on `ea1bc23` plus the base)

- His screenshot of the installed build: `/home/lino/.config/Electron/global-storage/media/hermes-paste-1794365619142.png`
  (look at it: hero, the unfolded paths panel, the library grid with the two dashed action cards).
- `ui/window.py`: the library grid `game_list` holds the action cards `ACTION_ADD` / `ACTION_BROWSE` (`card.add`,
  `card.browse`), handled by `_on_card_activated`, connected to `itemActivated` (double click or Enter);
  `currentItemChanged` → `_on_selection` selects a game for the hero.
- "Detalles" is `details_toggle`, a checkable link in the hero's facts row that unfolds `details_fold` /
  `details_panel` (`_build_details`, `_fill_details`, `_show_details`, `_toggle_details`) in the main view. Its Runtime
  row prints "Automático".
- The model: the catalog game page (`GamePageView` in `ui/catalog_games.py`: full-bleed hero with logo, description,
  screenshot strip, right column, primary action). Its real-data capture:
  `/home/lino/AI/personal/games/.tmp/gamedock-redesign/live-9/catalog-game-1440x900.png`. Import its widgets if they fit;
  never edit `catalog_games.py` (the #15 child owns it).
- Library records carry `name`, `exe`, `install_dir`, `working_dir`, `prefix_path`, `userdata_path`, `runtime_id`,
  `renderer`, `fullscreen`, `engine`, `platform`, `status`, `last_error`, `last_action`, `cover_path`, `hero_path`,
  `logo_path`, `art_appid`, `app_id`, `source_key`, `installed_label`, `installed_at`. `artwork.library_art` already
  matches a record to Steam art (by `art_appid`/`app_id`, `source_key`, or name); the catalog has description,
  screenshots, genres and release date for matched games (`CatalogService.get_game(key)`); "Satisfactory (local)"
  matches catalog key `satisfactory`.
- The software slot: `components_view.GameSoftwareSection` (WAVE.md).

## Work, in order (commit after each)

1. #11: one click on Añadir juego or Explorar catálogo triggers it; Enter and Space still do; game cards unchanged.
   RED test with real mouse clicks (`QTest.mouseClick` on the item's rect) first, then the fix.
2. #12: Detalles opens the game's page (new `ui/game_view.py`), with a back control and Escape to the library:
   - hero: hero art, logo or title, status line, Jugar and the actions the hero offers today;
   - facts: runtime by its real name (resolved through `list_runtimes()` in a worker; never "Automático"), renderer,
     display mode;
   - description, screenshots, genres and release date when the game is matched (helpers you add in `artwork.py`,
     run in workers, cached); nothing at all when unknown;
   - the paths card (what the fold shows today) with Abrir carpeta, and the last error with Reparar when the record's
     action is `repair_sandbox`;
   - `GameSoftwareSection` mounted, `refresh(game)` on every record change.
   The fold in the main view goes: Detalles navigates. Spanish first, English parity (`strings.py`). Tests on the fakes.
3. Geometry and keyboard: 1100x740, 1440x900 and 1920x1080 without sideways scrolling or clipping; Detalles, Tab through
   the page, Escape back. Real-data captures of Satisfactory's page at the three sizes (copy `realpreview.py` into your
   scratch dir and add opening the library game page). Look at every capture and score it honestly in the handoff.
