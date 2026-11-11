# #13 default runner: real-data captures (reviewed)

Script: `default_preview.py` (beside this file; a copy of `realpreview.py` through #13's `software_preview.py`).
It copies `gamedock.db` and `catalog.sqlite3` with the sqlite backup API (read-only source) into a fresh state
folder under `/home/lino/AI/personal/games/.tmp/gamedock-default/<run>/state`, with catalog refresh and update
checks off, and drives the real `MainWindow` and `GameService` offscreen. Nothing is prepared, launched or
installed. `--mode real` reads his Steam folders read-only; `--mode fixture` points HOME at a fixture tree with
Proton - Experimental and GE-Proton10-25 (Steam Flatpak) and Proton 9.0 (Beta) (a native library).

Pictures are not committed (they go on the issue): `/home/lino/AI/personal/games/.tmp/gamedock-default/`
`real-es/`, `real-en/` (page, settings, software), `fixture-es/`, `fixture-en/` (page, settings, settings-ge,
page-default-ge, page-own-beta, page-back-default, software-ge, settings-gone) and `fixture-es-1100/` (the same
at 1100x740). Every text quoted below comes from `captures.json`, the widgets' own text read in the same run.

## What they show

Real data (his machine, 1440x900):

- Satisfactory's page: runtime row «Proton - Experimental»; Software > Runner «Por defecto» (choices «Por
  defecto», «Proton - Experimental»); the line below «Proton - Experimental · Wine 11.0 · DXVK 3.1.1-97 ·
  VKD3D-Proton 1.1-5656»; facts «Windows · Proton - Experimental · DirectX 12 · Pantalla completa»; record
  `runtime_id` still `auto`.
- Settings > Sistema: card «Proton», row «Proton por defecto» / «Lo usan los juegos sin Proton propio.», choice
  «Proton - Experimental» (the only usable runner; the Hotfix leftover is not offered), nothing saved.
- Software: «Proton - Experimental» captioned «Steam Flatpak · Por defecto», games «Satisfactory (local)»
  (shown «Satisfactory (local) (por defecto)», elided at 1440 px, full text in the tooltip).
- English: «Default», «Default Proton», «Used by games without their own Proton.».

Switching flow (fixture HOME, his library copy):

1. Page: «Por defecto», line below «Proton - Experimental · ...». Settings offers «Proton - Experimental»,
   «GE-Proton10-25», «Proton 9.0 (Beta)».
2. Settings: GE-Proton10-25 chosen; saved `flatpak:GE-Proton10-25`. Without reopening anything the page reads
   runtime «GE-Proton10-25», Runner still «Por defecto», line below «GE-Proton10-25 · Wine 10.0-GE · DXVK
   2.7-12-gabc · VKD3D-Proton 2.14.1», facts «Windows · GE-Proton10-25 · ...».
3. On the page, «Proton 9.0 (Beta)» chosen: record `native:Proton 9.0 (Beta)`, runtime row and facts follow, line
   below «Wine 9.0 · DXVK 2.4-1 · VKD3D-Proton 2.13», «Se usará en el próximo Jugar y Preparar.».
4. «Por defecto» chosen again: record `auto`, back to GE-Proton10-25 everywhere.
5. Software: GE-Proton10-25 captioned «Steam Flatpak · compatibilitytools.d · Por defecto» with Satisfactory;
   the two others not marked, games «Ninguno».
6. A saved default that is gone (`flatpak:GE-Proton9-1`): the choice shows «Proton - Experimental» and one line
   under the row: «GE-Proton9-1 ya no está instalado; se usa Proton - Experimental.» (English: «GE-Proton9-1 is no
   longer installed; using Proton - Experimental.»). The saved value stays.

## Honest scores

- Settings, Proton card: 8/10. One row, the choice where it acts, the note short; the fallback line spans the
  card in one line (first capture wrapped it inside the label column and broke «Proton / - Experimental»; fixed
  and pinned by `test_everything_fits`). Weak: the combo has no visible arrow (the app-wide combo style) and the
  read-only runner list below repeats the names with long paths.
- Game page, Software runner row: 8/10 at 1440 and 1100. «Por defecto» is short and the line below names the
  runner first; the runtime row, the facts line and the section always agree. Weak: the runner it resolves to is
  in caption size, the least prominent text of the row.
- Software page: 7/10. The mark sits under the name with the place, no new colour. Weak: «(por defecto)» after a
  game name is longer than the old «(auto)» and elides «Satisfactory (local) (por defecto)» at 1440 px (tooltip
  has it); see the handoff's requests.
