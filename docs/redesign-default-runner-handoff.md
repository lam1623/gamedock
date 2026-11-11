# #13 default runner in Settings: handoff (child: default, branch `feat/13-default-runner`)

Brief: `docs/evidence/2026-11-11-default-runner/default-brief.md`. Contract: `docs/redesign-contract.md`,
section "Default runner in Settings (#13, default child)". Base: main `810eb28` (brief commit `9cdc3d3`).

## What works

1. Settings key `default_runtime_id` (`settings.py`): `""` keeps today's behaviour (the first usable runner);
   otherwise `"<flatpak|native>:<folder>"`. Wrong types and shapes are refused, a stored wrong value reads as `""`,
   and it lives in `settings.json`, so it is kept across restarts. `GameService.update_settings` refuses a new
   default that is not usable now (the Hotfix leftover, a removed runner) and keeps a saved one that Steam removed
   since, so the same choice applies again once Steam reinstalls it.
2. One resolution (`runtimes.pick(found, runtime_id, default)`, `runtimes.resolve_default`): a game on "auto" runs
   with the Settings default when it is usable, else the first usable runner; a game with its own runner keeps it.
   Call sites: `_runtime_for` (Jugar, Preparar, diagnosis), `software_inventory`, `game_software`, the GE-Proton
   install target (`_runner_target`), `installers.ProtonRunner.runtime_for`. `GameService.default_runtime()` says
   what "auto" resolves to and whether the saved default is missing. `list_runtimes()` flags the default runner and
   puts a chosen one first, so the window's facts line and runtime row (which take the first usable runner) name it
   with no change to their code.
3. Settings > Sistema: a «Proton» card with «Proton por defecto» / «Lo usan los juegos sin Proton propio.» and a
   choice among the usable runners (the one in use selected; choosing the same one saves nothing). A saved default
   that is gone shows the runner used and one line across the card: «GE-Proton9-1 ya no está instalado; se usa
   Proton - Experimental.». A refused save shows «No se guardó: ...» under the card and restores the choice.
4. After a save the dialog calls `MainWindow.settings_saved`, which re-reads the runners and redraws the library
   facts line, the open game page (runtime row and software section) and the Software page.
5. Game section: the first runner choice reads «Por defecto» («Default»), the line below names the runner it
   resolves to («GE-Proton10-25 · Wine 10.0-GE · DXVK ...»); choosing a runner makes it the game's own, «Por
   defecto» returns the game to Settings. Software page: the default runner's caption ends «· Por defecto», games
   on it read «<name> (por defecto)». Spanish first, English parity, no new colour.

## How it was verified

- RED on the base (detached worktree of `9cdc3d3` with the new and adjusted tests copied in): 37 failed, 35 passed
  (`red-on-base.txt`): 33 of the 43 new tests failed; the 10 that passed are the refused-value cases (the base
  refuses the unknown key too); the other 25 passes are the unchanged tests of the three adjusted files.
- `tests/test_default_runner.py` (43 tests): settings key and persistence across a new `Settings` and a new
  `GameService`; `pick`/`resolve_default`; the launch command (`_command`) of an auto game following the default,
  an own runner kept, «Por defecto» returning it, a missing default falling back, refused defaults,
  `list_runtimes` order and flag, software info and inventory, diagnosis; the installers' command with two fixture
  runners (injected default, the saved setting of the data dir, a gone default); `default_data_dir` equals
  `GameService().data_dir`; the UI on the real `GameService` over a fixture Steam tree (Settings lists the usable
  runners and saves, the one-line fallback, «Por defecto» and the switch on the page, the page/facts/Software
  refresh after Settings, an open Software page following, English) and the fit at 1100x740, 1440x900 and
  1920x1080 in both languages (combo texts fit their fields, labels unclipped, the fallback line one line inside
  the dialog).
- Scoped (`test_default_runner`, `test_game_software_ui`, `test_game_software_fit`, `test_software_ui`,
  `test_runtimes`, `test_installers`, `test_software_service`, `test_redesign_contract`): 129 passed, 0 failed.
