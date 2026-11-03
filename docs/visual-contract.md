# Visual library and in-app downloads contract

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/4

## Product and design

Deliver the installed native PySide6/Qt Widgets GameDock, not HTML/Electron or a static prototype. Spanish first, English parity. Evolve the existing ink `#111315`, surface `#181b1e`, raised `#20242a`, line `#30353c`, text `#ebe8e2`, dim `#aaa59c`, gold `#d9a441` identity. Use a proper sidebar with recognizable vector icons, a game-art grid, prominent landscape detail art, concise metadata, and clearly separated download history. Body >=16px, secondary >=13px, meaningful icons >=16px. No gradients, glows, emoji icons, invented ratings or fake download/playable states. Keep complete wide logos visible with contain-fit.

At 1100x740, 1440x900 and 1920x1080, primary actions must be visible, labels legible, and details/actions must not overlap. Use collapsible detail/scrolling where needed, not tiny text. The current UI has a 340px minimum text list and 220x330 portrait slot for landscape Splash.bmp; the catalog has zero image widgets. Source calls are synchronous and must stay in owned cancellable workers, never paint/selection callbacks.

Library, catalog and downloads must feel like one product. Preserve all existing library actions and widgets' object names/API attributes where tests depend on them. The `game_list`, `result_list` and `job_list` may use delegates and IconMode while staying QListWidget-compatible. Preserve accessible `toggled` navigation and the separate library `pages`/outer `views` stacks. Add an obvious Descargas navigation entry or prominent tab, with the same CatalogPanel owning operations even while views change. A download failure or missing art must not break the library or hide retry controls. No automatic game/installer execution.

## Frozen additive media interface

Existing Entry and Job keys and service methods remain supported. Extend every real Entry with defaults:
- `description: str` (plain text, bounded summary, no remote HTML execution)
- `image_urls: list[str]` (cover first, max four actual article image URLs)
- `cover_path: str` (validated owned cached raster image, or empty)
- `screenshot_paths: list[str]` (owned cached raster paths, max three)

`details(entry_id, cancel=None)` now also discovers image URLs and short description from the selected article/og:image. It must not download images as a side effect. Keep its existing title/link behavior and `_parse_article` compatibility.

`CatalogService.artwork(entry_id: str, *, screenshots: bool = False, cancel=None) -> Entry` loads details only if needed, then caches a cover; with screenshots=True also fetches max three additional images. It returns a refreshed Entry. Cached successful artwork is reused without network. Missing art returns empty paths; a failed image cannot discard existing title/mirrors. Refuse private targets/redirects using existing `catalog_http`, cap remote image bytes (4 MiB) and decoded size (16 million pixels), accept only real raster formats, not SVG/HTML. Validate before decoding at full resolution, store bounded raster output in owned catalog cache files, do not follow symlink cache targets. No new dependencies or security bypass toggles. Images are untrusted data, never executable assets.

UI integration is capability-detected with callable(getattr(catalog, 'artwork', None)) so old fakes still work. Fetch only a bounded visible batch (at most eight entries, at most two concurrent artwork operations), and selected gallery on demand. Do not crawl all indexed articles. Ignore stale callbacks by entry id; cancel on close and when the associated view work is obsolete. Image failures retain intentional placeholders and source state. Jobs remain independently responsive and cancelable. No remote-image calls at application startup before Catalog is opened.

## Ownership

- Parent: this contract, README, pyproject version/package manifest if needed, CLI/install, docs/evidence and tests/test_visual_integration.py. Parent integrates and publishes; only parent changes issue/MR state.
- UI owner: src/gamedock/ui/**, optional owned SVG icons with provenance under src/gamedock/assets/, tests/test_ui.py, test_catalog_ui.py, test_art_fit.py, NEW tests/test_visual_ui.py, docs/visual-ui-handoff.md. May adjust those tests for intentional layout, but preserve assertions on actual functionality and complete old coverage. No catalog.py/store/http/downloads/archives/service edits.
- Media owner: src/gamedock/catalog.py, catalog_store.py, NEW catalog_media.py, tests/test_catalog.py only for additive keys, NEW tests/test_catalog_media.py, docs/visual-media-handoff.md. No UI/core runner/CLI/install/dependency changes.

TDD RED then GREEN commits with explicit file staging and Co-Authored-By. No push/merge/rebase/amend from children. No modifications to user library or Satisfactory files/prefix/saves. Stop only owned processes. No test windows on user's monitors. Use QT_QPA_PLATFORM=offscreen, shared /home/lino/.venv/bin/python, inherited TMPDIR under Hermes scratch. Baseline collected: 300 tests; full current baseline execution is parent-owned.

## Gates

UI: /home/lino/.venv/bin/python -m pytest tests/test_ui.py tests/test_catalog_ui.py tests/test_art_fit.py tests/test_visual_ui.py -q (QT_QPA_PLATFORM=offscreen PYTHONPATH=src). Media: same invocation for tests/test_catalog.py tests/test_catalog_media.py. Ruff check owned files. Do not use network in unit tests. Add explicit regressions for stale art, close cancellation, complete image fit, real download action and geometry at the three sizes. Parent runs full suite/coverage and real-service download/extract/register fixtures; live source metadata/artwork separately; then native installed entrypoint, fresh captures and primary control. Passing offscreen tests is not proof of native plugin startup. First checkpoint and an actual rendered preview within 15 minutes; prioritize a working visual shell, not a long design report.
