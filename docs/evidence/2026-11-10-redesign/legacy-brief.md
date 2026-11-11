# Brief: #9 remove the legacy page-level catalog panel

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/9 (acceptance list there; read it first).
Owner's standing rule: «limpiar tras migraciones» (clean up after migrations). No user-visible change.

Read `docs/evidence/2026-11-10-redesign/COMMON.md` for the environment, tests, git, handoff and safety rules.
Out of date there: the baseline is now **main `2aa032c`, full suite 883 passed** (gate `gdgate-parent-rec-175502`
on `71c317c`; docs-only since), and the ownership table is replaced by the one below. Use
`run-gate.sh legacy "$PWD"` for full suites. The suite is offline (`tests/conftest.py` refuses every non-loopback
lookup and connection): local servers on 127.0.0.1 or seams only.
Branch `chore/9-remove-legacy-catalog-panel`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/chore-9-remove-legacy-catalog-panel`.

## Measured facts (parent, on `2aa032c`)

- `src/gamedock/ui/catalog.py` (1,599 lines, `CatalogPanel`) is reached only from `ui/window.py` lines 733-738,
  the fallback for a catalog service without the grouped API (`search_games`). The real `CatalogService` has it, so
  in production the fallback is dead code.
- Tests that drive the old panel: `tests/test_catalog_ui.py` (20 tests, all through `CatalogPanel`),
  `tests/test_visual_ui.py` (`art_panel`, lines 416-446), `tests/test_catalog_review_regressions.py` line 431
  (`ROW_ROLE`) and the CAT-R3/R4 UI tests from line 506: `test_ui_retries_extraction_after_a_real_cancel_and_after_reopening`,
  `test_ui_retries_extraction_after_a_recoverable_failure`, `test_ui_never_offers_extraction_for_a_failed_download_without_an_archive`,
  `test_crash_after_publication_is_recovered_by_a_ui_retry_without_redownloading`. The CAT-R4 service-level tests
  (`test_a_replaced_published_tree_is_never_adopted` and the next two) do not use the panel: keep them as they are.
- The new path: the catalog workspace (`ui/catalog_games.py`) and Descargas (`ui/downloads_view.py`) drive
  `InstallService` (`install_pipeline.py`: `start`, `resume`, `list`, `get`, `dismiss`), which retries from the stage
  that failed without downloading again (#5).
- The UI child kept the old panel only because no workspace or Descargas test pinned those job-level invariants
  (`docs/redesign-ui-handoff.md`, "Legacy ui/catalog.py is KEPT").

## Work, in order (commit after each)

1. Inventory: list every invariant the old panel's tests pin (one line each: test name, what it pins) in
   `docs/redesign-legacy-handoff.md`, and next to each the existing test on the new path that already pins it, or
   "none". First commit within about 15 minutes.
2. For each "none" that still applies to the new path, write the test on the new path (workspace, Descargas,
   `InstallService`, real Qt where the old one used real Qt), at least: extraction retry after a real cancel and after
   reopening the app, retry after a recoverable failure, no extraction offered for a failed download without an
   archive, and recovery after a crash between publication and the durable ready state, each without downloading
   again. RED first where the new path lacks the behaviour; then the smallest fix. An invariant that only made sense
   for the old panel (its own widgets) is listed as dropped with the reason.
3. Remove `ui/catalog.py`, the fallback in `window.py` (a catalog without the grouped API is then an error shown in the
   catalog page, or not supported: keep it to the smallest change and say which), the old-panel-only tests and
   helpers, and any string or style used only by the old panel (`ui/catalog_strings.py` keys: grep each before
   removing). `git grep -n "ui.catalog import\|CatalogPanel\|ROW_ROLE"` must print nothing.
4. Full suite through the gate green, ruff clean, one real-data capture of the catalog at 1440x900 with the real
   services over copies of his data, to show nothing visible changed:
   `cd /home/lino/AI/personal/games/.tmp/gamedock-redesign && rm -rf legacy-1 && QT_QPA_PLATFORM=offscreen
   PYTHONPATH=<your worktree>/src /home/lino/.venv/bin/python realpreview.py --out legacy-1 --size 1440x900`
   (never installs or launches anything). Handoff and `docs/evidence/2026-11-10-redesign/legacy-result.json` committed.

## Ownership (anything else: ask in the handoff)

Delete: `src/gamedock/ui/catalog.py`, old-panel-only tests. Edit: `src/gamedock/ui/window.py` (the fallback only),
`src/gamedock/ui/catalog_strings.py` and `src/gamedock/ui/styles.py` (removals of old-panel-only keys),
`tests/test_catalog_ui.py`, `tests/test_visual_ui.py`, `tests/test_catalog_review_regressions.py` (the panel-driven
parts), new test files of your own, `src/gamedock/install_pipeline.py` and `src/gamedock/ui/downloads_view.py` only for a
fix a RED test proves, `docs/redesign-legacy-handoff.md`, `docs/evidence/2026-11-10-redesign/legacy-result.json`.

Smallest change that satisfies the issue: no new module, flag or setting without a failing test that needs it.
Final: report as COMMON.md says (commits, counts, the invariant table, what is unverified, requests).
