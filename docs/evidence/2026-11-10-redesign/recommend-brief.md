# Brief: #8 "Recomendada" must point at a version that installs in one click

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/8 (acceptance list there; read it first).
Lino, 2026-11-10: «que la interfaz permita instalar todo de forma automatica o dando click».

Read `docs/evidence/2026-11-10-redesign/COMMON.md` for the environment, tests, git, handoff and safety rules.
Two things there are out of date: the baseline is now **main `813a036`, full suite 866 passed in 240 s**
(gate `gdgate-parent-final2-164545`), and the ownership table is replaced by the one below. Use
`run-gate.sh recommend "$PWD"` for full suites. The whole suite is offline (`tests/conftest.py` refuses every
non-loopback lookup and connection): use local servers on 127.0.0.1 or seams, never a public host.
Branch `feat/8-recomendada-manual-only`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-8-recomendada-manual-only`.

## Measured facts (parent, on `813a036`)

- `ui/catalog_games.py` `_fill_versions`: every `VersionRow` gets `recommended = entry == versions[0]["entry_id"]`,
  so "Recomendada" is always the newest version, whatever its links. The local `recommended` variable (first
  version with any `recommended_link`) is only a fallback for the selection.
- `catalog.py` `_version(row)` already gives each version `details_loaded`, `links` (each with `kind` `"auto"` or
  `"manual"` and `host`) and `recommended_link`; `_recommended` ranks direct, then Pixeldrain, then MediaFire, and
  falls back to the first MANUAL link, so `recommended_link` alone does not mean "installs automatically".
- Links are known only for pages whose details were loaded: `CatalogService.get_game(key)` is local only;
  `game_details(key, entry_id=None, *, cancel=None)` loads one version's page through `details()` (network,
  rate-limited and cached) and returns the game page; follow `page["key"]` when the real heading moved it.
- Real case: Satisfactory, 47 versions; v1.2.4.1 (newest) has only "Download Here" (manual), so the page shows
  "Abrir en el navegador" and "Recomendada" on v1.2.4.1. Picture on the issue (note 21714).

## Work, in order (commit after each)

1. Backend: one `CatalogService` method that, for a game, returns which version to recommend: the newest version
   whose links include an `"auto"` one, loading the details of the next versions in order when the newest loaded
   ones are manual-only, at most **5 pages beyond the newest** per call (parent's assumption, the owner did not set
   it: about 5 s at the catalog's rate limit), cancellable, nothing downloaded; it reports how many pages it checked
   and returns no recommendation when none of them has an automatic link. RED tests first (local pages through the
   existing catalog fixtures), then GREEN.
2. UI: "Recomendada" only on that version; when the newest is manual-only, run the method in a worker after the
   page opens and preselect the recommended version, whose primary action is "Instalar"; the newest manual-only
   version stays selectable with its existing note and "Abrir en el navegador"; when no checked version is
   automatic, one line says so (Spanish first, English parity in `ui/catalog_strings.py`) and the page keeps
   "Abrir en el navegador". No row jumps under the pointer while the user is choosing: if the user already picked a
   version, the late result only moves the chip. Tests with the fakes (add the method to `FakeCatalog` with the
   real signature; the contract test pins signatures).
3. Real data: captures of Satisfactory's page with the real services over copies of his data, at 1100x740 and
   1440x900, one run per size per fix batch (each run fetches a few pages from the source site and Steam):
   `cd /home/lino/AI/personal/games/.tmp/gamedock-redesign && rm -rf rec-<n>-<size> && QT_QPA_PLATFORM=offscreen
   PYTHONPATH=<your worktree>/src /home/lino/.venv/bin/python realpreview.py --out rec-<n>-<size> --size <size>
   --game satisfactory --game-wait 40`. It never clicks Instalar and never launches anything. Look at each capture
   yourself and say what it shows.

## Ownership (anything else: ask in the handoff)

`src/gamedock/catalog.py` (the new method and what it needs), `src/gamedock/ui/catalog_games.py`,
`src/gamedock/ui/catalog_strings.py`, `tests/fakes_redesign.py` (additive), new test files of your own,
`docs/redesign-contract.md` (one additive line for the new method), `docs/redesign-recommend-handoff.md`,
`docs/evidence/2026-11-10-redesign/recommend-result.json`.

Smallest change that satisfies the issue: no new module, flag or setting without a failing test that needs it.
Final: full suite through the gate green, ruff clean, handoff and result committed, then report as COMMON.md says.
