# Redesign UI handoff (child `ui`, branch `feat/4-redesign-ui`)

Status: all five milestones done, plus the parent's fix round of 2026-11-10 15:25 on top of the
merged real backends (section "Fix round" below). Score, remaining defects, what is not verified
and the requests for the parent are at the end and supersede the milestone-5 ones.

## Milestone 1: tokens, font, icons, shell, library

What works
- `ui/tokens.py` holds every colour, radius, spacing and type size; `ui/styles.py` builds the one
  style sheet from it (legacy names such as `GOLD` are aliases of the new tokens, so the page-level
  catalog panel and the dialogs pick up graphite and violet without a second palette).
- Inter: `src/gamedock/assets/fonts/` (see "Font" below), loaded by `ui/fonts.py` at window creation
  and set as the application font with `cv11 ss01 ss03`; `numeric_font()` adds `tnum`.
- Icons: Lucide 1.71.0 SVGs copied unmodified into `src/gamedock/assets/icons/` with
  `LICENSE-lucide.txt` (ISC) and `PROVENANCE.txt`; `ui/icons.py` maps GameDock names to files and
  recolours at render time.
- Shell: 232 px sidebar (mark, GameDock, Biblioteca, Catálogo, Descargas with a count badge, foot
  with Ajustes, Ayuda and the "Actualizar GameDock" pill); selection is a white 8 % fill; minimum
  window 1100x740; a title bar shows only on non-library views.
- Biblioteca: full-bleed `HeroBanner` (40 % of the height clamped 300..460, hero cropped from the
  centre-top, graphite scrims from the left and bottom, cover-colour ground plus the 2:3 cover when
  there is no hero, typographic cover without any art), logo contain-fit or the title at 40 px,
  status dot and words, Jugar (the only gradient), Preparar only when needed, Reparar when a check
  carries `action: repair_sandbox`, "Actualizar a vX" for an update, overflow menu (Acceso directo,
  Diagnóstico, Editar, Abrir carpeta, Quitar), muted facts line and a Detalles fold with paths.
- "Tu biblioteca": 2:3 cover grid (`ui/covers.py`, about 171x257 at 1440x900), title and status
  under each card, white 2 px ring on the selected card, hover tint, update badge, chips Todos /
  Instalados / Actualizaciones, search, Añadir juego (icon-only when the toolbar is narrow). With one
  or two games the grid adds "Añadir juego" and "Explorar catálogo" cards.
- Images decode off the GUI thread (`ui/images.py`, `QImageReader`, scaled once per target size,
  pixmap LRU cache, fill / centre-top / contain modes, average colour for grounds).
