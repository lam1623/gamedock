# GameDock release review fixes (GD-01 .. GD-05)

Branch `fix/2-release-review`, based on parent integration `ce4611e`. Source report:
`.tmp/gamedock-build/review.md` (independent release review). Public `GameService` API,
CLI (`_run ID` included), UI, `pyproject.toml` and parent-owned tests are unchanged.

## Commits

| SHA | Stage | Evidence |
|---|---|---|
| `84fdfff` | RED: `tests/test_review_regressions.py` | 18 failed, 13 passed (failures are the reviewed defects, see below) |
| `ce7ee60` | GREEN: `runner.py`, `desktop.py`, `service.py`, `storage.py`, `tests/test_runner.py`, `docs/backend-handoff.md` | 31/31 regressions; full suite 163 passed, 2 parent integration failures explained below |
| `cad405e` | docs (first round) | — |
| `fac92ad` | RED follow-up: 2 variants the parent reproduced after `ce7ee60` (see "Follow-up") | 6 failed, 3 passed (follow-up selection) |
| `8bc0892` | GREEN follow-up: `runner.py` only | 40/40 regressions; full suite 172 passed, same 2 parent integration failures |
| this document's update | docs | — |

## Commands and results

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests -q
-> 2 failed, 172 passed   (130 original + 3 newer + 40 new + 1 split runner test)

QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest \
  tests/test_service.py tests/test_storage.py tests/test_runtimes.py tests/test_runner.py \
  tests/test_desktop.py tests/test_review_regressions.py -q
-> 129 passed

pytest tests/test_review_regressions.py -q
-> 40 passed   (first round: the 31 then-existing ones passed 3 times in a row)

ruff check --no-cache src/gamedock tests/test_review_regressions.py tests/test_runner.py \
  tests/test_service.py tests/test_storage.py tests/test_desktop.py tests/test_runtimes.py
