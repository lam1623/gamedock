# GameDock wave 2: game page handoff (child `gamepage`, branch `feat/12-game-page`)

Issues: #11 (one-click action cards) and #12 (Detalles opens the game's own page). Base: `f5b35f0`
(`chore/12-13-base-slots` plus the wave brief). New commits only, nothing pushed.

Gate on `ec12079`: `gdgate-gamepage-214858`, 899 passed, 0 failed (base 866). Ruff clean.

## Milestone 1: #11 one click on Añadir juego / Explorar catálogo

What works
- One click on either dashed card in the library grid opens Añadir juego or the catalog
  (`ui/window.py`: `itemClicked` → `_on_card_clicked` → `_fire_card`).
- Enter / Return still work (`itemActivated`, emitted by `CoverGrid.keyPressEvent`), Space now works
  too (window event filter on `game_list`, only for action cards; `covers.py` belongs to #15 and is
  untouched).
- A double click delivers a click and an activation; the same card fired again within
  `QApplication.doubleClickInterval()` is ignored, so one dialog opens, not two. The same guard
  covers desktops whose style activates items on a single click.
- Game cards unchanged: one click selects, Enter or a double click plays.

Verified
- RED commit `131edf3` first: the two one-click tests and Space failed on the base, the rest passed.
- `tests/test_game_page.py` (#11 part, 7 tests) uses real `QTest.mouseClick` on the item's rect in the
  viewport and real key clicks. A double click is modelled as a desktop delivers it (a click, then
  the double-click press and release): `QTest.mouseDClick` alone, as the very first mouse event,
  produced no item signal at all offscreen.

## Milestone 2: #12 the game's own page

What works
- Detalles (`detailsToggle`, now a plain link, not checkable) opens `GameView` (new
  `ui/game_view.py`, object name `libraryGamePage`) in the window's outer stack. Biblioteca stays
  checked in the sidebar, the title bar stays hidden (the page opens on its own hero). Volver, Escape
  or the Back key return to the library with the focus on the grid. The fold (`detailsFold`,
  `detailsPanel`, `_fill_details`, `_toggle_details`) is gone from the main view.
- Same anatomy as the catalog game page: full-bleed hero (hero art, logo contain-fit or the title,
  status dot and words, genres and release date, the operation message, Jugar, Preparar, Reparar,
  Actualizar a vX and the same overflow menu as the library hero: Acceso directo, Diagnóstico,
  Editar, Abrir carpeta, Quitar). Action states come from the same rules as the library hero
  (`_sync_page_actions`); page actions always act on the page's game (`_page_select` re-selects it
  first, also when the shared menu opens).
- Ejecución card: platform, runtime by its real name, renderer, display mode, profile, installed
  release. The runtime comes from `list_runtimes()` (re-read in a worker each time the page opens),
  `auto` resolves to the first available runtime (same rule as `runtimes.pick`). Never "Automático":
  "Buscando Proton" until the scan answers, "Ningún Proton disponible", "<name>, no encontrado",
  "<name>, incompleto"; Linux games say "Nativo de Linux". Renderer `auto` says "Elegido por el juego".
- Description (three lines, Leer más), up to six screenshots (catalog `ShotDialog` for the larger
  view), genres and release date (`10 sept 2024`; Steam's `10 SEP 2024` is parsed) when the record
  matches a catalog game; nothing at all when it matches none (the left column hides).
- Files card (Ejecutable, Carpeta, Prefijo, Datos de usuario) with Abrir carpeta; last error card in
  the failure colour with Reparar when the record's `action`/`last_action` is `repair_sandbox` (or the
  window learnt it from a check).
- `components_view.GameSoftwareSection(service, "", language)` is mounted on the page (right column,
  under Ejecución) and `refresh(game)` runs on every record change (`set_game` is called from
  `_show_details`, which every record change goes through).
