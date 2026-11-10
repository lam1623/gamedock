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

## How it was verified

- `tests/test_selfupdate.py`: 26 tests over a bare repo plus two clones in tmp (isolated HOME and
  `GIT_CONFIG_GLOBAL`): discovery, `origin/HEAD` and fallback, up to date, available (with version bump and bounded
  commit list), each refusal in check and apply, reinstall on a manifest change, failed reinstall, cancellation and
  timeout of a hung fetch through the `GIT` seam (the hung process is gone afterwards), `GIT_TERMINAL_PROMPT=0`,
  delegation through `GameService` with a real running record.

## Requests for the parent

None yet.
