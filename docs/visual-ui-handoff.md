# Visual UI handoff (issue #4, UI owner)

Branch `feat/4-visual-ui`. Commits: RED `9ad9e50` (tests), GREEN `aa0b2d6` (implementation),
then a final commit with this handoff and the measured layout fixes (see `git log`).

## What changed

- **Shell** (`window.py`): a 176 px sidebar `sideNav` with vector icons for Biblioteca,
  Catálogo, Descargas (`downloadsNavButton`, plus the `downloadsBadge` count of transfers in
  flight), Ayuda and Ajustes. A 64 px `contextBar` holds `viewTitle`, `libraryCount`, search,
  filter and Añadir juego. The `pages` and `views` stacks, `toggled` navigation and every old
  object name and action stay the same.
- **Library**: `gameList` is now `cards.CardGrid`, which is still a QListWidget (IconMode,
  delegate-painted art cards, item text `name\nstate`, accessible text, hidden rows, arrow/Home/
  End keys). The selected game is a landscape strip `detailPanel`: contain-fit art `detailCover`,
  a 2-line elided `detailName` (the full name goes in the tooltip and accessible name), a status
  pill, the facts on two columns, Jugar/Preparar, then Acceso directo/Diagnóstico/Editar/Quitar.
  The secondary actions show only their icons when the column is narrower than their labels
  (accessible names and tooltips stay). Strip height is measured from the content: one or a few
  games get a large feature and a shelf sized to its cards; many games keep a compact strip.
- **Catálogo** (`catalog.py`): result cards with art, and a selected strip `catalogDetail` with
  `catalogCover`, gallery `catalogShot0..2`, `catalogDescription`, mirrors, Descargar, Abrir
  enlace (manual mirrors only, as before) and Reintentar. A `downloadsBar` under the grid shows
  the live transfer (title, state, bytes, thin bar) and `catalogShowDownloadsButton`.
- **Descargas**: a page of the same `CatalogPanel` (`show_downloads()` / `show_browse()`,
  signals `page_changed` and `activity_changed`), so operations survive view changes. The job
  rows (`JobDelegate`) show title, state with real bytes, and a progress bar only when a total is
  known (`JOB_STATE_ROLE`, `JOB_FRACTION_ROLE`). The side panel has the selected job's title,
  state, executable, installer notice, Agregar a biblioteca, Extraer and Cancelar, at the top.
- **Artwork**: capability-checked with `callable(getattr(catalog, "artwork", None))`. Nothing
  runs before Catálogo opens. Only cards intersecting the viewport are queued, at most
  `ART_BATCH = 8` waiting or loading and `ART_PARALLEL = 2` in flight (`art_peak` records the
  peak). Each image is an owned `_Operation` with its cancel event; images are decoded and fitted
  off the GUI thread (`art.fit_image`, refuses > 16 MP). A new search cancels the old batch
  (generation check), a new selection cancels the old gallery (sequence and entry id check), and
  close cancels everything. Image failures keep the monogram placeholder, raise no error banner,
  and never touch mirrors, Descargar, Cancelar or Extraer. Scrolling schedules one batch after
  150 ms; there is no background crawler.
- **Icons** (`icons.py`): original 24-unit stroke paths written for GameDock in this issue,
  rendered in memory by QtSvg (no files, no third-party set).

## Composition decision (measured at 1100x740)

| Direction | Fully visible readable cards | Selected art | Actions |
|---|---|---|---|
| A: rail + strip + wrapping grid (built) | 4 (196x199 cards) | 402x226 = 90 852 px² | beside the title |
| B: grid + 340 px inspector (computed from the same card metrics) | 4 (2x2) | 308x173 = 53 284 px² | in the inspector |

A was chosen: the same number of readable cards, 70 % more artwork, and a single game becomes
a designed feature instead of one card next to an empty grid.

## Measured geometry (x, y, w, h), from `docs/visual-ui-preview.py`