- `artwork.py` (new helpers, `library_art` untouched):
  - `catalog_key_for(catalog, game)`: the record's `source_key` when the catalog has it, else the key
    of its parsed name (`catalog_titles.parse_title`: "Satisfactory (local)" is `satisfactory`),
    refused when record and catalog game carry different Steam app ids. Local reads only.
  - `library_details(catalog, game, *, fetch=False, cancel=None)`: `{"key", "title", "description",
    "screenshot_paths", "genres", "release_date"}` or `{}`; screenshot paths only when the file
    exists. `fetch=True` calls `CatalogService.game_art(key, hero=True, screenshots=True)` only when
    description or screenshots are missing, so the catalog caches Steam's data in its database.
  - `page_complete(info)`.
  - The window runs the cached read first, then (once per record per session) the fetch, each in a
    worker (`page:<id>`, `page:<id>:fetch`, the window's cancel event), and keeps the answer per
    record identity (`source_key`, name, `art_appid`, `app_id`) for the session.
- Strings: `page.*` keys and `tip.details` appended to `ui/strings.py`, Spanish first, English parity
  (the existing parity test covers them).

Verified
- `tests/test_game_page.py` (#12 part) and `tests/test_library_details.py` (9 tests, an in-memory
  catalog with the real method shapes). `tests/test_ui.py::test_selection_shows_details` adjusted: it
  pinned the fold; it now opens the page and reads `detail_exe` / `detail_profile` there.

## Milestone 3: geometry, keyboard, real-data captures

What works
- 1100x740, 1440x900, 1920x1080: no horizontal scroll (`horizontalScrollBar().maximum() == 0`, body
  width equals the viewport), long paths and errors wrap inside their cards (value labels never ask
  for width), hero actions inside the window and apart, every button keeps its full text.
- Keyboard: Space/Enter on Detalles opens the page with focus on Jugar (Volver when Jugar is
  disabled); Tab runs Volver, Jugar, Preparar, Reparar, Actualizar, ⋯, Leer más, the screenshots,
  Abrir carpeta, Reparar; Escape returns to the grid. A mouse click on Detalles leaves the focus on
  the page itself: no white ring on a button nobody pressed (the first real capture showed one on
  Jugar).

Real-data captures (`/home/lino/AI/personal/games/.tmp/gamedock-wave2/gamepage/realpage.py`, a copy of
the parent's `realpreview.py` extended: copies his DBs read-only, turns the startup update checks off
in the copy, selects Satisfactory, clicks Detalles with `QTest.mouseClick`, waits for the page
workers, grabs, scrolls to the end, grabs, presses Escape). Outputs in `real-2-<size>/` and
`real-2-<size>.json`:

| Size | Page filled in | Horizontal scroll max | Body / viewport | Shots shown / loaded | Logo | Runtime | Escape back |
|---|---|---|---|---|---|---|---|
| 1100x740 | 25.5 s run | 0 | 858 / 858 | 6 / 6 | yes | Proton - Experimental | yes |
| 1440x900 | 25.4 s run | 0 | 1198 / 1198 | 6 / 6 | yes | Proton - Experimental | yes |
| 1920x1080 | 28.1 s run | 0 | 1678 / 1678 | 6 / 6 | yes | Proton - Experimental | yes |

(The run time includes the fixed 12 s library wait and the image decode waits of the script.) The
fresh copy had no art files, so the page's fetch path ran against the real Steam CDN: `game_art`
cached cover, hero, logo and six screenshots under the copy's `catalog/art/steam-526870/`.

Scores (looked at every capture)
- 1440x900: 8/10. Reads as the catalog page's sibling: same hero, logo, status, Jugar, description
  with Leer más, 3x2 screenshots, Ejecución card on the right, Archivos below. Weak: the right column
  is empty under Ejecución until #13 fills the software section; Archivos sits 120 px below the fold.
- 1100x740: 7.5/10. Still two columns; description wraps to three short lines, screenshots are about
  140 px wide, Archivos needs a 130 px scroll. Nothing clipped.
- 1920x1080: 8/10. Large screenshots, balanced; a lot of air on the right of Ejecución (same as the
  catalog page at this width).

## Decisions

- The page lives in the window's outer stack (`views`), not in `pages`, so a library reload never
  moves the reader; `_sync_game_page` leaves the page when its record disappears (Quitar from ⋯).
- Matching by name is the parser's key, guarded by the Steam app id; no fuzzy matching.
- A record with a Steam app id but no catalog game shows no description (no Steam call outside the
  catalog: its cache, limits and allowlist already exist there).
- The software section sits in the right column under Ejecución (it describes how the game runs);
  it takes the full width when the page stacks its columns (below about 800 px of viewport).
- The hero facts line on the page carries genres, release date and installed release; the runtime,
  renderer and display mode moved to the Ejecución card, so they are not repeated.

## Not verified

- A real desktop double click (offscreen QTest only), and a desktop whose style activates items on
  one click (the guard covers it; not run).
- The page with a game that matches no catalog game on real data (the owner's library has one game,
  which matches); covered on the fakes only.
- Timing of the page's catalog read on the owner's 95,780-page catalog when `_ensure_games` must
  rebuild (about 5 s once per parser version, per the contract): runs in a worker, not measured here.

## Requests for the parent

- #13: `GameSoftwareSection` is mounted in the right column of the page, about 300 to 430 px wide at
  1100 to 1920 px windows (full width when the columns stack); `refresh(game)` is called on every
  record change, with the full record. The page's section title style is `QLabel[role="section"]`
  and cards are `QFrame[role="panel"]` if #13 wants to match.
- #15: nothing changed in its files. The page imports `catalog_games.ShotDialog` and
  `catalog_strings.CatalogText` (for month names and the shot dialog's labels).
- No new dependency, no fake additions needed (one test gives the fake catalog a title-shaped key
  locally, because the real catalog keys a game by its title and the fake by its index).
