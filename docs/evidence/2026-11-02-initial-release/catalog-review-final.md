# GameDock final independent HTTP lifecycle follow-up

- **Tested SHA:** `bd48afdcbf2ba72b3d1f9c004646a56258a39efd`.
- **Immutable checkout:** `/home/lino/AI/personal/games/apps/worktrees/gamedock/verify-3-catalog-owned-dns`.
- **Reviewed follow-up diff:** `41dbf66e523a377e25856af0d84401a4e74d43ee..bd48afdcbf2ba72b3d1f9c004646a56258a39efd`.
- **Verdict: APPROVE the scoped lifecycle follow-up.** Both original follow-ups **CAT-R2a and CAT-R2b are fixed in the exercised paths**, not merely documented. No high-confidence remaining blocker was reproduced in this diff and its HTTP callers.
- **Independent execution:** **50 tests passed** in two non-overlapping invocations; five additional finite probe invocations exited 0; scoped Ruff exited 0. No outer timeout fired. These are my results, not the parent's full-suite results.
- **Integrity:** all **53 tracked files** matched the tested commit's Git blob identities before testing and remained byte-identical afterward. HEAD remained the exact tested SHA; tracked/index diffs and worktree status were clean after cleanup.

This is an HTTP ownership/cancellation follow-up for the private native application, not a fresh whole-application audit or installed-release approval. The complete earlier `catalog-review-fixed.md` was read, lines 1–196. Its CAT-R1/R3/R4 conclusions are prior context; the current focused invocation also executed their existing regression cases, without expanding this review into unrelated features.

## CAT-R2a — cancellable request writes: fixed and actually replayed

**Implementation examined:** `src/gamedock/catalog_http.py:178–222`. `_sendall()` sends at most 64 KiB per attempt, retains the unsent offset, and routes plain and TLS sends through the shared cancellation/deadline checks. The original one-shot blocking `sendall()` under the whole remaining header budget is gone.

### Actual service, actual offscreen MainWindow, non-reading peer

For each HTTP/TLS case, a controlled real HTTP article supplied one large automatic mirror link. `CatalogService.details()` fetched and parsed that article, and the actual selected-link membership check remained intact. The real panel's Download button started the real `CatalogService.download()` / `downloads.transfer()` path. No fake CatalogService, socket send implementation, or production budget was substituted.

The mirror listener advertised a 1,024-byte receive buffer, accepted the connection, and read no application request bytes. Its hold was finite, at most eight seconds. In the TLS case it completed a real TLS handshake first; only that fixture certificate was added to the otherwise verifying client context. Test-process-only loopback permission enabled these local connections.

Before close, a live Python stack inspection found the real `_sendall()` still pending, with **2,229,257 bytes remaining**, on the named guarded socket, after a further 0.35-second non-reading hold. Its actual socket timeout was **0.2 seconds**. The database job was still `downloading`.

| Replay | Article bytes | Selected URL characters | Guarded socket observed | Actual window close latency | Persisted result |
|---|---:|---:|---|---:|---|
| HTTP | 2,950,145 | 2,950,039 | `_GuardedSocket` | **0.064267 s** | `cancelled` |
| Verified TLS | 2,950,146 | 2,950,040 | `_GuardedSSLSocket` | **0.076066 s** | `cancelled` |

Both articles were below the unchanged 3 MiB article cap. The unchanged header budget was **30 seconds**. Calling the actual `win.close()` set every owned operation's cancel Event. Each window closed with the panel no longer busy **while the peer was still holding its connection**, before fixture release/peer closure. Both jobs were `cancelled`, not `failed`; neither left a `.part` file or an archive path. This directly replays the original blocker and establishes that acknowledgment did not depend on peer closure.

### Partial-write retry correctness

A separate positive probe used the actual plain/TLS guarded socket classes with a 4,096-byte send buffer. The receiver read nothing for **0.65 seconds**, more than three normal transport slices, then resumed reading. Each sender successfully transmitted **1,048,576 bytes**, with exact byte equality and no duplicate trailing bytes:

