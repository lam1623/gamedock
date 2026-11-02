# GameDock v0.1 integration contract

## Product

A standalone native PySide6/Qt Widgets desktop app, Spanish first, for adding local Windows/Linux games, preparing Proton, launching games, reading diagnostics and generating trusted desktop launchers. This is the real product surface; no web server is required. The first usable view is the game library. Use compact dark neutral surfaces and one warm gold accent. Keep explanations in Help/tooltips, not paragraphs on the library screen.

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/1

## File ownership

- Parent: `pyproject.toml`, package `__init__.py`, `__main__.py`, `cli.py`, `docs/`, `scripts/`, install/release/evidence, integration tests.
- Backend worker: `src/gamedock/service.py`, `storage.py`, `runtimes.py`, `runner.py`, `desktop.py`, any other non-UI backend modules, `tests/test_service.py`, `test_storage.py`, `test_runtimes.py`, `test_runner.py`, `test_desktop.py`.
- UI worker: `src/gamedock/ui/` and `tests/test_ui.py` only. No backend, CLI or manifest edits.

Both workers branch from the committed contract. Do not edit another owner's files, change dependencies, push, merge, or amend/rebase commits. Commit explicit owned paths after RED and GREEN gates; return commit SHAs and HANDOFF report. Use `/home/lino/.venv/bin/python` and inherited TMPDIR, never create a project venv or use system `/tmp`. No game assets or personal state enter Git. Do not run, stop or alter the user's live game.

## Public backend API

The UI and CLI import `GameService` and `GameDockError` from `gamedock.service`. Use plain JSON-serializable dictionaries, not Qt objects. Service operations can run in worker threads. Open a fresh SQLite connection per operation; do not share one thread-bound connection with the UI worker.

`GameService(data_dir: Path | str | None = None)` resolves default `$XDG_DATA_HOME/gamedock` or `~/.local/share/gamedock`. It exposes `.data_dir: Path`.

Methods:

- `list_games() -> list[dict]`
- `get_game(game_id: str) -> dict`
- `add_game(values: dict) -> dict`
- `update_game(game_id: str, values: dict) -> dict`
- `remove_game(game_id: str) -> None`: removes only the registration, not executables, prefix or saves.
- `list_runtimes() -> list[dict]`: real installed runners, no fake placeholder runtime.
- `prepare_game(game_id: str) -> dict`: validate/configure isolated state, discover the matching runtime, run bundled VC++ x64 in the same prefix if present. Synchronous I/O is allowed here; the UI calls it in a worker thread.
- `launch_game(game_id: str) -> dict`: return promptly after starting a supervised detached CLI worker; record real process identity and run log. Never label a spawned process as gameplay verified.
- `game_status(game_id: str) -> dict`: reconcile live worker/process identity, exit status and stale records; do not trust PID existence without start-time/identity checks.
- `diagnose_game(game_id: str) -> dict`: returns checks and bounded/redacted log tail.
- `create_desktop(game_id: str, desktop: bool = True) -> dict`: generate stable game-ID app entry and optional Desktop copy. Validate and set executable/trust metadata. Do not silently overwrite another application's unrelated entry.
- `import_satisfactory(workspace: Path | str) -> dict | None`: idempotently register the already working local executable/prefix without moving or modifying them. This method may read `tools/play-satisfactory.sh` and actual files, but not execute arbitrary imported shell code. It does not claim fresh verification.

`GameDockError` has a human-readable message; the UI displays it in a compact error surface. UI translates static labels; dynamic paths and real system output remain original.

## Game dictionary

Required result keys:

```
id: stable UUID string
name: nonempty string
exe: absolute executable path
platform: windows | linux
working_dir: absolute path
args: list[str]
engine: unreal | generic
fullscreen: bool
renderer: auto | dx12 | dx11 | vulkan
runtime_id: selected installed runtime id or auto
app_id: decimal string or empty
prefix_path: absolute existing/desired private Wine prefix path
userdata_path: absolute private game userdata path
writable_game_dir: bool (default false)
cover_path: absolute local image path or empty
status: new | prepared | running | exited | failed
last_error: string, empty when none
```

`add_game` needs only `name` and `exe`; infer Windows from .exe and detect the Unreal layout. Other fields have explicit safe defaults. Edit accepts the above configuration fields but never a caller-supplied id/status/PID. For Unreal profiles default to fullscreen and dx12, redirect `-UserDir=` and `-abslog=` outside the game directory. Generic games do not receive Unreal flags. Linux executable permissions must be validated, not automatically broad-chmod user directories.

All path and command values remain argv entries. No `shell=True`, string command interpolation or arbitrary `eval`. Validate newline/NUL and path/identifier values before writing desktop files or logs. Test spaces, Unicode and literal `%` in paths with the freedesktop Exec escaping rules.