| Size | Strip | Art | Jugar | Grid |
|---|---|---|---|---|
| 1100x740, 10 games | 200,80,876,324 | 402x226 | 641,295 | 200,420,876,300 |
| 1440x900, 10 games | 200,80,1216,324 | 519x292 | 758,295 | 200,420,1216,460 |
| 1440x900, 1 game | 200,80,1216,449 | 665x374 | 904,297 | 200,545,1216,237 |
| 1920x1080, 10 games | 200,80,1696,530 | 885x498 | 1124,297 | 200,626,1696,434 |
| 1920x1080, 1 game | 200,80,1696,719 | 1042x586 | 1281,297 | 200,815,1696,221 |

Catálogo: cover 298x168 / 413x232 / 480x270 at the three sizes, Descargar at y=298 under the
title, grid from y=405/490/541. Descargas: actions panel 320 px wide at the top right, Agregar a
biblioteca at y=227. Fonts: body 16 px, secondary 14-15 px, card title 16, card meta 14, badge
13 (test-enforced floor 13 px).

## Previews (not committed)

Rendered offscreen from fixture records (`fixture.json`, `"fixture": true`, synthetic images
labelled FIXTURE; the only real image is the local Satisfactory `Splash.bmp`, read only):

- `/home/lino/.hermes/cache/scratch/gamedock-visual-ui/preview-final/library-single-1100x740.png`
- `/home/lino/.hermes/cache/scratch/gamedock-visual-ui/preview-final/library-many-1100x740.png`
- `/home/lino/.hermes/cache/scratch/gamedock-visual-ui/preview-final/catalog-1100x740.png`
- `/home/lino/.hermes/cache/scratch/gamedock-visual-ui/preview-final/downloads-1100x740.png`
- the same four scenes at `-1440x900.png` and `-1920x1080.png` in that folder
- geometry: `/home/lino/.hermes/cache/scratch/gamedock-visual-ui/preview-final/geometry.json`

Command: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python
docs/visual-ui-preview.py --output "$TMPDIR/preview-final" --cover <local splash>`.

## Tests

- UI gate: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest
  tests/test_ui.py tests/test_catalog_ui.py tests/test_art_fit.py tests/test_visual_ui.py -q`:
  72 passed (3 consecutive runs green).
- Full suite: 328 passed in 95 s (offscreen).
- Ruff on `src/gamedock/ui`, the four UI test files and the preview script: clean.
- New `tests/test_visual_ui.py` (28 tests): control bounds without overlap at 1100x740,
  1440x900 and 1920x1080 for Biblioteca, Catálogo and Descargas; font floors; wide-logo
  contain-fit in strip and card; long titles; arrow/End keyboard navigation; single-game feature;
  no artwork before Catálogo; visible-only batches (peak <= 8, <= 2 in flight, off the GUI
  thread, quiet after settling); selected cover, gallery and description; image failure keeps
  mirrors and Descargar; stale gallery and stale search art ignored; old fakes without
  `artwork` keep placeholders; downloaded/cancelled/failed rows with bytes and fractions; live
  bar and badge; photo work never blocks Cancelar or extraction retry; close within 2 s with
  images in flight.
- `tests/test_catalog_ui.py`: three tests now open Descargas (footer button, nav or
  `show_downloads()`) before using the transfer controls; every functional assertion is kept.

## Limits

- Built and tested against a fake of the frozen `artwork()` API; the real media backend is not
  integrated in this tree. Parent integration and live artwork remain parent-owned.
- Offscreen only: native platform-plugin startup, real fonts on the desktop and HiDPI scaling
  are not verified here.
- At 1100 px the secondary library actions are icon-only (accessible names and tooltips kept).
- The badge counts transfers, extractions and registrations started in this session; a job left
  `downloading` by an earlier session shows in the list but not in the badge.
- The library strip loads the game's local cover on the GUI thread, as before, cached per size.