- Records without cover or hero call `service.game_art(id)` once per session (two at a time, with
  the window's cancel event); a stub (`NotImplementedError`) hides the feature quietly.
- `ui/workers.py`: `supports(obj, name)` detects the base's frozen stubs without calling them;
  `guarded(work)` turns a run-time `NotImplementedError` into `UNSUPPORTED`.

Verification (milestone 1)
- `tests/test_redesign_ui.py` 16 passed; existing UI tests adjusted only where they pinned the old
  layout: `tests/test_ui.py` 23 passed, `tests/test_visual_ui.py` + `test_catalog_ui.py` +
  `test_art_fit.py` + `test_visual_integration.py` 53 passed.
- Captures: `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m1/` (library with 3 and 1
  games, updates, failure, without hero, without any art, empty), 1100x740 / 1440x900 / 1920x1080.

## Milestone 2: catalog grid, game page (and the Descargas view they feed)

What works
- `ui/catalog_games.py` `CatalogWorkspace` (objectName `catalogWorkspace`) is used when the catalog
  service implements `search_games` (contract stubs are detected by `workers.supports`); otherwise
  the page-level `CatalogPanel` stays (tests outside the ui row drive it).
- Browse: large search (debounced 250 ms), sort Más recientes / A-Z, "N juegos", the index age
  ("Actualizado hace 2 h") with a refresh button (`sync_index(incremental=True)`), a 2:3 cover grid
  from `search_games`, infinite scroll (next page near the end, and when a page does not fill the
  view), captions "v1.3 · 30 oct", badges Instalado (white outline) and Actualización (violet).
  `set_library(records)` runs before a search after the library changed.
- Missing covers: `game_art(key)` only for visible cards (queue of at most 8, 2 running, once per key
  per session); typographic covers meanwhile and on failure.
- Game page (same view, Volver): full-bleed hero (hero art or the cover-colour ground with the
  cover), logo or title, facts (genres, release date, number of versions), description in three
  lines with Leer más, a screenshot strip (click opens `shotDialog` with previous/next), Versions as
  rows (newest first, the newest marked Recomendada; choosing an older one loads its links), the
  source in one line ("Pixeldrain, automática") with a menu of every link (manual hosts say they open
  the browser and swap Instalar for "Abrir en el navegador"), Instalar (gradient) and Solo descargar;
  installed: Jugar and "Actualizar a vX".
- Instalar runs `InstallService.start` on the Descargas pool and shows a one-line notice with Ver
  plus the sidebar badge, without leaving the page.

Verification (milestone 2)
- `tests/test_redesign_ui.py` 34 passed (adds grid paging, debounce, bounded visible-only art,
  typographic covers, badges, game page versions and source, screenshots, installed page, legacy
  fallback, install flows).
- Captures: `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m2/` (catalog grid,
  scrolled, game page with art / without art / installed, Descargas with every row state).

## Milestone 3: Descargas and the install flows

What works
- `ui/downloads_view.py` `DownloadsView`: running and waiting installs on top, history below; each
  row has a 2:3 cover, title and release, the stage in words ("Descargando · 1,2 GB de 4,5 GB ·
  12 MB/s · 4 min", Extrayendo, Instalando, Preparando, Listo), a 4 px progress bar with the gradient
  chunk and one action: Cancelar (sets the install's cancel event), "Continuar: <stage>" in steps
  mode, Elegir ejecutable (`choiceDialog` lists candidates with reasons, resumes with the chosen
  path), "Completa el instalador" while `waiting_for="installer_window"`, Reintentar plus the
  record's `action` button (Reparar calls `repair_sandbox`) after a failure, Jugar when ready, and a
  dismiss (x) on history rows (`dismiss`, never deletes files).
- Snapshots from `progress` cross threads through a queued signal; a provisional row appears at
  once and is re-keyed when the first snapshot brings the install id. Persisted installs load with
  `list()` the first time Descargas opens. The sidebar badge counts running and waiting installs.
- A finished install refreshes the library in place (the reader is not moved); Jugar in a row
  selects the record and plays it.
- "Solo descargar" starts in steps mode and continues automatically until the record waits before
  extracting.
- Añadir juego: an archive (.zip, .7z, .rar, .tar.*) or an installer (.msi, or an .exe named
  setup/install/installer) turns Guardar into Instalar with a one-line notice and goes to
  `InstallService.start_local`; a plain executable is registered as before.
- Prepare and diagnostics reports show checks as row tiles with a state dot; a failing check with
  `action: "repair_sandbox"` gets a Reparar button.
- Closing the window cancels every owned install and catalog call and closes once they return.

Verification (milestone 3)
- Full suite through the gate: 422 passed (`gdgate-ui-142338`), ruff clean.
- `tests/test_redesign_ui.py` 39 passed (adds Instalar to Listo with rows updating, stage line,
  steps mode, Solo descargar, choice, failure with Reparar, cancel, dismiss, unavailable pipeline,
  local archive routing, persisted list, installer hint, prompt close, check action).

## Milestone 4: Ajustes, updates, dialogs

What works
- `ui/settings_dialog.py` (`settingsDialog`): left icon tabs (General, Instalación, Actualizaciones,
  Sistema, Acerca de), rows with the label left and the control right, each group a card, neutral
  switches (grey track, white thumb when on, 2 px white focus ring). Values load from `settings()` off
  the GUI thread; every change calls `update_settings({key: value})`; a refused change is undone and
  said in one line. "Aplicar automáticamente" follows "Buscar al iniciar"; the catalog age follows
  "Refrescar el catálogo". Sistema keeps the detected runtimes and the data folder; Acerca de has the
  version, "Buscar actualizaciones" with its one-line result, and Ayuda. Without `settings()` (old
  services) only Sistema and Acerca de show.
- Updates: 4 s after start the window reads the settings and, when `check_app_updates` or
  `check_game_updates` is on, runs `check_updates(cancel=...)` in the background. An available app
  update shows the "Actualizar GameDock" pill (tooltip: the version, or the reason when it cannot
  apply); the pill runs `apply_app_update`, then becomes "Reiniciar GameDock", which asks
  `restart_argv()`, closes the window cleanly and only then launches the argv (`restart_launcher`
  seam, `QProcess.startDetached` by default). With `auto_apply_app_updates` it applies and asks once
  (`restartConfirm`, Reiniciar / Más tarde). Game updates mark library cards (badge, status
  "Actualización disponible", the Actualizaciones chip) and the hero ("Actualizar a v1.1"), which
  starts `InstallService.start(key, entry_id, update_game_id=...)`.
- Dialogs: same identity through the one style sheet; Añadir juego with an archive or installer only
  asks the name; reports show checks as row tiles with a dot and word and offer the check's action.

Verification (milestone 4)
- `tests/test_redesign_ui.py` 47 passed (adds settings persistence and refusal, dependent switches,
  Acerca de check, startup check honouring the settings, pill apply then restart after close,
  auto-apply asking once, game update badges and update install, English parity).
- Captures: `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m4/` (each Ajustes tab, the
  pill before and after applying, Añadir juego with an executable and with an archive, Editar,
  Diagnóstico, a failed preparation with Reparar).

## Milestone 5: polish and keyboard pass

Changes from the capture review
- Landscape "covers" (header or logo images, such as the Satisfactory record's) are never cropped
  into a 2:3 card any more: the card shows the typographic cover and the hero uses the image as key
  art (`ImageCache.aspect`, threshold 1.15). Seen on the read-only snapshot of the real library,
  where the 2:3 crop showed only "FA".
- Typographic covers shrink the type until the longest word fits (no word is cut).
- Ajustes: no horizontal scrolling; long paths elide with the full text in the tooltip.
- Game page: Volver sits at the hero's top-left; body columns align with the page padding; the
  window title bar hides while the game page shows so its hero reaches the top.
- Global `font-size` removed from the style sheet so widget fonts set in code (titles, tabular
  numbers) are not overridden; sizes come from the application font and role rules.
- Descargas rows show immediately when added; the version rows are kept (not rebuilt) when the page
  data refreshes, so focus and clicks survive.
- Keyboard: explicit Tab chain (sidebar, hero actions, chips, search, Añadir, grid), arrows inside the
  grids, Enter plays a library card or opens a catalog card, Escape or Alt+Left leaves the game page,
  2 px white focus ring on every control, accessible names on every icon-only button.

Verification (milestone 5)
- Full suite through the gate: 435 passed (`gdgate-ui-144632`); scoped UI files 127 passed
  (`tests/test_redesign_ui.py` 50); ruff clean on `src scripts tests` and `ui-preview.py`.
- Captures at 1100x740, 1440x900 and 1920x1080 of every scene:
  `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m5/` (78 PNGs) and the real services
  over a read-only snapshot of the owner's `gamedock.db` with the parent's `capture.py`:
  `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m5-real/` (library, the page-level
  catalog fallback, Descargas).

## Font

- Source: https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip
  (zip sha256 `9883fdd4a49d4fb66bd8177ba6625ef9a64aa45899767dde3d36aa425756b11e`).
- Bundled: `InterVariable.ttf` (sha256 `4989b125...0ccaf`), `Inter-LICENSE.txt` (OFL), and the static
  `Inter-Regular/Medium/SemiBold/Bold.ttf` from `extras/ttf/` of the same zip.
- Why the static cuts: PySide6 6.12 registers the variable font with one "Regular" style and does not
  map style-sheet weights (500/600) onto its `wght` axis; measured, 500 and 600 rendered as 400 and 700
  was synthesised. With the static cuts every weight is a real cut. `QFont.setFeature` exists in
  PySide6 6.12 and is used for `cv11 ss01 ss03` and `tnum`.
- Packaging: `pyproject.toml` package-data already covers `assets/fonts/*` and `assets/icons/*`.

## Fix round (parent, 2026-11-10 15:25), on the real backends

Priority 1: suite green, invariants kept (commit e10b730, then ea45ae7)
- `test_catalog_integration.py::test_controlled_catalog_download_to_real_ui_worker_and_desktop` (the
  two allowed functions) now drives the real UI: Catálogo grid, game page, Instalar, the real
  `InstallService` pipeline, Descargas, Jugar; it still proves nothing ran before the click, the
  archive bytes and sha256, the bwrap worker surviving the UI exit and the trusted desktop entry. The
  record is a GameDock-owned install (`installed_by="gamedock"`, writable, under the data dir).
- `test_catalog_review_regressions.py::test_real_main_window_close_is_prompt_over_trickled_download_and_details`
  drives a trickled pipeline download and a trickled game-page read in the workspace; same < 3 s
  bound, owned work cancelled, job cancelled, no part files.
- `test_visual_integration.py`: the source's own wide image is the page's hero art with both halves
  intact; the explicit link choice survives a details redraw; Solo descargar downloads once and
  registers nothing; one click per stage up to registration (stopping before preparing: no Wine).
- My three tests use stub fakes for the unavailable cases.
- Real bug found by the port: `game_details` can move a page to another key; the game page now
  follows `page["key"]` (re-keys the page and card, re-asks its art).
- Steam is an offline stub in every test I own (no public host); see the request about
  `tests/test_integration.py` below.
- Legacy `ui/catalog.py` is KEPT as the fallback for a catalog without `search_games`: its tests
  (`test_catalog_ui.py`, CAT-R3/R4 in the review regressions: extraction retry after cancel and after
  a crash, no extract without an archive) pin job-level behaviour no workspace test covers yet.

Priority 2: real-data findings (commit 486ccf6, then adb3d1d)
1. Game page never scrolls sideways at 1100/1440/1920: horizontal bar off, right column 300 px
   minimum, screenshots fill the left column in full rows of three, scaled 16:9; pinned by
   `test_game_page_never_scrolls_sideways_and_keeps_the_versions_visible[3 sizes]` with a long
   description and six screenshots.
2. A manual-only version says "Esta versión solo tiene enlaces manuales" by the source; Fuente now
   sits above Versiones (it describes the chosen version and stayed below the fold at 1100);
   versions show five rows plus "Ver las N versiones"; choosing a version with an automatic link
   brings Instalar back.
3. Logos: transparent margins trimmed (`images.trim_transparent`, C-speed bytes scan), contain-fit
   in about 440 x 150 anchored bottom-left (library hero and game page).
4. A landscape cover asks `game_art` once (even when the record has a hero), so `library_art`
   swaps in Steam's portrait cover; verified on the real snapshot (card shows the portrait cover). A
   landscape cover without replacement keeps the typographic cover, whose type shrinks until the
   longest word fits.
5. Facts line names the resolved runtime (first available for auto, e.g. "Proton - Experimental"),
   omitted while unknown, never "Automático".
6. Reparar shows after a failed Jugar or a status poll whose result carries
   `action="repair_sandbox"`, and for a record whose `last_action` says so.

Priority 3: earlier review items (commit dc5df99)
1. Chip text-fit test at 1100x740.
2. `ui-preview.py --real-art` uses the Steam fixtures under `.tmp/gamedock-redesign/real-art/`
   (never committed): captures in `ui-shots/fix-real-art/`. White title and status keep >= 4.5:1
   over a bright synthetic sky at the three sizes (measured per pixel behind the drawn text);
   the left scrim was strengthened for that. Note: Steam's Stardew `library_hero.jpg` is a night
   scene, so the bright case is tested with a synthetic sky.
3. Check names: `sandbox` = Sandbox de Flatpak, `portal` = Portal de documentos; Reparar runs
   `repair_sandbox()` then `sandbox_health()` and says the result in one line (report row and hero).
4. Update progress `{"phase", "message"}` shows in the pill while applying and in Acerca de while
   checking; Reiniciar only when `restart` is true, else the result's message in one line.
5. Real shapes: `FakeCatalog.stats()/sync_index()` aligned (signatures unchanged); sync progress
   fills the bar, errors are said in one line; skeleton cards during the first grouped query;
   `latest_label == ""` shows the date; `set_library` runs before the next search after library
   changes.
6. Ajustes focuses the selected tab; the ring shows only after keyboard navigation.
7. Screenshots take the full left column (two rows when six).
8. Steps mode says what it waits for ("Listo para descargar", "Listo para extraer"...).
9. One `InstallService(data_dir, service, catalog)` per window sharing the catalog; no fixed stage
   list; a waiting installer window offers only Cancelar; Solo descargar as confirmed.

Verification
- Full suite through the gate: 862 passed, 0 failed (`gdgate-ui-161912`); ruff clean.
- Scoped UI files: 150 passed (`tests/test_redesign_ui.py` 73).
- One gate failed in between (`gdgate-ui-161250`): the subprocess driver clicked a skeleton card
  under the niced gate; fixed in ea45ae7 (it waits for a game card) and green since.
- Real-data captures (realpreview, real services, read-only copies):
  `/home/lino/AI/personal/games/.tmp/gamedock-redesign/real-ui-1/` (1440, after P2),
  `real-ui-2-<size>/` (after P3), `real-ui-3-<size>/` (final) for 1100x740, 1440x900, 1920x1080.

## Decisions

- The legacy page-level catalog (`ui/catalog.py`) stays as the fallback when a catalog service lacks
  `search_games` (kept for the job-level invariants its tests pin; see Fix round, Priority 1).
- Library status words: Listo para jugar (prepared/exited), Jugando, Necesita preparación (new),
  Actualización disponible, the failure in one line (card: "No se pudo preparar").
- Chip "Instalados" shows records that are ready to play (prepared, exited or running).
- Fuente above Versiones on the game page.

## Score per screen (own review of `real-ui-3-*`, real data)

- Biblioteca 8/10: Steam portrait cover on the card, large trimmed logo, resolved runtime, clean
  hero at the three sizes. Weak: one game leaves a large empty area under the grid at 1920.
- Catálogo grid 7/10: layout, captions and counts are right. Weak: after 45 s most visible cards are
  still typographic (Steam art arrives two at a time, rate-limited, and many repack titles have no
  Steam match); build-number captions are long.
- Catalog game page 7.5/10: no sideways scroll, source and note in view, five versions, screenshots in
  two rows. Weak: for Satisfactory the primary action is a quiet "Abrir en el navegador" (latest
  version is manual-only) and the newest version still carries "Recomendada".
- Descargas 7/10: only the empty state exists on real data; every row state is verified on fakes
  (`ui-shots/m2`, tests).

## Not verified

- Instalar on the owner's real catalog (never clicked in realpreview by design); the real pipeline
  is exercised only with the controlled local ZIP.
- Real self-update and real portal repair (fakes and the parent's backend tests only).
- HiDPI (device pixel ratio 2); a real on-screen window; screen reader output.
- Whether style-sheet font rules keep Inter's `cv11 ss01 ss03` on every label.

## Requests for the parent

- `tests/test_integration.py` (yours) builds the real window over the real `GameService` with a
  record that has no art, so the window's once-per-session `game_art` reaches Steam's public store
  during the suite. Please stub Steam there (or add an autouse fixture in a conftest that replaces
  `steam_store.SteamStore` with an offline stub, as my tests do).
- `ui/catalog.py` can retire once a workspace-level test covers extraction retry after cancel and
  after a crash (CAT-R3/R4); today they construct `CatalogPanel` directly.
- "Recomendada" marks the newest version even when its links are manual-only: if the catalog marked
  a recommended entry per game (newest with an automatic link), the UI would show that instead.
- Packaging: `pyproject.toml` package-data covers `assets/fonts/*` and `assets/icons/*`; the static
  Inter cuts add about 1.7 MB.
