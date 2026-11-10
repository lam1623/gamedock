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

- `tests/test_sandbox.py` (M1 part): 18 tests over a fake host (dead mount revived only after unmount and restart),
  fallback to `fusermount`, missing tools, failed steps, recheck window, healthy and missing mounts untouched.

## Decisions

- Backend messages are Spanish only, like every other `GameService` message; the UI translates by check `name` /
  `action` where it keeps English strings.

## Requests for the parent

None yet.
