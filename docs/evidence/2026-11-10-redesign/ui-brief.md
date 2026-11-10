# Brief: UI child (the redesign of every screen)

Issues #4 (redesign, catalog), plus the UI of #5 (install), #6 (updates) and #7 (repair). Footer
`Refs #4` (add the other numbers on commits that implement their UI). Branch `feat/4-redesign-ui`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-redesign-ui`. Read `docs/redesign-contract.md` and
`docs/evidence/2026-11-10-redesign/COMMON.md` first. Your files are the "ui" row of the ownership table, plus
`docs/evidence/2026-11-10-redesign/ui-preview.py` (yours to create). Gate child name: `ui`.

## Owner's words and the bar

"y de paso mejora esa iterfaz eso lo hizo gpt pero esta feo, y que el catalogo dale una mejora ... y que la interfaz
permita instalar todo de forma automatica o dando click, y se actualice busque updats"

He called the current UI ugly. The bar is a desktop game library that looks designed: Steam's library, Playnite,
Heroic and GOG Galaxy are the structural references (hero art, cover grids, a clean game page, a real downloads
view); the look is ours (contract, "Visual identity": graphite and violet, Inter, white selection, one accent, no
glows or blur). Offscreen captures of today's screens (main and feat/4) are in
`/home/lino/AI/personal/games/.tmp/gamedock-redesign/shots-main/` and `shots-feat4/`: look at them first. Their
defects: a landscape splash letterboxed in a portrait slot, key/value tables in front of the art, crowded action rows,
large empty areas, a catalog of raw page titles repeated per release, placeholder glyphs on every card.

## Backends

Build against the fakes in `tests/fakes_redesign.py` (`FakeGameService`, `FakeCatalog`, `FakeInstalls`); their
signatures are pinned to the real ones by `tests/test_redesign_contract.py`. The real services land in parallel
(meta: grouped catalog and art; install: pipeline; updates: settings, update report, sandbox). Keep the existing
injection style: `MainWindow(service, language)` plus factory attributes (`catalog_service_factory` exists; add
`install_service_factory`, default `InstallService(service.data_dir, service, <the window's catalog service>)`).
Every backend call runs in workers (the existing `TaskRunner` / owned `QThread` operations), never on the GUI thread,
never at startup before it is needed, and is cancelled or ignored when its view goes away (stale callbacks by id).
A backend method that raises `NotImplementedError` must degrade quietly (hide that feature), never crash. If a fake
lacks something you need, write the exact request in your handoff and extend a local test helper meanwhile.

## Screens

1. **Shell.** Left sidebar about 232 px: the mark and "GameDock"; Biblioteca, Catálogo, Descargas (with a count
   badge while installs run); at the foot Ajustes, and a one-line "Actualizar GameDock" pill when the update report
   says an app update is available. Selected item: white text on a white 8 % fill, never violet. Content area with
   a top bar per page (title, search where relevant). Native window frame, minimum 1100x740.
2. **Biblioteca.** A full-bleed hero for the selected game across the content width (about 40 % of the height,
   clamped): the record's `hero_path` cropped to fill (never letterboxed), a graphite scrim from the bottom-left so
   text reads, the `logo_path` (contain-fit) or the title in large type, one status line (dot plus "Listo para
   jugar", "Jugando", "Necesita preparación", "Actualización disponible", or the failure in one line), the primary
   button Jugar (gradient fill, the only gradient on the page), a secondary Preparar only when needed, a Reparar
   button when a check or the record's error carries `action: repair_sandbox`, and an overflow menu (Acceso
   directo, Diagnóstico, Editar, Abrir carpeta, Quitar). A facts line under it in muted text (Windows, Proton
   Experimental, DirectX 12, Pantalla completa); paths and logs behind a Detalles fold. Without hero art: a ground
   built from the cover's average colour (desaturated, dark) and the cover itself at the left; without any art: the
   typographic cover. Below: "Tu biblioteca" cover grid (2:3 portrait cards, about 176x264 at 1440x900, title and a
   small status under each, white 2 px ring on the selected card, a light hover state), filter chips (Todos,
   Instalados, Actualizaciones) and search. With one or two games the page must still look composed: add an "Añadir
   juego" card and an "Explorar catálogo" card to the grid, no giant empty list. Records without cover/hero call
   `service.game_art(game_id)` once per session in the background and refresh when it returns.
3. **Catálogo.** A large search field, sort (Más recientes, A-Z), a count of games (not pages) and the index age
   ("Actualizado hace 2 h") with a refresh button. A grid of 2:3 covers from `search_games`, infinite scroll (the
   next page loads near the end), captions "v1.3.2 · 30 oct", badges "Instalado" (white outline) and
   "Actualización" (violet). Covers missing: request `game_art(key)` for visible cards only (at most 8 queued, 2
   running), refresh the card when it returns; meanwhile and on failure a typographic cover (title on a dark
   gradient derived from the title, never a placeholder glyph repeated on every card). Clicking a card opens the
   catalog game page in the same view with a Back control.
4. **Catalog game page.** Hero (`hero_path`, else the cover's colour ground), logo or title, facts (genres,
   release date, number of versions), the description (three lines, "Leer más"), a screenshot strip (click opens a
   larger view), Versions as rows (label, date, group; newest first, the recommended one marked), the source in one
   line ("Pixeldrain, automática" with a menu listing every link; manual hosts say they open the browser), then
   Instalar (primary, gradient) and "Solo descargar" (quiet). Installed: Jugar instead of Instalar, and "Actualizar
   a v1.3.2" when an update exists. Instalar calls `InstallService.start` in a worker and moves the user's eye to
   Descargas (badge, a one-line notice), without blocking the page.
5. **Descargas.** Running and waiting installs on top, history below: each row with a small cover, title and
   version, the stage in words ("Descargando · 1,2 GB de 4,5 GB · 12 MB/s · 4 min", "Extrayendo", "Instalando",
   "Preparando", "Listo"), a thin progress bar with the gradient fill, and the row's action: Cancelar while running;
   "Continuar: <next stage>" in steps mode; "Elegir ejecutable" (a small dialog listing the candidates with their
   reasons) for `choice`; "Completa el instalador" for `installer_window`; Reintentar after a failure plus the
   record's `action` button (Reparar); Jugar when ready. History rows can be dismissed.
6. **Ajustes.** A dialog in the app-ui-base pattern (left icon tabs, rows with label left and control right,
   each group a card): General (idioma), Instalación (instalación automática, crear acceso directo), Actualizaciones
   (buscar al iniciar, aplicar automáticamente, buscar actualizaciones de juegos, refrescar catálogo y su edad),
   Acerca de (version, "Buscar actualizaciones" button showing the result in one line). Switches neutral: grey track,
   white thumb when on. Every change calls `update_settings`.
7. **Updates.** Some seconds after start, `check_updates` in the background when `check_app_updates` or
   `check_game_updates` is on; show the sidebar pill for an app update (Actualizar runs `apply_app_update`, then
   offers "Reiniciar" which relaunches through `restart_argv()` after the window closes cleanly; with
   `auto_apply_app_updates` it applies and asks once to restart) and "Actualización disponible" on affected library
   cards and pages (their Actualizar starts `InstallService.start(..., update_game_id=...)`).
8. **Dialogs** (Añadir juego, Editar, Diagnóstico, confirmations): same identity. Añadir juego accepts an exe, an
   archive or an installer; archives and installers go to `InstallService.start_local`.

## Craft rules

- Tokens in one module (colours, radii 8/12/16, spacing on a 4 px grid, type scale: page title 26/600, section 15/600,
  body 14-15/400, secondary 13, caption 12, tabular figures in sizes and speeds). One stylesheet built from tokens.
- Bundle Inter Variable from the official release (github.com/rsms/inter, latest v4.x zip) into
  `src/gamedock/assets/fonts/` with its OFL license file; record URL and sha256 in your handoff; load it with
  `QFontDatabase.addApplicationFont` at window creation; set the font features if PySide6 exposes them
  (`QFont.setFeature`), else note it. Make sure `scripts/install_app.py` packaging still includes the assets
  (`pyproject.toml` package-data is the parent's: request a change if `assets/fonts/*` is not covered).
- SVG icons only, one consistent stroke set (if you copy Lucide paths, include its ISC license with provenance).
- Images: decode with `QImageReader` in workers, scale once per target size, cache pixmaps; covers fill 2:3 (crop,
  not letterbox), heroes fill and crop from the centre-top, logos contain-fit. No blur anywhere.
- Copy: Spanish first, English parity in the strings tables, no em dashes, no text arrows, titles of a few words,
  one-line notices, nothing technical on the first layer.
- Keyboard: Tab order through nav, toolbar, grid (arrows move within the grid), Enter opens or plays; visible 2 px
  white focus ring; accessible names on icon-only buttons.

## Verification you must do yourself

- Write `docs/evidence/2026-11-10-redesign/ui-preview.py`: builds the real `MainWindow` with the fakes (and
  optionally a read-only snapshot of his `gamedock.db`, as `/home/lino/AI/personal/games/.tmp/gamedock-redesign/capture.py`
  does) offscreen, drives each screen and state (library with 1 and 3 games, catalog grid, catalog game page,
  Descargas with running/waiting/failed/ready rows, Ajustes, update pill) and saves PNGs at 1100x740, 1440x900 and
  1920x1080 into `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/<milestone>/`.
- After every milestone, LOOK at the captures with your image tool, score them honestly against the bar above and
  this brief, list the visible defects (alignment, clipping, empty areas, contrast, letterboxing, crowding, text
  overflow) and fix the cheap ones before moving on. Put the final score and the remaining defects in the handoff.
  The parent reviews the same captures and will send a fix round.
- Tests (`tests/test_redesign_ui.py` and the existing UI tests, adjusted only where they pin the old layout while
  keeping every functional assertion): navigation; hero shows the selected record's art and Jugar calls
  `launch_game`; catalog grid fills from `search_games` and loads the next page on scroll; the game page shows
  versions and the recommended source; Instalar drives a fake install to Listo with Descargas rows updating; steps
  mode shows Continuar; the choice dialog resumes with the chosen path; a failed install with
  `action="repair_sandbox"` shows Reparar which calls `repair_sandbox`; the update pill calls `apply_app_update`;
  settings persist through `update_settings`; geometry at the three sizes (primary actions visible, no overlaps,
  no clipped labels); image fit (2:3 cover fills its card, a wide logo stays whole); strings tables have no em dash
  and identical keys in both languages; closing the window with work running exits promptly.

## Milestones (priority order, commit after each; first commit within 15 minutes)

1. Tokens, font, icons, the shell and the library page with hero and grid (fakes), preview captures reviewed.
2. Catalog grid and the catalog game page.
3. Descargas and the install flows (auto, steps, choice, failure with Reparar).
4. Ajustes, update pill and game update badges, dialogs restyled.
5. Polish pass from your own capture review at the three sizes, keyboard pass, full suite through the gate.

Finish: handoff `docs/redesign-ui-handoff.md` (with the capture paths per milestone and your honest score), result
`docs/evidence/2026-11-10-redesign/ui-result.json`.
