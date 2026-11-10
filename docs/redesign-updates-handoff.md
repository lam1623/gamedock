# Redesign handoff: updates child, part A (#7 sandbox failure)

Branch `fix/7-sandbox-failure`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-7-sandbox-failure`,
base `4072623` (`feat/4-redesign-base`). Gate child `sandbox`.

## What works

### M1 `src/gamedock/sandbox.py`

- `portal_path()`: `$XDG_RUNTIME_DIR/doc`, default `/run/user/<uid>/doc`.
- `portal_health(*, path=None, stat=None)` returns the contract dict `{"ok", "portal_path", "error", "message"}`.
  ENOTCONN, ECONNABORTED and EIO are unhealthy (`error` = `"<strerror> (errno N)"`); a missing directory is ok with
  a note (flatpak runs without the portal); any other stat error (EACCES...) is ok with a "could not check" note, so
  repair never acts on a mount it could not prove dead.
- `repair_portal(*, path, stat, run, which, sleep, clock, recheck_seconds=5)` returns
  `{"ok", "steps": [{"name", "ok", "detail"}], "message"}`. Healthy or missing mount: no step runs, nothing touched.
  Dead mount: `fusermount3 -u -z <path>` (fallback `fusermount -u -z`), then
  `systemctl --user restart xdg-document-portal.service`, then a bounded re-check (5 s, 0.25 s steps). Steps
  `unmount`, `restart`, `recheck`. Never sudo; commands run without a shell, with a 20 s timeout and the session env.
  On failure the message gives the manual fix in one line.
- Seams: module global `sandbox._stat` (tests replace it) plus keyword arguments; the default command seam
  `sandbox._run` never raises.

### M2 portal check in preparation (`service._prepare_windows`)

- When the record's runtime backend is `flatpak`, a `portal` check follows the `runtime` check and precedes
  every sandboxed step: `{"name": "portal", "passed": bool, "detail": str}` plus `"action": "repair_sandbox"`
  only when it fails. A failed portal skips the VC++ step entirely (flatpak is never started), so the prepare
  message is `Preparación fallida: El portal de documentos de Flatpak no responde en <path>: ... (errno 107) ...`.
- The portal check calls `self.sandbox_health()` (the contract's delegating method), so one seam serves both.
- Native runtimes and Linux games get no portal check. A missing portal passes.
- Checks may carry an optional `action` (the inner `check()` of `_prepare_locked` gained `action=""`).

### M3 classification (`runner.sandbox_failure`)

- `runner.sandbox_failure(output: str | Path, *, max_bytes=64 KiB) -> str | None`: first line showing the sandbox
  failed to start: `^bwrap: `, any line with `Transport endpoint is not connected`, and flatpak's own run errors
  (`error: <ref> not installed`, `error: Failed to execute child process ...`, `error: ldconfig failed`,
  `error: Unable to allocate instance id`, `error: ...bwrap/bubblewrap/document portal...`). ANSI colours are
  stripped, the line is clipped to 300 chars. A `Path` reads only the log's head: a sandbox fails before the game
  prints. Narrow on purpose: `error: shader ...`, wine `err:` lines and UE fatal errors are not sandbox failures.
- VC++ step: when the installer is classified as failed and this run's output (`prepare.log` is rewritten by
  `run_captured` for each run) holds such a line, the failed check is
  `{"name": "sandbox", "passed": false, "detail": "El sandbox de Flatpak no pudo iniciar: <line>",
  "action": "repair_sandbox"}` instead of `vc_redist` / `El instalador de VC++ falló`. Native runtime wording:
  `El sandbox del runtime de Steam no pudo iniciar: <line>`.
- `run_game` (and so `launch_game`, whose result and status come from the worker's `last_error`): a non-zero exit
  whose `run.log` holds such a line records `El sandbox de Flatpak no pudo iniciar: <line>` (flatpak command),
  `El sandbox de solo lectura (bwrap) no pudo iniciar: <line>` (native Linux game under the read-only wrapper) or
  `El sandbox del runtime de Steam no pudo iniciar: <line>` (native Proton). Otherwise the old exit-code message.
- Tests replay the measured line verbatim:
  `bwrap: Can't find source path /run/user/1000/doc/by-app/com.valvesoftware.Steam: Transport endpoint is not connected`.

### M4 diagnose and CLI

- `diagnose_game` returns a new top-level key `"sandbox"` (the `sandbox_health()` dict) for every game, and for a
  Windows record on a flatpak runtime a `portal` check (with `action: "repair_sandbox"` when it fails).
- `gamedock check-sandbox` prints `sandbox_health()` as JSON (exit 0 healthy, 1 dead portal);
  `gamedock repair-sandbox` prints `repair_sandbox()` as JSON (exit 0 when the portal works afterwards).

