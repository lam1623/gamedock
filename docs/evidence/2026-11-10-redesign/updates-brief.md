# Brief: updates child (#7 sandbox failure, then #6 updates)

Two issues, two branches, two worktrees, in this order:

- A. Issue #7, branch `fix/7-sandbox-failure`, worktree
  `/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-7-sandbox-failure`, footer `Refs #7`, gate child `sandbox`.
- B. Issue #6, branch `feat/6-updates`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-6-updates`,
  footer `Refs #6`, gate child `updates`.

Both start from the same base. Finish and commit A before starting B; B must not contain A's commits. Read
`docs/redesign-contract.md` and `docs/evidence/2026-11-10-redesign/COMMON.md` first. Your files are the "updates" row
of the ownership table (`settings.py` already exists in the base, owned by the parent; extend it only through a
request). Local test server port: 18743.

## A. #7: a sandbox failure reported as "El instalador de VC++ falló"

Measured 2026-11-10 on his machine: GameDock said `Preparación fallida: El instalador de VC++ falló con código 1`.
The first line of `prepare.log` and of `run.log` was exactly:

```
bwrap: Can't find source path /run/user/1000/doc/by-app/com.valvesoftware.Steam: Transport endpoint is not connected
```

`ls /run/user/1000/doc` failed with ENOTCONN (errno 107): the document portal's FUSE mount was dead (a probe had run
its own `xdg-document-portal` on the shared runtime dir and was killed; AppArmor denied `fusermount3`'s auto-unmount
check, `DENIED ... mount ... rprivate` in the kernel log). Repaired by hand with
`fusermount3 -u -z /run/user/1000/doc` and `systemctl --user restart xdg-document-portal.service`; then
`flatpak run --command=true com.valvesoftware.Steam` exited 0 and the game reached its menu and world.

Milestones:
1. `sandbox.py`: `portal_health()` (stat `$XDG_RUNTIME_DIR/doc`, default `/run/user/<uid>/doc`: ENOTCONN,
   ECONNABORTED or EIO is not ok; a missing directory is ok with a note, since flatpak runs without the portal),
   `repair_portal()` (only when unhealthy: `fusermount3 -u -z <path>` with `fusermount -u -z` as fallback, then
   `systemctl --user restart xdg-document-portal.service`, then re-check for up to 5 s; never sudo; never touches a
   healthy mount). Every command and the stat go through injectable seams; tests never unmount anything.
2. Preparation: when the record's runtime backend is `flatpak`, `_prepare_windows` adds the contract's `portal` check
   before any sandboxed step, with `action: "repair_sandbox"` when it fails, and skips the VC++ step then.
3. Classification: a helper in `runner.py` that finds sandbox failures in captured output (`bwrap:` lines, "Transport
   endpoint is not connected", flatpak's own errors) and returns the line. When the VC++ step or a launch fails and
   the output since that run started holds such a line, the check detail / `last_error` says
   "El sandbox de Flatpak no pudo iniciar: <line>" (English parity where the app keeps English strings), never
   "El instalador de VC++ falló". Tests replay the measured line above.
4. `diagnose_game` includes `sandbox_health()`; CLI subcommands `check-sandbox` and `repair-sandbox` print JSON.

## B. #6: GameDock and its games stay up to date

Facts: the installed app is an editable install of the git checkout `/home/lino/AI/personal/games/apps/gamedock`
(branch `main`, remote `origin` = `https://gitlab.arclightcraft.com/lino/gamedock.git`, credentials from the git
credential store). Never run git commands against that real checkout; tests build their own repositories.

Milestones:
1. `selfupdate.py`: discover the checkout from the package location (`git rev-parse --show-toplevel`), its remote
   default branch (`origin/HEAD`, fallback `main`). `check_app_update(cancel=)`: `git fetch` of that branch with a
   timeout, cancellable, `GIT_TERMINAL_PROMPT=0`; `current`/`latest` as `<pyproject version>+<short sha>`; up to 20
   commits `HEAD..origin/<branch>`; `can_apply` false with a Spanish `reason` when the tree is dirty (tracked files),
   HEAD is not on the default branch, HEAD is not an ancestor of the remote tip, or no remote. `apply_app_update`:
   the same checks plus "a game is running" (any library record with status `running`), then
   `git merge --ff-only`, reinstall with `python -m pip install -e <toplevel>` only when `pyproject.toml` changed
   (report `deps_changed`), return the contract's dict. `restart_argv()`: `[sys.executable, "-m", "gamedock", "gui"]`.
   Tests: a bare repo plus two clones in tmp (one plays the installed checkout), commits pushed between them;
   available/not available, every refusal, a dependency change, cancellation of a hung fetch through the seam.
2. `updates.py`: `check_all(service, *, progress=None, cancel=None, catalog=None)` returns the contract's
   `UpdateReport`, honouring the settings: refresh the catalog with `sync_index(incremental=True)` when
   `auto_refresh_catalog` and `index_age()` is missing or older than `catalog_max_age_hours`; app check when
   `check_app_updates`; game updates through `catalog.check_game_updates(service.list_games())` when
   `check_game_updates`. One failing part goes into `errors` and never hides the others. `catalog=None` builds a
   `CatalogService(service.data_dir)`. The grouped catalog methods are written in parallel by the meta child:
   test against a fake catalog that follows the contract.
3. CLI subcommands `check-updates` (prints the report) and `update` (applies the app update) in `cli.py`.

Finish each branch with the full suite through the gate and ruff; one handoff `docs/redesign-updates-handoff.md`
on each branch (A's covers A, B's covers B); results `docs/evidence/2026-11-10-redesign/sandbox-result.json` (on A)
and `updates-result.json` (on B).