-> All checks passed!
```

### The 2 remaining failures (parent-owned, not edited)

`tests/test_integration.py` places its fixture executable directly in `tmp_path` and writes
`tmp_path / "actual-argv.json"` from inside the game. `tmp_path` is therefore the game's
installation directory, which is now read-only by default (GD-02). The worker `run.log` shows
exactly that and nothing else:

```
OSError: [Errno 30] Read-only file system: '.../test_generated_desktop_execute0/actual-argv.json'
```

Needed relocation in `local_fixture()` (fixture in its own install subdir, receipt outside it):

```diff
-    exe = tmp_path / "native % fixture.py"
+    install = tmp_path / "install dir"
+    install.mkdir()
+    exe = install / "native % fixture.py"
```

A copy of the file with only that change (kept under TMPDIR, not committed) passes: **2 passed**
(re-run after the follow-up at `8bc0892`: still 2 passed; the unmodified file still fails only with
`OSError: [Errno 30] Read-only file system: '.../actual-argv.json'` in both tests' `run.log`).

## GD-01: concurrent launch reservation and generation-owned updates

- Per-game cross-process `flock` on `<data-dir>/locks/<id>.lock` (O_NOFOLLOW, O_CLOEXEC, id
  validated). Released by the kernel if the holder dies, so it cannot go stale. It serializes
  threads too because flock belongs to the open file description.
- `launch_game` under the lock: reconcile, return the live run if any, otherwise validate,
  reserve a new `generation` (run record + game `running` in one SQLite transaction), spawn the
  default `python -m gamedock --data-dir D _run ID` worker with the private env
  `GAMEDOCK_RUN_GENERATION`, record the worker identity, release the lock, then wait as before.
- `run_game` with that env adopts the generation by compare-and-set (`state == starting`); a
  foreign or superseded generation refuses to start anything. Without it (parent smoke tests,
  bare `_run ID`) it reserves its own generation under the same lock and refuses if a live run
  exists. The env value is removed before the game's environment is built.
- Every later update (`running`, terminal, stale reconciliation) is `Storage.update_owned`:
  a compare-and-set on the generation inside `BEGIN IMMEDIATE`.
- Liveness: worker or game identity alive, or, before hand-off to a worker, the reserving owner
  alive. A starting record is never cleared while its owner lives.
- Preparation holds the same lock for its full duration. A launch during preparation returns
  `failed` immediately ("Hay una preparación en curso…") without spawning or marking the game
  failed; preparation still refuses while a run is live. `remove_game` takes the lock as well.

Regression tests:
- `test_gd01_two_caller_processes_start_only_one_game`: two independent `python -c` caller
  processes synchronized after `_command` (file barrier), real default CLI worker. RED: two
  fixture PIDs `[1872107, 1872109]`. GREEN: one fixture, both results `running`, status
  `running` while it lives, `exited`/0 after it is released.
- `test_gd01_two_caller_threads_start_only_one_game`: same with two threads and a barrier.
- `test_gd01_foreign_or_duplicate_worker_cannot_touch_live_generation`: `_run` with a bogus
  generation, a bare `_run`, and a direct `run_game` during a live launch all fail, start no
  second fixture and leave generation/state/pid untouched. RED: bare `_run` returned 0.
- `test_gd01_starting_record_is_kept_while_its_owner_lives`. RED: reconciled to `failed`.
- `test_gd01_launch_is_refused_while_preparation_runs`. RED: launch returned `running`.
- `test_gd01_direct_run_game_still_works_for_smoke_tests`.

## GD-02: read-only installation directory

- Native Linux with `writable_game_dir=false` (default) runs
  `bwrap --dev-bind / / --ro-bind <root> <root> [--bind <state|userdata subdir of root>] -- exe args`
  (real paths). A userdata/state path equal to the root, or containing it, is refused before
  launch (follow-up, see below); only genuine subdirectories are re-bound writable. The user's view is otherwise identical; nothing is chmodded. Before each launch
  the exact mount spec is probed with `/bin/sh -c 'exit 0'`.
- No `bwrap` (PATH, then `/usr/bin`, `/bin`) or a failing probe raises an actionable
  `GameDockError` mentioning bwrap; the game is not started and writes are never silently granted.
- `writable_game_dir=true` keeps the old direct `[exe, *args]`.
- Windows/Proton: `_proton_env` now puts the install root in `PRESSURE_VESSEL_FILESYSTEMS_RW`
  and omits `_RO` when the outer Flatpak grant is `:rw`; `false` is unchanged (`:ro` + `_RO`).

Regression tests: real write attempts through `GameService.run_game` with a fixture whose
install dir is separate from its output dir.
- `test_gd02_native_default_cannot_write_installation_dir`. RED: `original-marker` written.
  GREEN: not written, `outside` written (`ok`).
- `test_gd02_native_explicit_opt_in_can_write_installation_dir`: both written.
- `test_gd02_without_enforcement_backend_fails_actionably` / `..._broken_...`: error mentions
  bwrap, `launch_game` returns `failed`, no fixture output.
- `test_gd02_windows_inner_runtime_matches_outer_grant[False|True]`. RED: `[True]` failed.
- `tests/test_runner.py::test_linux_game_is_direct_argv_with_cwd` asserted the defect (direct
  argv with the default `false`); it is replaced by a writable opt-in variant and a read-only
  wrapper argv test.

## GD-03: newer VC++ HRESULT

`runner._installer_code` unwraps only `HRESULT_FROM_WIN32` (`0x8007nnnn`, unsigned or signed
int32, nonzero low word) before classification. Other high bits stay failures.

Tests: `test_gd03_classify_hresult_forms` (0x80070666 and its signed form newer, truncated 102
newer, 0x80070BC2 installed, 0x80040666 / 0x10000666 / 0x80070667 / 0x80070005 failed),
`test_gd03_log_parser_keeps_full_hresult`, and
`test_gd03_service_preparation_with_installer_hresult_log`: real `prepare_game` where the fake
installer writes `Exit code: 0x80070666` to the requested `/log` path and exits 102. RED:
status `failed`. GREEN: `prepared`, vc_redist check passed "más reciente"; unrelated 0x80070005
still `failed`.

## GD-04: desktop temporary file

`_write` refuses a final path that is a symlink or not a regular file, reads an existing entry
with O_NOFOLLOW, writes through a unique `tempfile.mkstemp` file (O_EXCL|O_NOFOLLOW) with
`fchmod 0755` + `fsync` on its descriptor, then `os.replace`. Any failure unlinks only that
temporary file and raises `GameDockError`. Legacy `*.desktop.tmp` paths are left untouched.

Tests: `test_gd04_tmp_symlink_never_clobbers_unrelated_target` (victim bytes and 0600 mode
preserved, final is a regular 0755 file, legacy symlink untouched; RED: victim overwritten),
`test_gd04_final_symlink_is_rejected_even_with_marker` (RED: did not raise),
`test_gd04_failed_publication_cleans_its_temporary_file` (RED: raw OSError, temp left),
`test_gd04_existing_owned_regular_entry_is_updated`.

## GD-05: bounded setup timeout

`run_captured(timeout=...)` starts the process with `start_new_session=True`; on expiry it
`killpg`s only that owned group (PID not yet reaped, so the group id cannot have been reused)
and keeps draining at most `DRAIN_GRACE` (2 s) before abandoning the pipe. Output reading uses
a selector so it never blocks past the bound. Without a timeout (games) the process stays in
GameDock's session and is waited for as before.

If output reaches EOF before the leader exits (for example it closes stdout/stderr and keeps
running), the remaining deadline still applies to `proc.wait`; on expiry the owned group is
killed and reaped (follow-up).

Tests: `test_gd05_timeout_kills_owned_tree_and_returns_promptly` (descendant `sleep 8` inherits
stdout; RED: 8.02 s; GREEN: < 3 s, descendant killed, an unrelated `sleep` survives),
`test_gd05_escaped_descendant_holding_stdout_cannot_block_past_bound` (descendant in its own
session keeps stdout; returns within timeout + grace and is not killed by GameDock),
`test_gd05_run_without_timeout_keeps_session_and_waits`.

## Follow-up (parent reproductions after `ce7ee60`)

1. **GD-05, silent leader.** Parent: `run_captured([python, '-c', 'import os,time;os.close(1);
   os.close(2);time.sleep(0.6)'], timeout=0.05)` returned `0` after 0.617 s: EOF ended the drain
   loop and the final `proc.wait()` had no deadline. Fix: wait only for the remaining deadline,
   then `killpg` the owned group and reap. Same reproduction at `8bc0892`: `-9` after 0.052 s, log
   `[tiempo de espera agotado tras 0.05 s]`.
   - `test_gd05_silent_leader_closing_stdout_is_bounded_and_owned_group_killed` (leader sleeps
     3 s silently, timeout 0.2 s). RED at `fac92ad`: returned `0` (after ~3 s). GREEN: `-9`
     within timeout + grace, unrelated `sleep` survives.
   - `test_gd05_silent_leader_finishing_in_time_keeps_its_exit_code`: a silent leader that exits
     7 before the deadline still returns 7.
2. **GD-02, equal-root mutable path.** Parent: `add_game({'name': 'Owned RO fixture', 'exe':
   install/'game.sh', 'userdata_path': install, 'writable_game_dir': False}); run_game(id)` wrote
   `original-marker` and exited 0, because the userdata `--bind` of the root undid the
   `--ro-bind`. Fix: `runner._check_readonly_paths` (called by `build_command` and
   `build_redist_command`) refuses, when `writable_game_dir=false`, any userdata/state path, and
   for Windows also the prefix, that equals or contains the install root, with an actionable
   «solo lectura» `GameDockError`. Nothing is started; nothing is chmodded.
   - `test_gd02_native_userdata_equal_to_install_root_is_rejected_before_launch`: the parent's
     exact public setup through `GameService`. RED: did not raise (marker written). GREEN:
     `run_game` raises, `launch_game` returns `failed`, no marker.
   - `test_gd02_native_writable_subdirectory_inside_root_still_works`: userdata `<root>/saves`
     is writable, the root itself is not.
   - `test_gd02_windows_readonly_root_cannot_be_overridden_by_mutable_paths[prefix_path|
     userdata_path|state_dir|ancestor]`. RED: all 4 did not raise. GREEN: all refused.
   - `test_gd02_windows_writable_subdirectory_and_opt_in_keep_existing_behavior`: prefix in a
     subdirectory keeps `:ro` root + `:rw` subdir; `writable_game_dir=true` with userdata equal to
     the root keeps the `:rw` grant.

## Remaining constraints

- GD-01: a launch waits at most 15 s for another short critical section (launch/remove), and
  fails immediately during preparation. `update_game` is not locked (as before). Records
  without a generation (written by older builds) keep the old 10 s fresh window.
- GD-02: requires working unprivileged user namespaces for bwrap (verified here, bubblewrap
  0.11.1). Only the installation folder is protected; HOME, /tmp etc. stay writable for the
  game, as designed. No PID namespace: the recorded game PID is the bwrap monitor, alive exactly
  while the game runs, and the exit code is propagated. Setuid helpers inside a native game
  cannot elevate inside the user namespace. With `false`, userdata/state (and the Windows
  prefix) must be outside the install root or a subdirectory of it; equal or containing paths
  are refused, not silently granted. Explicit writable subdirectories are writable by design.
  The parent still has to run the harmless real Proton write attempt for the Windows `true` path.
- GD-05: the bound is timeout + `DRAIN_GRACE` (2 s) whether the leader is still writing,
  silent with closed output, or an escaped descendant holds the pipe. A descendant that escapes
  into its own session is not killed (no broad kills); its later output is not logged. The
  timed-out result is the killed leader's code (-9), reported as a failed installer.
- Parent: relocate the `tests/test_integration.py` fixture as shown above.