## Operation result dictionaries

Preparation: `{game_id, status: prepared|failed, message, checks: [{name, passed, detail}], log_path}`. Required components not found means actionable failure; existing newer VC++ runtimes must not be misclassified as a failed setup. Preparation alone is not gameplay verification.

Launch: `{game_id, status: running|failed, pid, log_path, message}`.

Status: `{game_id, status, pid: int|null, exit_code: int|null, log_path, message}`. Read process metadata from disk to work across UI restarts.

Diagnostics: `{game_id, checks: [{name, passed, detail}], log_tail: str, log_path: str}`. Redact credentials/tokens; return a bounded tail.

Desktop: `{paths: list[str], trusted: bool, warnings: list[str]}`. Missing `gio`/unsupported trust must be a warning, not a false claim. Desktop location is resolved from XDG user-dirs, never assumed to be `~/Desktop`.

Runtime: `{id, name, backend: flatpak|native|umu, proton_path, runtime_path, steam_root, available: bool}`. Prefer the proven installed Steam Flatpak runner. Read `require_tool_appid` from Proton's `toolmanifest.vdf` and locate that dependency via app manifests/libraries. Proton 11 requires runtime app 4183110, not hardcoded sniper. UMU is optional only if already installed; no mandatory new integration scope.

## Runner / CLI boundary

Parent implements the stable CLI:

```
python -m gamedock [--data-dir PATH] [gui]
python -m gamedock [--data-dir PATH] list
python -m gamedock [--data-dir PATH] add --name NAME --exe PATH
python -m gamedock [--data-dir PATH] prepare ID
python -m gamedock [--data-dir PATH] launch ID
python -m gamedock [--data-dir PATH] status ID
python -m gamedock [--data-dir PATH] diagnose ID
python -m gamedock [--data-dir PATH] desktop ID [--menu-only]
python -m gamedock [--data-dir PATH] import-satisfactory --workspace PATH
python -m gamedock [--data-dir PATH] _run ID
```

Backend provides `GameService.run_game(game_id: str) -> int`, the synchronous worker used only by `_run`. It builds argv, starts/waits for the real process, captures stdout/stderr, persists terminal state and returns the real exit code. `launch_game` spawns the same installed Python module with `--data-dir ... _run ID` using `start_new_session=True`, records a start identity and directs worker output to a log. Prefix preparation and runner code must be usable without importing Qt. The worker remains alive while its game wrapper is alive; no broad kills. Preserve HOME/XDG_RUNTIME_DIR and borrow actual desktop session variables if needed.

Stable `.desktop` Exec targets the installed shared interpreter with `-m gamedock --data-dir PATH launch ID`, with proper desktop quoting; launchers are not bound to a feature worktree path.

## UI boundary

`from gamedock.ui import create_window` with `create_window(service: GameService, language: str = 'es') -> QMainWindow`. Parent creates QApplication and calls `window.show()`.

The UI must work with a fake service for Qt tests. Use native file dialogs for executable, cwd and local cover selection. Actual library list/search/filter, selection details, Add/Edit dialog, Prepare/Play/Create shortcut/Diagnostics/Remove registration actions. Never block the GUI on prerequisites or child-process waits; worker errors become visible and controls recover. Poll process status while a selection is active. Settings show detected real runtimes. State labels: Nuevo, Preparado, En ejecución, Cerrado, Error; preparation is never called compatible/verified. Search and Help/Settings controls must do something real. Confirm removal of registration, preserve all disk data. No ornamental buttons or fake counts.

Use stable objectNames for automated tests: `mainWindow`, `addGameButton`, `searchInput`, `gameList`, `playButton`, `prepareButton`, `desktopButton`, `diagnosticsButton`, `settingsButton`, `gameDialog`, `nameInput`, `exeInput`, `saveGameButton`. Other names are worker-owned. UI strings in an es/en table, default Spanish, no em dashes. Base body >= 14px on desktop, controls 36px+, primary actions 40px+, readable path wrapping.

## Verification commands

Backend: `PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_service.py tests/test_storage.py tests/test_runtimes.py tests/test_runner.py tests/test_desktop.py -q` (write only the test files you actually use; report exact scoped command).

UI: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_ui.py -q`.

Parent integration: combined pytest, ruff E/F/I/B, native X11 or Wayland window screenshot review, installed CLI import of Satisfactory, prepared private prefix, genuine native executable process lifecycle, desktop-file-validate and GIO trust readback. Exercise real Proton command construction and the existing Satisfactory profile without disrupting an already running game. If a new actual game launch is needed, inspect running state first and use a separate explicitly named test session.

No CI pipeline is added to this new project in this scope; local verification receipts and the GitLab MR are the release gates.
