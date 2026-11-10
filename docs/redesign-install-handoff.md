# Install child handoff (issue #5, branch feat/5-one-click-install)

Status: milestones 1 and 2 of 4 done.

## What works

- `src/gamedock/installers.py`:
  - `classify(path)` reads signatures only (OLE magic = `msi`; `MZ` plus `Inno` at 0x30 or an Inno
    marker = `inno`; `NullsoftInst` = `nsis`), bounded to `SCAN_LIMIT` 16 MiB in 1 MiB chunks with
    overlap, so a marker across two chunks is still seen.
  - `silent_args(kind, target_win_path)`: Inno `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR=`,
    NSIS `/S /D=` (last, unquoted), MSI `/qn /norestart TARGETDIR=`, unknown `None` (window).
    `install_invocation(kind, installer, target)` adds `msiexec /i <msi>` for MSI.
    `win_path()` maps a host path to `Z:\...`.
  - `find_installer(tree)`: top-level MSI or setup-named MZ exe (wrapper folder skipped), a known
    signature first, then `setup.exe`; uninstallers, redistributables, anti-cheat and nested setups
    never count.
  - `find_redistributables(root)`: MZ files in `_CommonRedist`/`Redist`/`DirectX`/`vcredist` folders:
    VC++ 2015+ `/install /quiet /norestart`, VC++ 2005-2013 `/q /norestart` (year from the folder or
    name, `vc_redist.*` naming means 2015+), `DXSETUP.exe /silent`; .NET and the web DirectX setup are
    skipped; bounded (`MAX_REDISTS` 16), no symlinks.
  - `build_windows_command(game, runtime, exe, args, state_dir, ...)`: same chain and same read-only
    guard as `runner.build_redist_command` (imports `runner._wrap_proton`/`_check_readonly_paths`).
  - `run_setup(cmd, log_path, timeout, cancel, on_start)`: `runner.run_captured` in its own session on
    a helper thread; a cancel SIGKILLs exactly that session (checked by PID plus start time) and raises
    `Cancelled`; a cancel set before the call starts nothing.
  - `ProtonRunner`: the pipeline's default runner seam (`run_windows(game, exe, args, state_dir=,
    log_path=, cancel=, timeout=, on_start=)`), runtime discovery, flatpak path, env and executor all
    injectable.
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
- Same command on `tests/test_installers.py`: 22 passed (RED commit first). Process tests start only
  `/bin/sh` children; no Wine, Proton, Steam or installer runs.

## Not verified

- Ranking against real game trees (only fixture trees; no real game is touched by rule).
- Real installers under Proton: switches follow each vendor's documentation, never executed here.
  NSIS into a path with spaces falls back to the interactive window (by design, see decisions).

## Decisions

- Name-based tool detection is a heuristic: a game literally named like a tool (for example
  "Observer", which contains "server") scores low and the pipeline asks the user instead of guessing.
- NSIS reads `/D=` raw to the end of the command line, and Wine quotes an argument with spaces, so a
  target path with whitespace cannot be passed silently: `silent_args("nsis", ...)` returns `None` then
  and the installer opens its window.
- MSI is classified by the OLE signature alone (a game tree holds no other OLE files that matter).

## Requests for the parent

- None yet.
