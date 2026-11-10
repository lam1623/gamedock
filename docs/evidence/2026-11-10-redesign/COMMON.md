# Rules shared by every child of the GameDock redesign (2026-11-10)

Read `docs/redesign-contract.md` first: it holds the owner's request, the APIs, the visual identity and the file
ownership table. This file holds how to work. Your own brief (beside this file) holds your milestones.

## The product and the owner

GameDock is Lino's native Linux game library (PySide6/Qt Widgets): local games with isolated Proton prefixes,
a catalog of public game pages with in-app downloads, desktop shortcuts. He speaks Spanish; the app is Spanish
first with English parity. Code, comments, docs and commit messages are English. He judges by what he sees and
what he can click, not by test counts. He is playing Satisfactory through GameDock right now: never disturb that
session.

## Environment

- Your worktree is your only writable tree. Never edit `/home/lino/AI/personal/games/apps/gamedock` (the installed
  editable app, in use), another child's worktree, `/home/lino/.local/share/gamedock`,
  `/home/lino/AI/personal/games/reference/` or `/home/lino/AI/personal/games/.tmp/satisfactory-linux/`.
- Python: `/home/lino/.venv/bin/python`. The venv has GameDock installed in editable mode from the MAIN checkout,
  so always run with `PYTHONPATH=src` from your worktree, and check once that
  `PYTHONPATH=src /home/lino/.venv/bin/python -c 'import gamedock; print(gamedock.__file__)'` prints your worktree.
- Qt always offscreen: `QT_QPA_PLATFORM=offscreen`. No window may ever open on his monitors.
- Temporary files: `/home/lino/AI/personal/games/.tmp/gamedock-redesign/<child>/` (create it); never `/tmp`.
- No new runtime dependency in `pyproject.toml` (the parent owns it); ask in your handoff if one is unavoidable.

## Tests

- Scoped (your files, run often):
  `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest <test files> -q -p no:cacheprovider`
- Full suite (before each milestone commit that touches shared behaviour, and before your final report), always
  through the queue so only one suite runs on the machine at a time:
  `bash docs/evidence/2026-11-10-redesign/run-gate.sh <child> "$PWD"` (whole `tests/`, about 160 s, niced).
  Extra pytest arguments after the worktree path narrow it.
- Baseline on the base commit: every test passes (the number is in the base commit message). A failure on your
  branch is yours unless you show it fails on the base too (run the same test in a detached worktree of the base).
- Lint: `/home/lino/.venv/bin/ruff check src scripts tests` must stay clean.
- No network in unit tests: local servers (`http.server` on 127.0.0.1, port from your brief) or seams.
- No real game, installer, Wine, Proton, Steam or Flatpak process in tests or probes. Runner calls go through seams.

## Git

- Commit after every milestone, the first one within about 15 minutes of starting (even a RED test commit), so a
  cut run still leaves measurable work. TDD where it fits: RED test commit, then GREEN.
- Stage explicit paths only (`git add <paths>`), never `git add -A` or `.`; check `git diff --cached --name-only`
  before each commit: every path must be in your ownership row.
- Never push, merge, rebase, amend, reword, stash or `git checkout --` other people's files. The parent integrates.
- Message: conventional commits, English, subject under 70 chars, body says what and why, footer
  `Refs #<issue>` (never `Fixes`/`Closes`), then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  Write the message to a file and `git commit -F <file>` when it contains `&` or quotes.

## Handoff and report

- Keep `docs/redesign-<child>-handoff.md` current after each milestone: what works, how it was verified (commands
  and counts), what is not verified, decisions you took, and exact requests for the parent (contract corrections,
  fake additions, files you need changed but do not own).
- Write `docs/evidence/2026-11-10-redesign/<child>-result.json` at the end:
  `{"child": str, "branch": str, "head": str, "tests": {"scoped": {"passed": int, "failed": int},
  "full": {"passed": int, "failed": int}}, "ruff": "ok" | str, "unverified": [str], "requests": [str]}`.
- Your final answer: branch, commit list (sha and subject), the measured counts, what is unverified, requests.

## Safety

- Stop only processes you started (by exact PID). No `pkill -f`.
- Nothing downloaded or extracted runs without a user click; installers are never treated as installed games;
  no DRM is patched or emulated; bounded, cancellable, public-only network work (reuse `catalog_http`).
- Keep CPU modest while he plays: one full suite at a time (the queue does this), no stress loops.
