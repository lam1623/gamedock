# Redesign UI handoff (child `ui`, branch `feat/4-redesign-ui`)

Status: milestone 1 done (tokens, font, icons, shell, library hero and cover grid). This file is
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
