# GameDock backend handoff

Branch `feat/1-engine`. Contract: `docs/contract.md` (unchanged). No secret values appear here or in the code.

## Changed files (all new, backend-owned)

- `src/gamedock/errors.py`: `GameDockError` (re-exported from `gamedock.service`, as the contract requires).
- `src/gamedock/storage.py`: SQLite (`<data-dir>/gamedock.db`, WAL), one short-lived connection per operation, `BEGIN IMMEDIATE` on read-modify-write. Tables: `games` (JSON), `runs` (JSON; PID + start-time identity, state, exit code).
- `src/gamedock/runtimes.py`: Steam root and library discovery (Flatpak first, then native), minimal VDF parser, `require_tool_appid` resolved through `appmanifest_<id>.acf` to `installdir/_v2-entry-point`. Not hardcoded to sniper.
- `src/gamedock/runner.py`: stdlib only. Command construction, process identity (`/proc/PID/stat` field 22), redaction, bounded captured execution, VC++ exit classification, Unreal layout detection.
- `src/gamedock/desktop.py`: freedesktop Exec quoting, XDG Desktop dir from `user-dirs.dirs`, ownership-marked `gamedock-<id>.desktop`, chmod 0755, `gio` trust with read-back.
- `src/gamedock/service.py`: `GameService`.
- Tests: `tests/test_storage.py`, `test_runtimes.py`, `test_runner.py`, `test_desktop.py`, `test_service.py`.

## Contract deviations

None in the public API. Additions that the contract does not forbid:

- `GameService(data_dir=None, *, worker_argv=None)`: optional keyword. Default worker is `[sys.executable, "-m", "gamedock"]`; `launch_game` appends `--data-dir DIR _run ID`. Tests inject a stub because `cli.py` is owned by the parent.
- `GameService.storage` attribute (used by tests).
- Extra checks are named `exe`, `exec_permission`, `working_dir`, `userdata`, `runtime`, `prefix`, `vc_redist`.
- UMU backend is **not** implemented (contract: optional, only if installed). Backends returned are `flatpak` and `native`.

## Tests and counts

```
PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_service.py tests/test_storage.py tests/test_runtimes.py tests/test_runner.py tests/test_desktop.py -q
```
Result: **88 passed**. Branch coverage of backend modules measured with `coverage` (line): 93 percent total.

```
/home/lino/.venv/bin/ruff check src/gamedock --exclude ui --exclude cli.py tests/test_service.py tests/test_storage.py tests/test_runtimes.py tests/test_runner.py tests/test_desktop.py
```
Result: all checks passed.

Tests use isolated temp HOME/XDG/data dirs, a fake `flatpak` and `gio` on PATH (shell scripts that record argv), a fake Steam tree, and tiny shell scripts as native games. No real game, Steam or user state is touched. `desktop-file-validate` runs on files with spaces, `%`, and Unicode in the data dir.

## Commits (RED then GREEN)

| SHA | Purpose |
|---|---|
| f4898dd | RED: storage, desktop, runtimes (collection fails, modules missing) |
| 7af6d10 | GREEN: those three plus errors |
| 823bb9f | RED: runner |
| 70e8f30 | GREEN: runner |
| f13a53a | RED: service |
| 16683cd | GREEN: service (also the 8-bit exit-code tests, RED run before the fix: 6 failed) |
| 72fe9fa | Atomic storage read-modify-write |

The handoff doc itself is committed after these.

## Command construction (what the parent can expect)

