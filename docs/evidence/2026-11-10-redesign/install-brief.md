# Brief: install child (one-click install pipeline)

Issue #5. Footer `Refs #5`. Branch `feat/5-one-click-install`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-5-one-click-install`. Read `docs/redesign-contract.md`
("Install pipeline") and `docs/evidence/2026-11-10-redesign/COMMON.md` first. Your files are the "install" row of
the ownership table. Local test server port: 18742. Child name for the gate: `install`.

## Owner's words

"que la interfaz permita instalar todo de forma automatica o dando click": one Instalar click carries a catalog
game to "ready to play" (auto mode), or each stage waits for a click (steps mode).

## Measured facts

- Today's chain exists piecewise and works (#1-#3, reviewed): `CatalogService.details(entry_id)` reads a page's
  mirror links; `download(entry_id, link_url, progress, cancel)` creates a job and transfers into
  `<data>/catalog/jobs/<job>/`; `extract(job_id, progress, cancel)` validates and expands into an owned staging dir
  and lists executables; `register(job_id, exe, library)` adds a library record. `archives.is_installer` and
  `find_executables` exist. Build on these legacy entry-level calls: the grouped calls (`get_game` etc.) are being
  written in parallel by the meta child; use `get_game(key)` only when it does not raise `NotImplementedError`
  (title, cover, label), else `get_entry(entry_id)`.
- Preparation: `GameService.prepare_game(game_id)` creates the prefix and installs VC++ x64 when the game ships
  `vc_redist.x64.exe` at a known path (`runner.find_redist`); it returns checks; a check may carry `action`.
- Proton commands: `runner.build_redist_command` shows how a Windows tool runs inside a record's prefix through the
  Steam Flatpak Proton chain (`runner._wrap_proton`, `runner._proton_env`, `runner.session_env`,
  `runtimes.discover`/`pick`). Reuse those helpers by import; do not edit `runner.py` or `service.py`.
- No real Proton/Wine/installer runs are allowed in tests or probes (the owner is playing): every runner call goes
  through an injectable seam (`InstallService(..., runner=...)`).

## Milestones (priority order, commit after each)

1. **Executable detection** (`exe_detect.py`, `tests/test_exe_detect.py`). `rank_executables(root, title="") ->
   [{"path", "score", "reason"}]` plus `pick(candidates) -> path | None` (None when ambiguous: top score below a
   threshold or within a margin of the second). Fixture trees for: Unreal (root bootstrap `Game.exe` with an
   `Engine/` sibling and `Game/Binaries/Win64/Game-Win64-Shipping.exe`: prefer the root bootstrap), Unity (`Game.exe`,
   `UnityCrashHandler64.exe`, `Game_Data/`), launchers and config tools, installers (`setup.exe`, `unins000.exe`),
   redistributables (vcredist, DXSETUP, dotNetFx), anti-cheat setups, crash reporters, a title match. Reasons are
   short Spanish phrases the UI can show.
2. **Installers and redistributables** (`installers.py`, `tests/test_installers.py`; additive helpers in
   `archives.py` only if needed). `classify(path) -> "inno" | "nsis" | "msi" | "unknown"` from file signatures;
   `silent_args(kind, target_win_path) -> list | None` (Inno: `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR=...`;
   NSIS: `/S` and `/D=...` last and unquoted; MSI through `msiexec /i ... /qn TARGETDIR=...`; unknown: None =
   interactive window). A command builder that runs any Windows exe with args inside a given prefix through the same
   chain as `build_redist_command` (returns a `runner.Command`). Redistributables found in the game tree
   (`_CommonRedist`, `Redist`, `redist`, `DirectX`): VC++ 2015+ `/install /quiet /norestart`, VC++ 2005-2013
   `/q /norestart`, DirectX `DXSETUP.exe /silent`; skip .NET (Proton ships Wine Mono).
3. **The pipeline** (`install_pipeline.py`, `tests/test_install_pipeline.py`). `InstallService` exactly as the
   contract says: stages, `auto` and `steps` modes (`mode=None` reads the `auto_install` setting through
   `gamedock.settings.Settings(data_dir)`), cancellation at every stage, progress snapshots (every stage change, at
   most every 250 ms during transfers, with speed and ETA), persistence in its own SQLite file
   `<data_dir>/catalog/installs.sqlite3` so records survive a restart (a record found mid-stage after a restart
   becomes `failed` with a "interrumpido" message and resumes from that stage), `resume` from a failed, cancelled or
   waiting stage without downloading again while the archive exists, `dismiss` (never deletes files).
   - Layout per install: `<data_dir>/installs/<install_id>/{game,prefix,userdata,logs}`; an installer installs into
     `game/` (its Windows path through Proton's `Z:`), a portable archive keeps its extracted tree in place.
   - Register with `GameService.add_game`: name, exe, prefix_path, userdata_path, `writable_game_dir=True` (GameDock
     owns this copy), cover/hero/logo paths and `art_appid` when the catalog page has them, `source_key`,
     `source_entry_id`, `source_url`, `installed_label`, `installed_at`, `install_dir`, `installed_by="gamedock"`.
   - Prepare: run the shipped redistributables in the record's prefix, then `GameService.prepare_game`; a failed
     check fails the stage with its detail as `error` and copies its `action` into the record.
   - Shortcut: `GameService.create_desktop(game_id)` when `shortcut` (default: `create_shortcut` setting).
   - An ambiguous executable stops at `waiting_for="choice"` in both modes; an installer without a silent mode stops
     at `waiting_for="installer_window"` while its window is open and continues when it exits.
   - `update_game_id`: install the newer release into a new root, switch the record's exe/working_dir/install_dir/
     installed_label/source fields, keep prefix/userdata, keep the old root as `previous_install_dir`.
   - `start_local(path)`: an archive goes through extraction, an installer through the installer stage, a bare exe
     straight to registration.
   Tests: a 127.0.0.1 HTTP server serving (a) a ZIP of a portable game tree and (b) a ZIP holding a fake Inno
   installer; a fake runner that "installs" the tree into the target dir when called with the silent args; a fake
   GameService or the real one with `prepare_game` stubbed. Cover: auto to ready, steps mode waits at each stage,
   ambiguous choice, cancellation mid-download, restart in the middle then resume without re-download, failure with
   action, update mode keeps prefix/userdata.
4. **Hardening review of your own diff** against the #2/#3 invariants (no execution before the click, owned paths,
   bounded work, cancellation), with any fix as its own commit.

Finish: full suite through the gate, ruff, handoff `docs/redesign-install-handoff.md`, result
`docs/evidence/2026-11-10-redesign/install-result.json`.
