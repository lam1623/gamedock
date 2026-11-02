# GameDock UI handoff

Branch `feat/1-ui`, issue https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/1.
Scope: `src/gamedock/ui/`, `tests/test_ui.py` and this file only. No CLI, backend, manifest or
contract edits.

## Entry point

```python
from gamedock.ui import create_window
window = create_window(service, language="es")  # QMainWindow; caller owns QApplication + show()
```

`gamedock.service.GameService` is imported only under `TYPE_CHECKING`, so the UI runs with any
object that follows `docs/contract.md`. Every service call uses the contract's names and
arguments: `list_games`, `get_game`, `add_game(values)`, `update_game(id, values)`,
`remove_game(id)`, `list_runtimes`, `prepare_game`, `launch_game`, `game_status`,
`diagnose_game`, `create_desktop(id, True)`, plus the `.data_dir` attribute.

## Modules and widgets

| Module | Exports |
|---|---|
| `ui/__init__.py` | `create_window` |
| `ui/window.py` | `MainWindow` (library, details, actions, polling, close handling) |
| `ui/dialogs.py` | `GameDialog`, `ReportDialog` (diagnostics, failed prepare), `LogCard`, `DesktopResultDialog`, `SettingsDialog`, `HelpDialog`, `infer_platform`, `infer_engine`, `infer_name` |
| `ui/workers.py` | `TaskRunner` (keyed QThreadPool runner) |
| `ui/art.py` | `cover_pixmap`, `load_cover`, `monogram`, `controller_mark`, `initials` |
| `ui/strings.py` | `STRINGS` (es/en, identical keys), `Translator` |
| `ui/styles.py` | colour/size tokens and `STYLE_SHEET` |

Contract objectNames: `mainWindow`, `addGameButton`, `searchInput`, `gameList`, `playButton`,
`prepareButton`, `desktopButton`, `diagnosticsButton`, `settingsButton`, `gameDialog`,
`nameInput`, `exeInput`, `saveGameButton`.
UI-owned extras: `libraryCount`, `platformFilter`, `helpButton`, `editButton`, `removeButton`,
`removeConfirm`, `noMatchLabel`, `emptyStateLabel`, `emptyAddButton`, `detailName`,
`detailStatus`, `detailFacts`, `detailCover` (property `coverSource`), `operationMessage`,
`exePickButton`, `platformInput`, `engineInput`, `fullscreenInput`, `rendererInput`,
`runtimeInput`, `workdirInput`, `argsInput`, `argsError`, `coverInput`, `advancedToggle`,
`prefixInput`, `userdataInput`, `appIdInput`, `writableInput`, `formError`,
`diagnosticsDialog`, `prepareResultDialog`, `logView`, `wrapLogButton`, `copyLogButton`,
`desktopResultDialog`, `desktopTrust`, `settingsDialog`, `runtimeState`, `dataDirLabel`,
`helpDialog`.

## Behaviour

- Library first: title, real count, search (Ctrl+F), platform filter, Ayuda, Ajustes, Añadir
  juego (Ctrl+N). Rows show cover or an original monogram with a controller outline and the
  state. Empty library: one line saying how to add the first game and an Añadir juego button;
  search and filter are disabled then.
- Details: cover (real `cover_path` when it loads, else monogram), name, state pill (Nuevo,
  Preparado, En ejecución, Cerrado, Error), executable file name (full path in tooltip),
  platform, profile, runtime (Windows), screen mode and renderer (Unreal), last error.
- Add/Edit: name, executable (native picker), platform and profile inferred on add from the
  file (`.exe` = Windows; `-Win64-Shipping`, `Binaries/Win64` or an `Engine/Binaries` sibling =
  Unreal) until the user touches them; "Detectar" leaves the decision to the backend. Fullscreen
  and renderer are enabled only for Unreal and only sent for Unreal. Runtime list comes from
  `list_runtimes` (unavailable ones listed but not selectable; a configured runtime that is no
  longer detected stays visible). Arguments use `shlex.split`, parse errors appear under the
  field and block saving. Optional cover picker. Prefix, user data, App ID and writable game
  folder live under Avanzado. Add sends only `name`, `exe`, `args` and non-default values;
  edit sends configuration fields only, never `id`, `status` or PID. Service errors stay in the
  form.
- Prepare, Play, Acceso directo, Diagnóstico, `game_status` and `list_runtimes` run off the GUI
  thread. Add, edit, remove, list and `get_game` run on the GUI thread as short storage calls.
- Play reports "Proceso iniciado, PID n" plus the service message; nothing claims verified
  gameplay. Preparation says "Preparación terminada" and Help states it does not guarantee
  the game works. A failed preparation with checks opens the checks dialog.
- Status polling: every 2 s while the selected game is `running`, through the same runner
  (`status:<id>` key, never overlapping). The exit code is shown when the process ends.
- Diagnostics: named checks with Correcto/Falla pills and detail, then a log card with
  Ajustar (on from the start) and Copiar; at most the last 400 lines are displayed.
- Acceso directo: lists every path written, the trust state ("No confiable" when `trusted` is
  false) and each warning; Copiar copies the paths.
- Quitar: confirmation says only the registration is removed and nothing on disk is deleted;
  Cancelar is the default.
- Ajustes: Runtimes tab shows what `list_runtimes` returns (Disponible / No disponible, backend,
  Proton path) with Actualizar; Datos tab shows `data_dir` with Copiar.

## Threads and lifecycle

`TaskRunner` owns a private `QThreadPool` (4 threads). Each task has a key such as
`op:<game id>:prepare`; a running key is refused, and the window disables Play, Prepare,
Shortcut, Diagnostics, Edit and Remove for that game while any `op:<id>:` task runs. Results
and exceptions travel through queued signals into the runner on the GUI thread; any exception
text becomes a visible message and controls come back. Closing the window stops polling; if
work is still running the close is deferred (message "Esperando a que termine la operación en
curso"), actions are disabled, and the window closes itself when the runner reports idle.
Nothing is cancelled or killed, and game processes are never touched. Late answers to closed
dialogs are dropped (`shiboken6.isValid`); timers are bound to their widgets.

## Verification

- RED: `f4f5e0e` test commit; `pytest tests/test_ui.py` failed at collection with
  `ModuleNotFoundError: gamedock.ui`.
- GREEN: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest
  tests/test_ui.py -q` gives 23 passed (run 3 times in a row, stable).
- Lint: `/home/lino/.venv/bin/ruff check src/gamedock/ui tests/test_ui.py` passes.
- Tests use an in-memory fake service and `tmp_path`; they never read the user's library or run
  games. Covered: string tables, library and count, details, search, platform filter, empty
  state, English, add with picker and inference, Unreal-only options, invalid arguments, form
  errors, edit payload, prepare off the GUI thread with duplicate protection, prepare error
  recovery, play plus polling, play error, deferred close, desktop result, diagnostics with
  copy and wrap, removal confirmation, settings runtimes and data dir, help, real cover.
- Offscreen screenshots (not in Git) in
  `/home/lino/AI/personal/games/.tmp/gamedock-build/tmp/ui/shots/`: `library.png`, `empty.png`,
  `add.png`, `diag.png`, `settings.png`.

## Limits

- Not yet run against the real backend or on a native X11/Wayland window; parent integration
  covers that.
- Language is chosen at `create_window`; there is no in-app language switch.
- Help is a dialog, not anchored popovers; tooltips carry the short explanations.
- The fake service is the only contract check on the UI side; payload keys follow
  `docs/contract.md` exactly as written.