- Plain: **0.653891 s**; TLS: **0.653587 s**.
- SHA256 in both cases: `fbbab289f7f94b25736c58be46a994c441fd02552cc6022352e3d86d2fab7c83`.
- The TLS sender used the production guarded class and certificate/hostname verification with only the fixture certificate trusted.

Thus the observed fix handles both cancellation under real request backpressure and successful continuation after partial/timed-out writes; it is not an unsafe whole-request retry.

## CAT-R2b — resolver ownership and pre-cancellation: fixed and actually checked before fixture release

**Implementation examined:** `catalog_http.py:104–149`. `_resolve()` checks the budget before `_start_resolver()`, owns a fresh Python `Popen`, polls communication under the request budget, and terminates/escalates to kill plus `communicate()` on exit. The abandoned daemon resolver thread is gone. The hostname is a separate argv value to fixed Python code, not shell interpolation.

The independent probe wrapped the real `_start_resolver()` only to retain its actual Popen objects. A successful real OS `getaddrinfo('127.0.0.1', 80, type=SOCK_STREAM)` returned correctly reconstructed address tuples and a reaped helper.

Then the child resolver operation was replaced, in memory only, by a finite eight-second file gate. It wrote a readiness marker and deliberately **ignored SIGTERM**, forcing production's kill/reap fallback. Production spawning, cancellation, communication and cleanup code were unchanged. No public DNS was needed.

| Schedule | Actual result |
|---|---|
| Four already-cancelled real `CatalogService.details()` calls | All returned `Cancelado`; **zero new helpers started**, checked with the real-start wrapper's count. |
| One expired `_resolve()` budget | `TimedOut`; **zero new helpers started**. |
| Four sequential real details calls with a 0.25-second metadata budget | Timed out in **0.553301, 0.551987, 0.552513, 0.552417 s** including cleanup; each held child exited **-9**. |
| Active details cancellation, restored production 30-second metadata budget | Acknowledged in **0.487559 s**, child **-9**, expected cancellation error. |
| Actual MainWindow close during a ready, held DNS operation, production metadata budget | Closed in **0.492602 s**; panel idle; all owned Events set; child **-9**. |

**Crucial ownership assertion:** after every completed held operation, and before creating the fixture release file, the probe checked:

1. `/proc/<owned-pid>` was absent;
2. production had already recorded the Popen return code;
3. `waitpid(pid, WNOHANG)` raised `ChildProcessError` — there was no zombie/waitable child;
4. the helper stdout pipe was closed;
5. no `gamedock-resolve*` thread existed.

The probe deliberately did **not** call `poll()` before these checks: doing so could reap a zombie in the test and falsely credit production. All **seven** observed helpers — one successful lookup plus six held timeout/cancellation lookups — were already reaped, with **zero process entries, zero waitable children and zero resolver threads**, while the release gate was still absent. Only afterward did fixture cleanup touch the release file. The held helpers therefore did not disappear because the test released their gate or their eight-second natural lifetime elapsed.

The shipped pre-cancel test patches parent-process `getaddrinfo`, which alone would not detect a lookup moved into a fresh child. The independent real-start count above supplies the stronger no-spawn verification for this implementation. This is a test-evidence distinction, not a reproduced production defect.

## Other lifecycle controls preserved

