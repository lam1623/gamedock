# Redesign UI handoff (child `ui`, branch `feat/4-redesign-ui`)

Status: milestones 1-4 done (shell and library; grouped catalog and game page; Descargas and the install flows; Ajustes, updates and dialogs). This file is
updated after each milestone; the final version holds the score and the remaining defects.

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
- `tests/test_redesign_ui.py` 48 passed (adds settings persistence and refusal, dependent switches,
  Acerca de check, startup check honouring the settings, pill apply then restart after close,
  auto-apply asking once, game update badges and update install, English parity).
- Captures: `/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots/m4/` (each Ajustes tab, the
  pill before and after applying, Añadir juego with an executable and with an archive, Editar,
  Diagnóstico, a failed preparation with Reparar).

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

## Decisions

- The legacy page-level catalog (`ui/catalog.py`, per-page results and download jobs) stays as the
  fallback catalog when the catalog service's grouped API is still a stub; tests outside the ui row
  (`test_catalog_integration.py`, `test_catalog_review_regressions.py`) drive it directly.
- Library status words: Listo para jugar (prepared/exited), Jugando, Necesita preparación (new),
  Actualización disponible, the failure in one line (card: "No se pudo preparar").
- Chip "Instalados" shows records that are ready to play (prepared, exited or running).

## Requests for the parent

- `tests/fakes_redesign.py`: `write_png` is pure Python; a 35-game `FakeCatalog` costs about 3 s to
  build. A cache of written fixtures (or smaller default shots) would speed every UI test that builds
  one; meanwhile my harness builds 4-game catalogs except where the grid needs more.
