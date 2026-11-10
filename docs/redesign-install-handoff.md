# Install child handoff (issue #5, branch feat/5-one-click-install)

Status: milestones 1, 2 and 3 of 4 done.

## What works

- `src/gamedock/install_pipeline.py`: `InstallService` with the contract's exact signatures
  (`tests/test_redesign_contract.py` still compares them with `FakeInstalls`).
  - Kinds: `catalog` (resolving, downloading, extracting, [installing], detecting, registering,
    preparing, [shortcut]), local `archive` (from extracting), local `installer` (from installing),
    bare local `exe` (from registering). Stages that do not apply are skipped, also in steps mode.
  - `auto` runs every stage after one click; `steps` runs the clicked stage and stops at
    `waiting`/`next_stage` before the next one (same as `FakeInstalls`: the Instalar click runs the
    first stage). `mode=None` reads `auto_install` through `Settings(data_dir)` (or the injected
    `settings`, a `Settings`-like object or a dict); `shortcut=None` reads `create_shortcut`.
  - Resolving: loads the page details when needed, uses `link_url` only when it is one of the page's
    links and not manual, else the grouped page's `recommended_link`, else the first automatic link;
    a page with only manual links fails with a Spanish reason. Title, label, cover, hero, logo and
    `art_appid` come from `catalog.get_game(key)` when the meta API answers, else from the entry
    (title cleaned of "Free Download", label from a `v1.2.3` pattern).
  - Downloading: `catalog.download` with throttled snapshots (`EMIT_INTERVAL` 0.25 s; SQLite writes
    every `PERSIST_INTERVAL` 1 s), speed over a 3 s window and ETA.
  - Extracting: `catalog.extract` (local archives: `archives.extract_archive` into
    `installs/<id>/extracted`, adopting a published tree after a crash). Then `installers.find_installer`:
    an installer with a known signature, or a setup-named exe when no game executable clearly wins,
    sends the record through `installing`.
  - Installing: into `installs/<id>/game` (Windows path `Z:\...`) with the kind's silent switches; an
    installer without a silent mode sets `stage=waiting`, `waiting_for=installer_window` while its
    process runs and continues when it exits; its game is then looked for in the target, else in new
    program folders it created inside the prefix (`pfx/drive_c/Program Files*`, `Games`, `GOG Games`).
    A non-zero exit fails with the code and the log path.
  - Detecting: `exe_detect` over the roots; no clear winner stops at `waiting_for=choice` in both modes
    with up to 10 candidates; `resume(choice=...)` accepts only an offered path.
  - Registering: `GameService.add_game` with name, exe, prefix/userdata under `installs/<id>/`,
    `writable_game_dir=True` for GameDock-owned trees, art when the files exist, `source_*`,
    `installed_label`, `installed_at`, `install_dir`, `installed_by="gamedock"`. A resumed registration
    reuses the record it already added. `update_game_id`: switches exe, working_dir, install_dir,
    installed_label, source fields, keeps prefix and userdata, records the old root as
    `previous_install_dir` (never deleted), refused while the game runs.
  - Preparing: shipped redistributables in the record's prefix (the VC++ that `prepare_game` already
    installs is skipped), then `GameService.prepare_game`; a failed check fails the stage with its
    detail as `error` and its `action` copied. A failed setup tool whose log holds a sandbox line
    (`bwrap:`, "Transport endpoint is not connected") reads "El sandbox de Flatpak no pudo iniciar:
    <line>" with `action="repair_sandbox"`.
  - Shortcut: `GameService.create_desktop(game_id)`.
  - Persistence: `<data_dir>/catalog/installs.sqlite3` (public record, private state, owner PID plus
    start time). A record found mid-stage (or in an installer window) whose owner is gone becomes
    `failed` with "Interrumpido: GameDock se cerró durante «...»" and resumes from that stage; a
    waiting record survives a restart untouched. A finished download is reused while its archive
    exists, a missing one is fetched again. `dismiss` forgets only the row, never files.
  - Layout: `<data_dir>/installs/<install_id>/{game,prefix,userdata,logs}` (plus `extracted` for a
    local archive and `cache`/`tmp` that Proton's state dir uses).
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
- `tests/test_install_pipeline.py`: 22 passed (RED commit first: 22 failed on the stubs). A real
  `ThreadingHTTPServer` on 127.0.0.1:18742 (any free port if busy) serves pages and ZIPs through the
  real `CatalogService` (details, download, extract); the runner seam is a fake that writes files; a
  real `GameService` with `prepare_game`/`create_desktop` stubbed. Covers auto to ready, steps mode,
  ambiguous choice, cancel mid-download (throttled snapshots, speed/ETA), a crash mid-stage then a
  restart and resume without a second download, a failed check with its action, sandbox wording,
  silent and windowed installers, installer failure, update mode (prefix, userdata, a save file and
  the old root kept), running-game refusal, local archive/installer/exe, dismiss, persistence.
- Full suite through the gate after milestone 3: `bash docs/evidence/2026-11-10-redesign/run-gate.sh install "$PWD"`
  461 passed (382 on the base plus 79 new), 0 failed, 162 s. `ruff check src scripts tests` clean.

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
- A portable catalog archive keeps its extracted tree in place (`catalog/jobs/<job>/extracted/...`,
  the brief's wording): no copy and no move, so the catalog job stays consistent and a resume can
  reuse it. `install_dir` points there. Moving it under `installs/<id>/game` would need a catalog
  change (the job row would keep a stale `extracted_dir`); ask if the parent prefers that.
- A bare local exe is registered in place, read-only (`writable_game_dir=False`, `install_dir=""`,
  `installed_by=""`): GameDock does not own its folder. A local installer outside the data dir is
  mounted read-only for its run; everything it installs lands in GameDock's `game/`.
- The installer's process runs with the install folder `installs/<id>` as Proton's state dir, so
  `game/`, `prefix/`, `userdata/` and `logs/` are all writable for it and nothing else is.
- Steps mode skips stages that do not apply (no click for a stage that would do nothing).
- `progress` in a snapshot is the current stage's fraction (as in `FakeInstalls`), not the overall.

## Requests for the parent

- None yet.