## How it was verified

- Scoped: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_sandbox.py -q
  -p no:cacheprovider`: 45 passed, 0 failed.
  - M1 (17): fake host (dead mount revived only after unmount plus restart), `fusermount` fallback, missing tools,
    failed steps, recheck window, healthy and missing mounts untouched, default command seam never raises.
  - M2 (4): dead portal fails preparation with `action`, flatpak never started, no `vc_redist` step; healthy and
    missing portal pass; native runtime and Linux games have no portal check.
  - M3 (19): the measured line, ANSI-coloured, flatpak's own errors and `Transport endpoint` are found; game, wine
    and UE errors are not; only the log head is read; VC++ step replay gives `sandbox` / `El sandbox de Flatpak no
    pudo iniciar: <measured line>` and never `El instalador de VC++ falló`; only the current run's output counts;
    `run_game`, `launch_game` (detached worker) and native Proton wording.
  - M4 (5): diagnose `sandbox` key and `portal` check, CLI `check-sandbox` / `repair-sandbox` through `cli.main`.
- RED proof: the M2-M4 tests run against the base `service.py` and `runner.py` (copied to a scratch tree, no stash):
  20 failed, 20 passed (the passing ones are the guard cases that must hold on both).
- Full suite through the gate: `bash docs/evidence/2026-11-10-redesign/run-gate.sh sandbox "$PWD"` on `3d58109`:
  427 passed, 0 failed in 127.5 s (base 382 + 45 new); unit `gdgate-sandbox-134130`.
  `sandbox-result.json` names that gated code head; the docs-only commit holding it follows.
- `ruff check src scripts tests`: All checks passed.
- Live, read-only: `PYTHONPATH=src python -m gamedock --data-dir <scratch> check-sandbox` on his machine returned
  `{"ok": true, "portal_path": "/run/user/1000/doc", "error": "", "message": ""}` (the portal he repaired by hand is
  healthy). Only a stat; nothing was unmounted or restarted.

## Not verified

- `repair_portal` against a real dead FUSE mount: never produced on purpose (it would break his running Flatpak
  Steam session and Satisfactory). The command sequence is the one that repaired it by hand on 2026-11-10.
- Whether AppArmor still denies `fusermount3`'s auto-unmount check on his kernel: the lazy unmount (`-u -z`) is the
  form that worked by hand; a refusal shows up as a failed `unmount` step with the manual commands in the message.
- No UI button yet: the UI child must render `action: "repair_sandbox"` (see requests).

## Decisions

- Backend messages are Spanish only, like every other `GameService` message (no English strings exist in
  `service.py`); the UI translates by check `name` / `action` where it keeps English strings.
- A VC++ step that fails in the sandbox reports a check named `sandbox` (not `vc_redist`), so no UI row can label it
  as a VC++ failure.
- `sandbox_failure` is deliberately narrow (bwrap fatal lines, `Transport endpoint is not connected`, a fixed list of
  flatpak run errors) and scans only the first 64 KiB of one run's log.
- Unknown stat errors (EACCES...) count as healthy-with-a-note: repair never acts on a mount it cannot prove dead.
- `repair_portal` does not refuse while a game runs: it only acts on a dead mount, which no running flatpak game can
  be using.

## Requests for the parent

1. UI child: when a prepare check, a diagnose check or an `Install` record carries `action: "repair_sandbox"`, offer
   a "Reparar sandbox" / "Repair sandbox" button that calls `GameService.repair_sandbox()` in a worker and shows its
   `message`; then offer to retry preparation.
2. UI child: the failed check named `sandbox` (detail `El sandbox de Flatpak no pudo iniciar: ...`) should be labelled
   "Sandbox de Flatpak" / "Flatpak sandbox".
3. Contract note: `diagnose_game` now returns an extra top-level key `sandbox` (the `sandbox_health()` dict); worth
   adding to `docs/redesign-contract.md`.
4. Install child: the pipeline's `preparing` stage can copy `action` from the first failed prepare check into
   `Install["action"]` (the fake already models `action="repair_sandbox"`).


---

# Redesign handoff: updates child, part B (#6 updates)

Branch `feat/6-updates`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-6-updates`,
base `4072623` (`feat/4-redesign-base`), without part A's commits. Gate child `updates`.

## What works

### M1 `src/gamedock/selfupdate.py`

- `checkout_dir(package_dir=None)`: `git rev-parse --show-toplevel` from the package location; None when the
  package is not in a git checkout.