- **Redirect bodies:** the executed regression followed a redirect advertising a finite 64 MiB body and passed its assertion that only socket-buffer-scale bytes, at most 16 MiB, were sent before the client abandoned that body. The target article still loaded. `fp.close()` occurs before redirect validation/following at `catalog_http.py:306–313`.
- **Address fallback:** the real local backlog fixture passed, falling through to a subsequent validated address. The test used a **0.5-second per-address limit** and five-second metadata budget, asserting success under three seconds. It does not establish a measured ten-second production fallback latency; production's limit remains ten seconds.
- **Idle accounting:** the executed regression paused the local consumer for **0.8 seconds**, longer than its test-only **0.3-second idle limit**, and still completed with exact bytes. Caller work no longer consumes host-idle time. Separate stalled/trickling-body deadline and idle regressions passed.
- **TLS:** the focused tests passed default `CERT_REQUIRED` / `check_hostname=True`, untrusted-certificate rejection, fixture-trusted TLS success, bounded/cancellable TLS reads and stalled-handshake cancellation. The independent actual TLS write/continuation cases above also passed.
- **Public-address pinning:** an independent no-network boundary probe returned a public answer at initial validation and loopback at connection-time validation: **two resolution calls, zero connect calls**, rejected. Mixed public/private answers were also rejected with zero connect calls. The positive boundary control observed `_safe_connect()` pass the exact validated literal sockaddr `('8.8.8.8', 80)` to an intercepted `_connect()`; it made **no external connection**. The source does not delegate that connect to a second hostname lookup. Existing private target/redirect baseline tests also passed.
- **Actual read-trickle Qt close:** the current focused regression using the real MainWindow and simultaneous real trickled download/details requests passed. No timing from the parent's separate run is claimed as my measurement.

### Default-budget multi-chunk transfer beyond the 30-second header deadline

A real article's selected link was downloaded through the real service from an owned paced HTTP fixture, with all production budgets unchanged:

- Metadata **30 s**; headers **30 s**; body **86,400 s**; host idle **60 s**.
- Synthetic body **2,162,688 bytes**, sent in 33 chunks with 1.02-second inter-chunk waits.
- Real download duration **32.754453 s**; durable status **`downloaded`**; exact saved bytes and byte count verified.
- SHA256: `47cb6a2436515606d02ef6838d828b972b7a0a5857c3193a22f03ca000e23c89`.
- An observation-only wrapper of `Budget.extend()` recorded `seconds=86400.0`, `idle=60.0` and **86399.99999789009 seconds** remaining immediately after extension. It called the original method without modifying its arguments or behavior.

This verifies the actual header-to-body phase transition and continuing multi-chunk transfer beyond 30 seconds. It is **not** a 24-hour endurance or multi-gigabyte capacity test. The synthetic PK-prefixed fixture was not extracted or executed by this probe.

## Exact executed commands and results

### Environment and runtime

All Python test/probe invocations used `/home/lino/.venv/bin/python`. The tools supplied these exact environment values with `env`:

```sh
HOME=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/home
XDG_DATA_HOME=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/home/data
XDG_CONFIG_HOME=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/home/config
XDG_CACHE_HOME=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/home/cache
XDG_RUNTIME_DIR=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/run
QT_QPA_PLATFORM=offscreen
PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=/home/lino/AI/personal/games/apps/worktrees/gamedock/verify-3-catalog-owned-dns/src
```

The runtime directory had mode 0700. `TMPDIR` was inherited as `/home/lino/.hermes/cache/scratch`. Runtime readback: **Python 3.14.4**, **PySide6 6.12.0**, **pytest 8.4.2**, **cryptography 46.0.7**, **OpenSSL 3.5.5**. No installation or package/configuration edit was made.

Before and after execution, the `__file__` values for `gamedock.catalog_http`, `gamedock.downloads`, `gamedock.catalog`, `gamedock.ui.catalog` and `gamedock.ui.window` resolved under the exact checkout's `src/`.

### Pytest and Ruff

Working directory: the immutable checkout above. These are the literal timeout/interpreter/test argv following the environment prefix:

```sh
timeout --signal=TERM --kill-after=5s 180s /home/lino/.venv/bin/python -m pytest tests/test_catalog_resolver_lifecycle.py tests/test_catalog_review_regressions.py tests/test_catalog.py -q -p no:cacheprovider --basetemp=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/pytest
```

**Exit 0: `48 passed in 38.73s`.**

```sh
timeout --signal=TERM --kill-after=3s 30s /home/lino/.venv/bin/python -m pytest tests/test_catalog_ui.py::test_cancel_all_sets_every_owned_operation tests/test_catalog_ui.py::test_window_close_cancels_catalog_work_and_waits_for_threads -q -p no:cacheprovider --basetemp=/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/pytest-ui
```

**Exit 0: `2 passed in 0.17s`.** This also executed the corrected boolean predicate at `tests/test_catalog_ui.py:662`.

