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

## How it was verified

- `tests/test_sandbox.py` (M1 part): 18 tests over a fake host (dead mount revived only after unmount and restart),
  fallback to `fusermount`, missing tools, failed steps, recheck window, healthy and missing mounts untouched.

## Decisions

- Backend messages are Spanish only, like every other `GameService` message; the UI translates by check `name` /
  `action` where it keeps English strings.

## Requests for the parent

None yet.