- `default_branch(repo)`: `origin/HEAD` (`git symbolic-ref refs/remotes/origin/HEAD`), fallback `main`.
- `check_app_update(*, cancel=None, repo=None)` returns `UpdateReport["app"]`:
  `{"current", "latest", "available", "can_apply", "reason", "commits"}`.
  - Fetches only `+refs/heads/<branch>:refs/remotes/origin/<branch>` (`--no-tags`, timeout `FETCH_TIMEOUT` 60 s,
    cancellable, `GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`; the credential store still answers).
  - `current` / `latest` are `<pyproject version at that commit>+<10-char sha>`; `commits` holds up to 20 of
    `HEAD..origin/<branch>`, newest first, `{"sha": <10 chars>, "title", "date": <ISO committer date>}`.
  - `available`: the remote has commits HEAD lacks. `can_apply` false with a Spanish `reason` when tracked files are
    dirty (untracked files do not count), HEAD is not on the default branch, HEAD is not an ancestor of the remote
    tip, or there is no `origin`; `reason` is `GameDock está al día` when nothing is new, `""` when it can apply.
  - Unreachable remote: raises `GameDockError("No se pudo consultar el repositorio remoto: ...")`; cancel raises
    `GameDockError("Cancelado")`; a hung fetch is killed with its process group. The checkout is never modified.
- `apply_app_update(service, *, progress=None, cancel=None, repo=None, pip=None)`: refuses (raises, Spanish) when a
  library record has status `running`, then on every `can_apply` blocker; up to date returns `updated: false`.
  Otherwise `git merge --ff-only <fetched tip>`, then `python -m pip install -e <toplevel>` only when
  `pyproject.toml` changed between the old and new HEAD (`deps_changed`). Returns the contract dict
  `{"updated", "from", "to", "deps_changed", "restart", "message"}`. A failed reinstall returns `updated: true,
  restart: false` with the manual command in `message` (the merge already happened; raising would hide it).
  Cancellable until the merge starts; the merge and the reinstall are never cut half-way.
  `progress` receives `{"phase": "check" | "merge" | "deps" | "done", "message"}`.
- `restart_argv()`: `[sys.executable, "-m", "gamedock", "gui"]`.
- Seams: `selfupdate.GIT` (git binary), `selfupdate._pip` / `pip=` (reinstall), `selfupdate.checkout_dir`
  (discovery), `repo=` (explicit checkout).

### M2 `src/gamedock/updates.py`

- `check_all(service, *, progress=None, cancel=None, catalog=None)` returns the contract's `UpdateReport`.
  - Catalog (`auto_refresh_catalog`): `index_age()`; when it is None or older than `catalog_max_age_hours`,
    `sync_index(progress=..., cancel=cancel, incremental=True)`. `refreshed` is true only for a complete sync
    without errors; a sync that returns `errors` or `complete: false` fills `catalog.error`. `age_seconds` is the
    age after the refresh (int), or the age found when no refresh was needed; with the setting off the age is still
    reported and nothing is synced.
  - App (`check_app_updates`): `selfupdate.check_app_update(cancel=cancel)`; off gives `available: false` with
    `reason` "La búsqueda de actualizaciones de GameDock está desactivada" and `current` = package version.
  - Games (`check_game_updates`): `catalog.check_game_updates(service.list_games())`, normalized to exactly the
    contract keys (`game_id`, `name`, `key`, `entry_id`, `current_label`, `new_label`, strings); non-dict items or
    items without `game_id` are dropped.
  - A failing part adds one line to `errors` (`"Catálogo: ..."`, `"GameDock: ..."`, `"Juegos: ..."`, any exception
    type, including the base `NotImplementedError` stubs) and never hides the others. Cancellation is not a
    failure: it raises `GameDockError("Cancelado")`, also when it surfaces inside the catalog sync.
  - `catalog=None` builds `CatalogService(service.data_dir)`, only when a catalog part is on.
  - `progress` receives `{"phase": "catalog" | "app" | "games" | "done", "message": str, ...}`; the catalog's own
    sync progress dicts are forwarded with `phase` renamed to `catalog`.
  - `auto_apply_app_updates` is not acted on here: `check_all` only reports; the caller (UI) decides to call
    `apply_app_update` when the setting is on and `app.can_apply` is true.

### M3 CLI (`cli.py`)

- `gamedock check-updates` prints `GameService.check_updates()` (the `UpdateReport`) as JSON; exit 0, or 1 when
  `errors` is not empty (the report is still printed in full).
