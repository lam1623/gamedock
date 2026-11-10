# Install child handoff (issue #5, branch feat/5-one-click-install)

Status: milestone 1 of 4 done.

## What works

- `src/gamedock/exe_detect.py`: `rank_executables(root, title="")` and `pick(candidates)`.
  Bounded walk (`MAX_ENTRIES` 50 000, `MAX_DEPTH` 12, `MAX_CANDIDATES` 400), never follows or lists
  symlinks; only real programs count (`.exe` with an `MZ` header, ELF with the execute bit, no `.so`).
  A single wrapper folder (typical archive layout) counts as the root (`effective_root`).
  Scores: Unreal root bootstrap 0.95, Unity player beside `<name>_Data` 0.9, Unreal
  `*-Win64-Shipping.exe` 0.75, other `Binaries/` exe 0.6, plain exe 0.6 minus 0.05 per depth level
  (floor 0.4), tools/servers 0.2, launchers/config tools 0.25, helpers 0.05, crash reporters and
  installers 0.03, uninstallers and anti-cheat setups 0.02, redistributables 0.01. Title match
  +0.2 (normalised, version/edition suffix cut), partial match +0.1. `pick` needs the best at
  `THRESHOLD` 0.5 or more and a lead of `MARGIN` 0.15, else `None` (the pipeline asks).
  Reasons are short Spanish phrases.

## How it was verified

- `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_exe_detect.py -q -p no:cacheprovider`
  35 passed. RED commit first (collection error: module missing).

## Not verified

- Ranking against real game trees (only fixture trees; no real game is touched by rule).

## Decisions

- Name-based tool detection is a heuristic: a game literally named like a tool (for example
  "Observer", which contains "server") scores low and the pipeline asks the user instead of guessing.

## Requests for the parent

- None yet.
