# Live checks of the installed redesign (2026-11-10)

Installed build: the stable checkout `apps/gamedock` (editable install behind `~/.venv/bin/gamedock`) was
fast-forwarded from `a5f0a58` to `813a036` (MR !4) at 16:51 CST, after checking that no game, Proton, Wine or
GameDock process was running. Both databases were backed up first with SQLite's backup API (`integrity_check`
ok). Every check below imports the installed checkout (`PYTHONPATH` unset; the module path is printed) and runs
over copies of the owner's data, never over `~/.local/share/gamedock` itself.

| Check | Issue | Command | Result |
|---|---|---|---|
| Real window, real services, copies of his library and catalog | #4 | `realpreview.py --size 1440x900` and `1100x740` | Satisfactory with Steam portrait cover, hero and logo; catalog of 27,278 games; game page and Descargas render at both sizes. Pictures on the issues. |
| Dead portal detected and repaired by the CLI | #7 | `live7.sh` | A real `fuse.portal` mount in a private runtime dir, SIGKILLed: `check-sandbox` reports ENOTCONN (rc 1), `repair-sandbox` unmounts with the real `fusermount3`, restarts (logging shim) and re-checks (rc 0), `check-sandbox` then ok. His portal: same PID and start time. `live7.out` |
| Preparation on a dead portal | #7 | `live7b.sh` (a) | `gamedock prepare` on a copy of the Satisfactory record fails on the `portal` check with `action: repair_sandbox`; no VC++ step ran (only `prepare.log`); `gamedock status` carries the action. `live7b.out` |
| Repair on his healthy portal | #7 | `live7b.sh` (b) | "El portal de documentos funciona; no se ha tocado nada.", no steps, zero calls to the shimmed `fusermount3`, `fusermount` and `systemctl`; his portal and the Satisfactory prefix unchanged. |
| Update check and catalog refresh, real network | #6 | `gamedock --data-dir <copy> check-updates`, twice | 1st (catalog last synced 2026-11-02): 689 s, every sitemap read once after the upgrade, 95,780 to 96,171 pages, 2 sitemaps failed on the source site (connection reset, timeout) and were reported, rc 1. 2nd: 19 s, the 2 failed sitemaps retried, `complete: true`, no errors, rc 0. Both: "GameDock está al día" (`0.1.0+813a0367ac`). `check-updates-*.json` |

Not run, and why:

- A real download and install from the catalog (#4 "selected supported mirrors download inside the app", #5, and
  #6 "update an installed game with one click"): it means choosing a game from his catalog, using his bandwidth
  and disk, and running its installer under Proton, which his rule forbids during tests. Covered by tests with a
  served archive and a fake installer, and by the cross-branch E2E (`tests/test_redesign_e2e.py`).
- The portal restart against his real session: Slack and Remmina were running as Flatpak apps on that portal.
  The same command revived his portal on 2026-11-10 at 12:47 (the original incident).
- Re-running `prepare` after the repair: with a working portal it would run the VC++ installer through Proton.

## #8 "Recomendada" (installed build `71c317c`, MR !6, updated through `gamedock update`)

| Check | Command | Result |
|---|---|---|
| Satisfactory's page, real data | `realpreview.py --game satisfactory --game-wait 40` at 1100x740 and 1440x900 | "Recomendada" on v1.2.4.0, preselected, Instalar; Fuente "fileditchfiles.st, automática"; v1.2.4.1 (manual only) unmarked on top. |
| Click the newest, manual-only version | `probe8.py` (`probe8.out`) | v1.2.4.1 selected, the chip stays on v1.2.4.0, "Esta versión solo tiene enlaces manuales", Fuente "datanodes.to, abre el navegador", Abrir en el navegador instead of Instalar. |
| No version installs by itself | `probe8b.py` over a copy of the catalog where all 47 Satisfactory versions are manual only and already read (`probe8b.out`) | "Ninguna de las 47 versiones revisadas se instala sola", no chip, Abrir en el navegador, no Instalar; nothing was read from the network (every page was cached). |
