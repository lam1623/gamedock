# New task: retain downloaded source artwork on library registration

Read in full. This is a follow-up to your completed media implementation, not a restart. Keep all existing media commits and handoff. Own only your previously approved media files; no UI/download transport/runner/dependency changes.

The parent integrated exact media code from f88182a (parent cherry-pick f70a1b5) and independently ran catalog + media tests: 49 passed. One additional parent integration test failed at the real API boundary:

`registered = catalog.register(job['id'], job['executables'][0], library)`
`assert registered['cover_path'] == entry['cover_path']`
Actual: registered cover_path is empty, source cover_path is a valid owned catalog/art/<id>/cover.png. This discards the real downloaded art when the user adds a game, so the new visual library falls back to a monogram.

Parent test (do NOT edit it): `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-visual-library/tests/test_visual_integration.py::test_registered_download_retains_its_source_cover_without_moving_originals`. It uses a controlled tiny HTTP article/image/ZIP and private data; never executes the .exe fixture. It also proves an unrelated existing game remains unchanged.

Reproduce this exact boundary in your tree, retain a RED checkpoint via an owned test if helpful, then make the smallest change so registration preserves already validated cached source cover art. Keep executable selection explicit and idempotency intact; do not fetch or execute anything during registration. No blanket update of existing user records. Run that exact parent test with `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest <absolute parent test path> -q`, then owned catalog/media/archive registration tests and Ruff. Commit explicit owned paths and add final measured results to docs/visual-media-handoff.md, rewriting stale limitations rather than appending contradictory claims. No push or merge.
