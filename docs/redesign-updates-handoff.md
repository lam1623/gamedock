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

- `tests/test_selfupdate.py`: 26 tests over a bare repo plus two clones in tmp (isolated HOME and
  `GIT_CONFIG_GLOBAL`): discovery, `origin/HEAD` and fallback, up to date, available (with version bump and bounded
  commit list), each refusal in check and apply, reinstall on a manifest change, failed reinstall, cancellation and
  timeout of a hung fetch through the `GIT` seam (the hung process is gone afterwards), `GIT_TERMINAL_PROMPT=0`,
  delegation through `GameService` with a real running record.

## Requests for the parent

None yet.
