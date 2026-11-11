# Brief: #13 default runner in Settings (child: default)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/13 (read its description: his words of 2026-11-11,
the measured state and the three new acceptance items).
Lino, 2026-11-11 (said aloud; "series" reads "settings"): «Mira si tengo un protón seleccionado por defecto es el que se
va a aplicar a todos los juegos ahora si quiero aplicar algunos individual o utilizar una versión o el protón ese que me
dice o el otros individual un juego lo voy el juego y lo hago individual en el juego pero por defecto todo lo que va a
estar en series es lo que se va a aplicar a todos»

Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety), then the rules of
`docs/evidence/2026-11-10-wave2/WAVE.md` (copies only, no windows, his app may be open; its baseline and ownership
table are replaced below), then `docs/redesign-software-handoff.md` and the Software section of
`docs/redesign-contract.md` (#13's first part, which you extend). You are the only child running.
Branch `feat/13-default-runner`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-13-default-runner`,
base main `810eb28` (the owner's installed build: full suite 1102 passed, gate `gdgate-parent-wave2j-044823`). Full
suites only through `bash docs/evidence/2026-11-10-redesign/run-gate.sh default "$PWD"` (exit 3 means the suite was
cut). The suite is offline. Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-default/`.

## Measured (parent, installed build `810eb28`, 2026-11-11)

- No setting chooses the default runner. A game whose `runtime_id` is "auto" (the game section shows «Automático»)
  runs with `runtimes.pick(found, "auto")`: the first usable runner of discovery (Steam Flatpak first, then the tools
  of `steamapps/common` in name order, then `compatibilitytools.d`). On his machine only "Proton - Experimental" is
  usable ("Proton Hotfix" is a 40 KB leftover), so a second runner exists only in fixtures (or once he installs
  GE-Proton, which he has not asked for: never install one).
- Call sites that resolve a game's runner: `service.py` (launch, near `runtimes.pick(found, game["runtime_id"])`;
  the software info, two `runtimes.pick(usable, ...)`), `installers.py` (`runtimes.pick(found, game.get("runtime_id")
  or "auto")`). Settings live in `settings.py` (`DEFAULTS`, unknown keys refused, `settings.json` in the data dir).
- Settings dialog (`ui/settings_dialog.py`): its runtime section lists the runners read-only (state and path per row).
- Game section (`ui/components_view.py`, `GameSoftwareSection`): the runner choice's first item is "auto"
  (`game.auto`, or `game.auto.none` when nothing resolves), with the resolved runner and its versions in the line
  below (`game.layers.auto`). The Software page's "used by" column marks games on "auto" (`games.auto`).
  `Window.open_settings` opens the dialog.

## What to build (his words decide; the parent's reading is marked)

1. Settings: «Proton por defecto» («Default Proton»), a choice among the usable runners found, in the dialog's runtime
   section; stored as a new settings key (empty = today's behaviour, the first usable runner). Kept across restarts.
2. One resolution used by every call site above: a game on "auto" runs with the Settings default when it is usable,
   else the first usable runner; a game with its own runner keeps it. A saved default that is no longer installed
   falls back that way and Settings says so in one line.
3. Game section: the first choice reads «Por defecto» («Default»; parent's reading: shorter than «Automático» and his
   word), the line below names the runner it resolves to; choosing a runner there makes it the game's own, choosing
   «Por defecto» returns the game to Settings. Changing Settings updates an open game page, the library facts line and
   the Software page (which marks the default runner «Por defecto»).
4. Spanish first, English parity; short labels (the game column is 300 to 430 px wide); no new accent colour.

## Work, in order (commit after each; first commit within about 15 minutes)

1. RED tests (on the base): the settings key (validation, persistence across a new service), the resolution (auto to
   the default, own runner kept, missing default falls back and is reported), the launch command and the installers
   path with two fixture runners (as `tests/test_game_software_ui.py` builds a fixture Steam tree), the Settings
   choice lists runners and saves, the game section's «Por defecto» and its update after Settings changes, the
   Software page mark, and the fit at 1100x740, 1440x900 and 1920x1080 in both languages.
2. The resolution and the setting, GREEN. 3. The UI, GREEN. 4. Captures over copies of his data (copy
   `/home/lino/AI/personal/games/.tmp/gamedock-redesign/realpreview.py` into your scratch dir and extend it): Settings
   with the choice, Satisfactory's page showing «Por defecto · Proton - Experimental», and the switching flow with a
   fixture HOME holding two runners; look at every capture and score it honestly. 5. Full suite through the gate, ruff,
   handoff, result.

## Ownership (anything else: ask in the handoff)

`src/gamedock/settings.py`, `src/gamedock/runtimes.py`, `src/gamedock/service.py` (runner resolution only),
`src/gamedock/installers.py` (its resolution line only), `src/gamedock/ui/settings_dialog.py`,
`src/gamedock/ui/components_view.py`, `src/gamedock/ui/software_strings.py`, `src/gamedock/ui/strings.py` (append
keys), `src/gamedock/ui/window.py` (only the refresh after Settings is saved), your new `tests/test_default_runner.py`,
`docs/redesign-contract.md` (append a section), `docs/redesign-default-runner-handoff.md`,
`docs/evidence/2026-11-11-default-runner/*`. Existing tests may change only where «Automático» becomes «Por defecto»:
list each one in the handoff.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock`, his Steam folders or the
Satisfactory prefix; no Proton, Wine, game or installer runs (the command builder is the check); never install a
runner; offscreen Qt only; never push. Commits end with `Refs #13`, then a blank line, then the `Co-Authored-By`
trailer; never a closing keyword. Handoff `docs/redesign-default-runner-handoff.md` and result
`docs/evidence/2026-11-11-default-runner/default-result.json` committed, then report as COMMON.md says.