Windows game, Flatpak Steam (verified against this machine's real manifests without launching the game):

```
flatpak run --filesystem=<install root>:ro|rw --filesystem=<prefix>:rw --filesystem=<userdata>:rw \
  --filesystem=<data-dir>/games/<id>:rw --cwd=<working_dir> --env=K=V ... \
  --command=$HOME/.local/share/Steam/steamapps/common/<runtime dir>/_v2-entry-point com.valvesoftware.Steam \
  --verb=waitforexitandrun -- $HOME/.local/share/Steam/steamapps/common/Proton - Experimental/proton \
  waitforexitandrun <exe> -UserDir=Z:<userdata>/ -abslog=Z:<data-dir>/games/<id>/logs/unreal.log -dx12 -fullscreen [args]
```

- Chain is the proven `_v2-entry-point` then `proton waitforexitandrun` then original exe. Host path `~/.var/app/com.valvesoftware.Steam/X` is translated to `$HOME/X` (the sandbox HOME is the real HOME; confirmed with a `--command=bash` probe, no game started).
- Env: `STEAM_COMPAT_{CLIENT_INSTALL_PATH,DATA_PATH,INSTALL_PATH,LIBRARY_PATHS}`, `PROTON_LOG_DIR`, `DXVK_LOG_PATH`, `XDG_CACHE_HOME`, `TMPDIR`, `PRESSURE_VESSEL_FILESYSTEMS_{RO,RW}`; `STEAM_COMPAT_APP_ID`, `SteamAppId`, `SteamGameId` only when `app_id` is set; NVIDIA PRIME offload vars only when `/proc/driver/nvidia/version` exists. Session variables (DISPLAY, WAYLAND_DISPLAY, XAUTHORITY, DBUS_SESSION_BUS_ADDRESS, XDG_RUNTIME_DIR) are borrowed from `systemctl --user show-environment` only when absent.
- Native Steam backend: same chain without `flatpak run`, env passed to the process. A runtime without `require_tool_appid` runs `proton waitforexitandrun` directly.
- Linux games: `argv=[exe, *args]`, `cwd=working_dir`, never chmodded; a missing execute bit is an error.
- Unreal flags only for `engine=unreal`; `-dx12/-dx11` only on Windows/Proton. Generic games get none. Everything is argv, no shell.
- Paths containing `:` are rejected for Flatpak (its `--filesystem` syntax cannot express them).
- Prepare runs `vc_redist.x64.exe /install /quiet /norestart /log Z:<logs>/vc-redist-install.log` through the same chain when found under `Engine/Extras/Redist[/en-us]` or `_CommonRedist/vcredist`.

## Behavior notes

- Exit statuses are 8 bits wide, so VC++ 1638 (newer already installed) arrives as 102. Classification reads the installer's own log (`Exit code: 0x666`) first and only falls back to the truncated status. Newer-installed is a passed check with its own message, not a failure.
- `prepared` means: directories exist, runtime resolved, VC++ step did not fail. It is never described as compatible or gameplay verified.
- `launch_game` spawns the worker with `start_new_session=True`, waits up to 3 s for the worker to record the game PID, then returns. Status is reconciled from disk: stale records (worker and game both dead by PID + start time) become `failed`. A recycled PID is not trusted.
- Run log: `<data-dir>/games/<id>/logs/run.log` (redacted, 5 MiB cap with a truncation marker); worker stdout/stderr: `worker.log`; prepare: `prepare.log`. `diagnose_game` returns the last 16 KiB, redacted.
- `remove_game` deletes the registration and only launchers carrying this game's `X-GameDock-Id` marker. It refuses while running. Executables, prefixes, userdata and logs stay.
- `create_desktop` refuses to overwrite a `gamedock-<id>.desktop` lacking its marker. `Exec` uses `sys.executable`, so the parent must run it from the installed shared interpreter (a worktree interpreter would be baked in).
- `import_satisfactory` reads `tools/play-satisfactory.sh` only to extract `STEAM_COMPAT_APP_ID` (falls back to 526870); it never executes it. Registers exe, existing compatdata and userdata, `Splash.bmp` cover if present, unreal/dx12/fullscreen, status `new`. Idempotent by exe path. Returns `None` if the executable is missing. Imported logs go under the GameDock data dir, not the wrapper's `.tmp` logs.
- Messages are Spanish; dynamic paths and system output are untouched.

## Unresolved limits

- No full launch of the real game was run (instruction: do not touch the running game). Verified instead: real runtime discovery, import, command construction, and that every path and the cwd are visible inside the Flatpak sandbox with correct ro/rw (probe via `--command=bash`). The parent integration must exercise a real launch.
- Real `gio set metadata::trusted` was not run on a real Desktop; only the fake-`gio` path and the no-`gio` warning are tested. The parent verifies GIO readback.
- Fast-exit launches (worker done within 3 s with code 0) return `status=running` with an explanatory message; follow with `game_status`.
- VC++ detection is by installer result only; no registry inspection of the prefix. Prepare re-runs the installer each time (it is idempotent) and refuses while the game is running.
- Libraries outside the Steam root are ignored for the Flatpak backend because they are not visible in the sandbox.
- `NVIDIA` offload env is applied whenever the NVIDIA driver is loaded, matching the proven wrapper; hybrid-GPU choice is not configurable.
