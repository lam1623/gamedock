# Wave of 2026-11-10 (second): #10 icon, #11 + #12 game page, #13 software, #15 art speed

Read `docs/evidence/2026-11-10-redesign/COMMON.md` first: environment, tests, git, handoff and safety rules all hold.
This file replaces its baseline and its ownership table, and adds the rules below. #14 (Me gusta / Me encanta and
recommendations) runs after #15, in a later wave.

## The owner's words (2026-11-10, after the redesign shipped)

«bien me gusta mejora el icono de la app, ademas que sea con un click el selecionar el añadir juego y explorar catálogo,
ademas de poder ver todo lo ques e instala dicrecx 11 12 poder asignar a lo games las versiones que quiera y demas tener
la lista de sofware que se utilizan para correr los games» · «al dat en detalles que abrea el games yvercomo una vvista
del game sabes que abra el card con todo lo del games no esn la vista principal» · «y marcar me encata me gusta y que te
recomiende en base a eso» · «ademas se demora en mostrar las captunas y las caratulas»

## Baseline

Base commit: branch `chore/12-13-base-slots` (main `ea1bc23` plus the slots below). main `ea1bc23`: 862 passed
(gate `gdgate-parent-legacy-190732`); the base adds `tests/test_software_slot.py` (4 tests). The whole suite is
offline (`tests/conftest.py` refuses every non-loopback lookup and connection): local servers on 127.0.0.1 or seams.
Full suites only through `bash docs/evidence/2026-11-10-redesign/run-gate.sh <child> "$PWD"` (it queues).

## Slots in the base (for #12 and #13)

- `ui/components_view.py`: `SoftwarePage(service, language="es", parent=None)` with `READY = False` and `refresh()`;
  `GameSoftwareSection(service, game_id, language="es", parent=None)` with `refresh(game)`, hidden until filled.
- The window already mounts `SoftwarePage` (`window.software_page`, sidebar entry `softwareNavButton`, shown only when
  `SoftwarePage.READY`; `show_software()`); `nav.software` = "Software"; icon name `software`.
- The game page (#12) mounts `GameSoftwareSection` and calls `refresh(game)` on every record change. #13 fills both.
  `tests/test_software_slot.py` pins the signatures: keep them.

## Ownership (anything else: ask in your handoff, never edit it)

| Files | Owner |
|---|---|
| `src/gamedock/assets/gamedock.svg`, new files under `src/gamedock/assets/app-icon/`, `src/gamedock/cli.py` (icon lines), `src/gamedock/desktop.py` (icon only), `docs/design/2026-11-10-icon/` | icon (#10) |
| `src/gamedock/ui/window.py` (library area: grid clicks, Detalles, the details fold; NOT the sidebar or the Software lines of the base), new `src/gamedock/ui/game_view.py`, `src/gamedock/ui/strings.py` (append keys), `src/gamedock/artwork.py` | game page (#11, #12) |
| new `src/gamedock/components.py`, `src/gamedock/runner.py`, `src/gamedock/service.py`, `src/gamedock/storage.py`, `src/gamedock/ui/components_view.py`, new `src/gamedock/ui/software_strings.py`, `src/gamedock/ui/dialogs.py` (runtime and renderer rows) | software (#13) |
| `src/gamedock/steam_store.py`, `src/gamedock/catalog_media.py`, `src/gamedock/catalog.py`, `src/gamedock/catalog_store.py`, `src/gamedock/ui/catalog_games.py`, `src/gamedock/ui/images.py`, `src/gamedock/ui/covers.py`, `src/gamedock/ui/catalog_strings.py` (append keys) | art speed (#15) |
| `src/gamedock/ui/styles.py` | anyone: APPEND one block at the very end, headed `# --- #<issue> ---`; edit nothing else |
| `tests/fakes_redesign.py` | additive only: new methods with the real signatures |
| tests | your own new test files; existing tests only where they pin your own area |

Cross-child rules: keep every public signature another child calls (`images.py` loaders, `CatalogService.get_game`,
`game_art`, `steam_art`, `steam_appid_for`, `GameService` methods, the slot classes). Import from another child's
module, never edit it. A shared widget you need from `ui/catalog_games.py`: import it; if it must change, say so in the
handoff.

## Rules for this wave

- The owner has GameDock open and plays on this machine. Never run the installed app, `~/.venv/bin/gamedock` against
  his data, `gamedock update`, or anything in the stable checkout `apps/gamedock`; never write to
  `~/.local/share/gamedock`, his desktop entries or Steam's folders. Read-only reads of his data and of Steam's runner
  folders are fine; work on copies (SQLite backup API) in your scratch dir.
- Never start Proton, Wine, a game or an installer, not even in a probe. Offscreen Qt only (`QT_QPA_PLATFORM=offscreen`):
  no window may appear on his monitors.
- Real network only in measurement probes and real-data captures, bounded and polite (Steam: keep its limits).
- Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-wave2/<child>/`. Real-data captures:
  `/home/lino/AI/personal/games/.tmp/gamedock-redesign/realpreview.py` (copy it into your scratch dir to extend it;
  it copies his library and catalog read-only and never installs or launches anything).
- First commit within about 15 minutes; commit after every milestone; `Refs #<issue>` (never Fixes/Closes); never push.
- Handoff `docs/redesign-<child>-handoff.md` and result `docs/evidence/2026-11-10-wave2/<child>-result.json` (the
  COMMON.md shape), both committed, then report as COMMON.md says.