- `gamedock update` prints `GameService.apply_app_update()` as JSON (exit 0, also when already up to date); a
  refusal prints `{"error": "<Spanish reason>"}` on stderr with exit 1 (the CLI's existing error path).
- The two parser lines sit before `desktop` and the dispatch before `import-satisfactory`, a few lines away from
  where part A adds `check-sandbox` / `repair-sandbox`, so the two branches merge without a conflict.

## How it was verified

- Scoped: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_selfupdate.py
  tests/test_updates.py -q -p no:cacheprovider`: 53 passed, 0 failed.
  - `tests/test_selfupdate.py` (28): a bare repo plus two clones in tmp (isolated HOME and `GIT_CONFIG_GLOBAL`, one
    clone plays the installed checkout, commits pushed from the other): discovery, `origin/HEAD` and the `main`
    fallback, up to date, available (version bump, bounded commit list), every refusal in check and apply (dirty
    tracked files, another branch, local commits, no remote, a running game), untracked files allowed, reinstall on
    a manifest change through the pip seam, failed reinstall, unreachable remote, cancellation and timeout of a hung
    fetch through the `GIT` seam (the hung process is gone afterwards), `GIT_TERMINAL_PROMPT=0`, delegation through
    `GameService` with a real running record, CLI `update`.
  - `tests/test_updates.py` (25): the contract fake catalog (subclassed for age and failure injection) plus a real
    `GameService` in tmp: full report, refresh only when missing or older than the setting (5 cases), each setting
    off, no catalog built when nothing needs it, one failing part per case never hides the others (4 cases),
    incomplete sync, contract item shape, progress phases and forwarded sync progress, cancel before and during the
    sync, cancel passed to the app check, default `CatalogService(service.data_dir)`, base `NotImplementedError`
    stubs reported, CLI `check-updates`. An autouse guard fails any test that reaches the real git checkout.
- RED proof: the two test files were committed before the code (`f3995ac`: 23 failed + 3 errors of 26;
  `e1f614d`: 22 failed of 22).
- Full suite through the gate: `bash docs/evidence/2026-11-10-redesign/run-gate.sh updates "$PWD"` on `cc7bd88`:
  435 passed, 0 failed in 148.9 s (base 382 + 53 new); unit `gdgate-updates-135343`. `updates-result.json` names that gated code head; the docs-only commit holding it follows.
- `ruff check src scripts tests`: All checks passed.
- `git merge-tree --write-tree fix/7-sandbox-failure feat/6-updates`: the code (including `cli.py`) merges without a
  conflict; only `docs/redesign-updates-handoff.md` conflicts (add/add), because the brief puts each part's handoff
  under the same name.

## Not verified

- No live run against the real checkout `/home/lino/AI/personal/games/apps/gamedock` or its GitLab remote: the brief
  forbids git commands there. Fetching over HTTPS with the credential store and `GIT_TERMINAL_PROMPT=0` is
  untested end to end; a credential failure surfaces as `No se pudo consultar el repositorio remoto: <git's line>`.
- The real `pip install -e` reinstall never ran (pip seam in tests).
- `check_all` against the real grouped catalog: the meta child writes `index_age`, `check_game_updates` and
  `sync_index(incremental=True)` in parallel. On this base `sync_index` has no `incremental` keyword and the grouped
  methods raise `NotImplementedError`, so a real `check-updates` today reports `Catálogo: ...` and `Juegos: ...`
  errors while the app part still works (pinned by a test).

## Decisions

- `check_app_update` raises on an unreachable remote instead of returning a report, so `check_all` can put it in
  `errors`; the app part then carries the reason with `available: false`.
- `apply_app_update` refuses (raises) on every blocker but returns `updated: false` when already up to date.
- A failed `pip install -e` after the merge returns `updated: true, restart: false` with the manual command, rather
  than raising: the checkout has already moved and the user must know it.
- The merge and the reinstall are not cancellable once started; the fetch is.
- The fetch updates only `refs/remotes/origin/<branch>` (`--no-tags`); nothing local is merged, rebased, reset or
  stashed, and untracked files never block an update.
- `check_all` does not apply updates even when `auto_apply_app_updates` is on: it reports, the UI applies.
- No fallback to a full `sync_index()` when `incremental` is missing: the contract defines it, and a silent full
  sync of the whole index would be slow.

## Requests for the parent

1. Integration: `docs/redesign-updates-handoff.md` exists on both `fix/7-sandbox-failure` (part A) and
   `feat/6-updates` (part B) as the brief asks; keep both texts (A first) when merging.
2. UI child: when `auto_apply_app_updates` is on and `UpdateReport["app"]["can_apply"]` is true, call
   `apply_app_update` in a worker, then offer a restart with `restart_argv()` when `restart` is true; show
   `message` when `restart` is false after an update (failed reinstall).
3. Contract: document `progress` payloads (`{"phase", "message"}`; phases `catalog`, `app`, `games`, `done` for
   `check_updates` and `check`, `merge`, `deps`, `done` for `apply_app_update`).
4. Meta child: `sync_index(..., incremental=True)` and `index_age()` are what `check_all` calls; until they land the
   catalog part reports an error.