- Full suite through the queue on code head `94a203e`, `gdgate-default-101248`: 1145 passed, 0 failed
  (base 1102 + 43 new; the offline guard listed only its expected refusals).
- `ruff check src scripts tests`: clean.
- Real-data captures, reviewed: `docs/evidence/2026-11-11-default-runner/captures.md` (texts in `captures.json`;
  pictures in `/home/lino/AI/personal/games/.tmp/gamedock-default/`). Scores: Settings 8/10, game page 8/10,
  Software page 7/10.

## Existing tests changed (only «Automático» or «(auto)» becoming «Por defecto»)

- `tests/test_game_software_ui.py`: the first choice «Automático» -> «Por defecto», «Automatic» -> «Default»
  (and one comment).
- `tests/test_game_software_fit.py`: `combo.currentText() == "Por defecto"`.
- `tests/test_software_ui.py`: games cell «Northwind Foundry (por defecto), Cinder Valley (por defecto)».

## Not verified

- A game or installer actually started with the default runner: no Proton may run; the launch command builder and
  the installers' command (execute seam) are the checks.
- Switching between runners on his machine: only «Proton - Experimental» is usable there, so the switching flow
  ran on a fixture HOME (with his library copy); his real data shows the single-runner case.
- "Kept across restarts" as two UI processes on one copy of his data: verified as a new `Settings` and a new
  `GameService` reading the saved value, and the captures' fresh windows reading it, not as a restart of the
  installed build.

## Decisions

- The Settings choice shows the runner in use (the first usable one when nothing is saved) instead of an extra
  «Automático» item: one list, and what is selected is what runs. Choosing the runner already in use saves nothing,
  so an empty setting stays empty until he picks another runner.
- `list_runtimes` puts a chosen default first rather than teaching `window.py` a second resolution (the brief gives
  me only its refresh after Settings): `_page_runtime`, `_resolved_runtime` and the edit dialog's list already take
  the first usable runner.
- `installers.py`: besides the resolution line, `ProtonRunner.__init__` gains a `default_runtime` seam (3 lines) so
  the installers read the same setting; without it the line has nothing to read. It reads the data dir GameService
  uses by default (`settings.default_data_dir`), which in the app is the same folder as `InstallService.data_dir`.

## Requests for the parent

1. `ui/dialogs.py` (edit dialog) and `window._runtime_name` still label "auto" with `runtime.auto` = «Automático»;
   changing that existing value in `strings.py` (I may only append keys) to «Por defecto» / «Default» would finish
   the rename. `help.proton.body` also says «Con Automático se elige el mejor disponible»; suggested: «Por defecto
   usan el Proton elegido en Ajustes; cada juego puede tener el suyo.» / «By default games use the Proton chosen in
   Settings; each game can have its own.».
2. Software page games column: «Satisfactory (local) (por defecto)» elides at 1440 px (tooltip has it). Since every
   game on "auto" is on the default runner's row, which already says «Por defecto», the suffix could go and games
   with their own runner on that row could read «(propio)» instead. Not done: it changes an existing test beyond the
   allowed rename.
3. `installers.py` ownership: confirm the 3-line `default_runtime` seam in `ProtonRunner.__init__`, or have
   `InstallService` pass `default_runtime=lambda: games.settings()["default_runtime_id"]` (its file is not mine).
4. Issue #13: the three new acceptance items (Settings default, every place follows it, the missing-default
   fallback) map to the tests and captures above; the live check on the installed build is the parent's.
5. `docs/evidence/2026-11-11-default-runner/default_preview.py` is the capture script; keep or drop.

## Commits

- `abcd334` test(software): Pin the default runner chosen in Settings (RED)
- `42e3f8c` feat(software): Resolve "auto" through the Settings default runner
- `3deb247` feat(ui): Choose the default Proton in Settings, "Por defecto" per game
- `94a203e` fix(ui): Keep the missing-default line on one line; record captures
- next: this handoff, the contract section and `default-result.json`