Both pytest commands combined stderr/stdout with `2>&1 | tee` into, respectively, `pytest.log` and `pytest-ui.log` beneath the named scratch root, with `set -o pipefail` so logging could not conceal test failure.

```sh
/home/lino/.venv/bin/ruff check --no-cache src/gamedock/catalog_http.py src/gamedock/downloads.py src/gamedock/catalog.py src/gamedock/ui/catalog.py tests/test_catalog_resolver_lifecycle.py tests/test_catalog_review_regressions.py tests/test_catalog_ui.py
```

**Exit 0: `All checks passed!`.**

### Finite independent probes

Working directory: `/home/lino/AI/personal/games`. The temporary helper's SHA256 was `0e7c7dc1b1ee3126ff5d98210b7b80662febe96d99220e6a5cef3f6ec7f493d8` (589 lines). It used assertions for every reported outcome. Literal timeout/interpreter/script argv, under the same environment above:

```sh
timeout --signal=TERM --kill-after=3s 25s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/lifecycle_probe.py dns
timeout --signal=TERM --kill-after=3s 30s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/lifecycle_probe.py writes
timeout --signal=TERM --kill-after=3s 20s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/lifecycle_probe.py partial
timeout --signal=TERM --kill-after=3s 10s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/lifecycle_probe.py pinning
timeout --signal=TERM --kill-after=3s 50s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl/lifecycle_probe.py body
```

Each used `set -o pipefail` and `2>&1 | tee <scratch>/probe-<mode>.log`. All five returned **exit 0**, emitted their successful `probe-complete` record and asserted **zero remaining owned Python threads**. Recorded probe-body elapsed times were **3.438098, 1.712360, 1.644262, 0.003652 and 32.995370 seconds**, respectively. These exclude interpreter/import startup. The scenario measurements above are the relevant inner intervals. No outer timeout fired.

The helper, logs, fixture certificates, local databases and synthetic payloads were removed after aggregation; this report is intentionally the only retained artifact.

## Changed-file read inventory

The complete `41dbf66..bd48afd` diff was read, including every changed line. All **four changed files / 1,956 current lines** were then read completely. SHA256 values below were verified at final integrity checking, not taken from the older report.

| Changed path | Change | Complete read range | SHA256 |
|---|---|---:|---|
| `src/gamedock/catalog_http.py` | Modified | 1–367 | `bf2d977c70872db5f4b449a4984256f08ba228132d12f8272bdfbab545076807` |
| `tests/test_catalog_resolver_lifecycle.py` | Added | 1–57 | `523a9fe42bcc1c0a65b35ea36d2fa1415c21d26216b1aacfae2dc29f6cde38fd` |
| `tests/test_catalog_review_regressions.py` | Modified | 1–866 | `0b443c52fd8b1c92cc7b45a79a65404a0f5e89f288f36f8dd8ded6e930e0d68b` |
| `tests/test_catalog_ui.py` | Modified | 1–666 | `a501721ffcfec991f38170843c76c1ef766061852332a7f5e46765f2844bb10d` |

Supplemental complete reads: `src/gamedock/downloads.py:1–241`, `src/gamedock/catalog.py:1–539`, `src/gamedock/ui/workers.py:1–103`, `tests/test_catalog.py:1–374`, `pyproject.toml:1–30`.

Supplemental **partial** reads, not claimed complete: `src/gamedock/ui/catalog.py:1–440,620–799,880–959`; `src/gamedock/ui/window.py:730–812`. These include the operation registry, shutdown Event propagation, details/download callers, selected-job cancellation and actual window close guard. The older fixed report and project memory/runbook were also read for context. This inventory does not claim a new audit of unchanged archive/library/runner internals.

## Scoped security / bug checklist

