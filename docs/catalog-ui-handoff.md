# Catalog UI handoff

Branch `feat/1-catalog-ui`, base `189ab4d`. Refs #1. Contract: `docs/catalog-contract.md`.

## Commits

| SHA | Stage | Evidence |
|---|---|---|
| `4cb5b43` | RED | `tests/test_catalog_ui.py` collected and failed with `ImportError: cannot import name 'catalog' from 'gamedock.ui'` |
| `04fc32e` | GREEN | catalog UI 20 passed; exact UI command 44 passed; full suite 153 passed (133 baseline + 20); Ruff clean |
| this commit | docs | this handoff |

## Files (owned only)

- NEW `src/gamedock/ui/catalog.py`: `CatalogPanel`, `_Operation` (QThread), `CATALOG_STYLE`.
- NEW `src/gamedock/ui/catalog_strings.py`: complete es/en tables and `CatalogText` (numbers, byte sizes).
- `src/gamedock/ui/window.py`: navigation, outer stack, lazy catalog, `game_added` handling, close path.
- NEW `tests/test_catalog_ui.py`, this file.

Core strings, styles, dialogs, workers, `ui/__init__.py`, backend, CLI and `pyproject.toml` are untouched. The `art.load_cover` contain-fit regression (`tests/test_art_fit.py`) passes.

## Interface as built

- `CatalogPanel(catalog_service, library_service, language='es', parent=None)`, `game_added = Signal(str)`, `is_busy() -> bool`, `cancel_all() -> None`. Extra: `idle = Signal()` fires when the last owned thread has finished (MainWindow uses it to finish a deferred close).
- Calls exactly the frozen methods: `stats()`, `sync_index(progress, cancel)`, `search(query, 80, offset)`, `details(entry_id)`, `download(entry_id, link_url, progress, cancel)`, `list_jobs()`, `extract(job_id, progress, cancel)`, `register(job_id, exe, library_service)`. `get_entry`/`get_job` are not needed by the UI.
- All object names in the contract exist, plus `catalogMessage`, `catalogTitleLabel`, `catalogSourceLabel`, `catalogDetailState`, `catalogRetryButton`, `catalogEmptyLabel`, `downloadInstallerNotice`, `downloadEmptyLabel`, `catalogUnavailableLabel`, `catalogPage`, `mainViews`.
- `MainWindow.catalog_service_factory` (default: lazy `from gamedock.catalog import CatalogService; CatalogService(service.data_dir)`) runs only when Catálogo is first opened. Failure (backend missing, no `data_dir`) shows `Catálogo no disponible: ...` in place and is retried on the next click. Tests inject a fake; no unit test writes real app state.

## Behavior

- Library stays the initial view. `libraryNavButton` / `catalogNavButton` switch a NEW outer `views` stack; the existing `pages` stack still only switches populated/empty library, so `reload()` and status polling never leave Catálogo. Library count, search, platform filter and Añadir juego are hidden in Catálogo; Ctrl+F focuses the visible search. Only one search field is visible at a time.
- Status line: `repack-games.com · {indexed} páginas · Índice completo|parcial|Sin escanear`, or `{matched} de {indexed}` while searching, or `Escaneando {done} de {total}` during a scan. All numbers come from `stats()`/`search()`/progress; nothing is hardcoded (no 96).
- Rows show the label plus `Sin verificar` until details load, then the real h1 and `Verificado`. No remote images.
- Selecting a row starts `details()`; a sequence number plus selected id drop late results for an older selection (the older result still refreshes its own row text). Errors show one line and a Reintentar button.
- Mirrors: `Descargar` only for `automatic` links and not while the same entry/link is already transferring; `Abrir enlace` only for manual links, http(s) only, on explicit click via `QDesktopServices`.
- Escanear becomes Detener while scanning; pressing it sets the cancel Event. Source errors are reported as `Sitemaps con error: N. first`. After a scan, stats and search reload.
- Descargas: live rows for running transfers (real bytes from progress, `Iniciando` before the first callback, `Cancelando` after cancel), then persisted jobs from `list_jobs()` with their actual status, bytes, error and SHA256 tooltip. A persisted `downloading` job that matches a live transfer is not duplicated; a stale one without an owned thread has Cancelar disabled. Cancelar works for the selected row's download or extraction regardless of other busy work. Extraer only for `downloaded`; the executable combo lists real `executables` (relative to `extracted_dir`); names matching setup/install show `Es un instalador, no el juego.` (detail in tooltip, never "compatible"). Agregar a biblioteca calls `register` off-thread, emits `game_added(id)`; MainWindow clears library filters, reloads, selects that game and returns to Biblioteca. Nothing is prepared or run.
- Threads: one `QThread` per operation, parented to the panel, signals only (queued into GUI-thread slots); removed from the registry on `finished`, then joined and `deleteLater`. `closeEvent` calls `cancel_all()` (sets every Event, starts nothing new) and ignores the close until `idle`; the window stays responsive. Existing core `TaskRunner` and detached game workers are unchanged.

## Remaining real constraints for the parent

- Not exercised against the real `CatalogService`: it was not committed in any sibling branch when this was built. Parent integration must prove UI to real backend to download to register.
- Cancellation is cooperative. `details`, `search`, `stats`, `list_jobs` and `register` take no cancel Event, so a hung network `details()` keeps the window open (responsive, showing `Cancelando operaciones del catálogo`) until the backend's own timeout returns. The UI never destroys a running QThread.
- The download job id is only known when `download()` returns, so the live row is keyed by the operation; on return it is replaced by the persisted job. If the backend returns a cancelled/failed Job instead of raising, the UI shows that status; if it raises, the message is shown and jobs are re-read.
- Installer detection in the UI is a filename heuristic for the notice only; the backend's displayed name/notice remains authoritative.
- Help dialog (core `dialogs.py`) was not extended; catalog limits live in tooltips. Adding a Catálogo Help section would need a core strings/dialogs edit owned elsewhere.
- Visual check: offscreen grab at 1280x800 of library and catalog with fake data looked consistent (dark neutral, gold primary, no overflow). Native X11/Wayland review on the PC is still the parent's gate.

## Commands

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_catalog_ui.py tests/test_ui.py tests/test_art_fit.py -q   # 44 passed
QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest -q   # 153 passed
/home/lino/.venv/bin/ruff check src/gamedock/ui/catalog.py src/gamedock/ui/catalog_strings.py src/gamedock/ui/window.py tests/test_catalog_ui.py   # All checks passed
```
