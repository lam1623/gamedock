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