| Area | Disposition in the followed diff/callers |
|---|---|
| SQL, command, template/header injection | No new high-confidence issue. The new helper uses fixed code and separate argv values; HTTP URL control-character rejection and selected-link membership remain. No new shell/eval sink. |
| XSS/native rendering | No rendering implementation changed in this follow-up; no new source-script execution path identified. This is not a fresh whole-UI rendering audit. |
| Authentication | No web authentication endpoint or login bypass added by these lifecycle changes. |
| Authorization/ownership | Real selected-link membership retained; operations own their Events/QThreads, and actual resolver helpers are reaped before idle is reported in the tested close schedule. |
| CSRF | No native-feature web session/CSRF surface added; not applicable to these changes. |
| Races/lifecycle | Finite held-write and held-DNS cancellation schedules passed, including SIGTERM-resistant helpers and successful partial-send continuation. No exhaustive interleaving proof claimed. |
| Sessions | No web session lifecycle introduced by this diff. |
| Cryptography | Default certificate and hostname verification retained and exercised; fixture trust changes were in-memory only. SHA256 records received bytes, not publisher authenticity. |
| Information disclosure | No additional high-confidence finding in the reviewed paths; no credentials or real user data used in probes. |
| Resource exhaustion / DoS | The two original cancellation/ownership blockers are closed by actual execution. Redirect-body discard, finite deadlines and idle checks passed their current fixtures. |
| File handling | Cancelled request writes left no partial/archive; successful synthetic body bytes were exact. Unchanged archive hardening was not re-audited here. |
| Business logic/state | Cancelled writes persisted `cancelled`, rather than the old `failed` peer-reset result. Header/body budgets and consumer-vs-host idle accounting were preserved. |

**No high-confidence remaining vulnerabilities or lifecycle blockers identified in the requested scope.**

## Remaining limits and cleanup

- This reviewer ran the named **50 scoped tests**, not the full suite, and makes no independent current full-suite or coverage-percentage claim. The parent's separate full-suite evidence is not substituted for these executions.
- All Qt runs were **offscreen**. No real UI window, installed-entrypoint check, Desktop integration, real game/prefix/library operation, game execution, public crawl or credential use occurred. Test-library records created by the required regression suite remained inside isolated scratch state.
- The held resolver probes model a slow OS-resolution boundary using real owned child processes. A real local OS lookup was separately executed. This was not a survey of production NSS/DNS timing or a claim of a live DNS incident.
- Actual cancellation timings are measurements of these finite schedules, not a universal 0.2-second shutdown guarantee. DNS teardown intentionally includes the bounded terminate/kill/reap phase, as the measured roughly 0.49-second cancellations show.
- The body probe establishes a genuine 24-hour **configured phase budget** and success beyond 30 seconds, not 24-hour endurance, arbitrary disk capacity or commercial-game compatibility. The address-fallback regression used a shortened per-address fixture limit.
- CAT-R1/R3/R4 and broader product limits remain as recorded in the earlier report, subject to the current regressions passing; this lifecycle follow-up is not a publisher-authenticity, malware-sandbox or whole-product certification.

All owned listeners, connections and server threads were closed/joined; the probes asserted zero remaining owned threads. A final process scan found **no live probe or held-helper process** belonging to the unique scratch root. All observed DNS helper PIDs had already been verified absent/reaped before release.

`/home/lino/.hermes/cache/scratch/gamedock-final-independent-oaju2nxl` was recursively removed after checking it was this review's non-symlink child of the inherited TMPDIR, and confirmed **absent** afterward. No temporary helper/log/fixture state is retained.

Final identity checks used `git rev-parse HEAD`, `git rev-parse 41dbf66`, `git status --porcelain=v1`, `git diff --exit-code`, `git diff --cached --exit-code`, and a Python manifest of `git ls-tree -rz <tested SHA>`: every disk blob was checked against its commit blob ID, with SHA256/line/byte counts compared before and after. All **53** matched; the canonical JSON manifest SHA256 was unchanged at `bab20bea3759ede32dc7303a6594337cbc8d6ce7f45a91cb35f363f9e9067c2f`. After scratch removal, HEAD was again **`bd48afdcbf2ba72b3d1f9c004646a56258a39efd`**, status was empty, and both diff checks exited 0.

No production/test/config/package/Git edit was performed. No failed verification or reproduced blocker remains to report. **The sole retained write is this English report.**
