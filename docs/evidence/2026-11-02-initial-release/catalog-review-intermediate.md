# Independent verification of the GameDock catalog review fixes

- **Tested SHA:** `41dbf66e523a377e25856af0d84401a4e74d43ee`.
- **Immutable detached checkout:** `/home/lino/AI/personal/games/apps/worktrees/gamedock/verify-3-catalog-review`.
- **Fix-diff base:** `b0c32b4a98a7406f3852bf297981fd97aee4e2cc`.
- **Verdict: REQUEST CHANGES.** CAT-R1, CAT-R3 and CAT-R4 pass the scoped verification. CAT-R2 is substantially improved but incomplete: two high-confidence P2 / Medium lifecycle/cancellation blockers remain, reproduced below. Neither reproducer establishes the original indefinite body-read hang in this fixed revision.
- **Independent execution:** **115 tests passed** across two non-overlapping scoped invocations; Ruff passed. Five additional finite actual-service probes exited 0 after asserting their expected positive or negative outcomes. No production or test files were changed.
- **Integrity:** all nine changed files matched `git show <tested SHA>:<path>` byte-for-byte before and after the experiments; all five changed production imports resolved inside the exact checkout. HEAD remained the tested SHA and the worktree remained clean.

## Remaining blockers

### CAT-R2a — P2 / Medium: request `sendall()` does not observe cancellation; a selected mirror can delay actual window close

**Locations:** `src/gamedock/catalog_http.py:178–180`, `:196–198`; caller `src/gamedock/downloads.py:188–190`. Reachable untrusted input: article download anchors at `src/gamedock/catalog.py:287–307`, then the explicit selected download at `:395–431`.

Both guarded socket classes set a **full remaining deadline** for `sendall()` and call the blocking implementation once. They do not use the 0.2-second cancellation/deadline polling employed for reads, connect and TLS handshake. A cancel Event set after that call starts cannot interrupt its pending write. The total header deadline is still finite; the remaining defect is cancellation latency and truthful cancellation state, not an indefinitely reset socket inactivity timeout.

**Finite actual-service / real Qt reproduction, with production budgets unchanged:**

1. A real controlled HTTP article contained one automatic direct mirror anchor. Article size was **2,950,143 bytes**, below the 3 MiB article cap; the selected URL was **2,950,043 characters**, with padding in its query and path `/fixture.zip`. The current parser accepts that anchor. The URL and mirror membership came from the actual `CatalogService.details()` response, not a fake CatalogService or a bypassed membership check.
2. A separate loopback TCP mirror advertised a 1,024-byte receive buffer, accepted the connection, did not read the request, and closed after a finite **5-second** hold. The request was large enough to block its actual socket write. Only the test-only loopback-public exception was installed; no send function, budget or cancellation implementation was patched.
3. In the actual MainWindow/CatalogPanel, clicked **Descargar**, waited for mirror acceptance, then called the real `win.close()`. Every owned operation Event was verified set.
4. At **1.2035 seconds after close**, the window was still visible, catalog work was busy, active kinds were `['download']`, and the persisted job was still `downloading`. **60 GUI heartbeat ticks** had fired after close. The mirror was still holding the connection.
5. The window closed only after the peer closed, **4.8559 seconds after close**. The job became **`failed`**, not `cancelled`, with `No se pudo leer 127.0.0.1: [Errno 104] Connection reset by peer`. No `.part` file remained.

**Impact and scope:** an allowed source-provided link, selected normally, can make Cancel/close wait on a pending request write rather than acknowledge the Event within the transport's stated slice bound. This can wait for the peer or the header deadline; the shipped header budget is 30 seconds. The experiment measured a roughly five-second wait, **not** an indefinite wait or a full 30-second wait. It exercised HTTP; the identically implemented TLS `sendall()` has the same code-level omission but was not separately reproduced with a blocked TLS write.

**Narrow fix:** implement cancellation-aware incremental sending for both socket classes, preserving the successfully sent offset and polling cancellation/deadline between bounded waits, including SSL want-read/want-write handling. Do not retry an entire partially sent request with `sendall()` after timeout. A reasonable mirror-URL length cap is additional defense, not a substitute for cancellable writes. Add the real-window-close / non-reading-peer schedule to the tests.

### CAT-R2b — P2 / Medium: deadline/cancel abandons an untracked DNS helper, including for already-cancelled calls

**Location:** `src/gamedock/catalog_http.py:103–126`, particularly thread creation at `:121` before the first `budget.wait()` at `:122`. Public actual-service caller: `CatalogService.details()` → `_fetch_checked()` → `_check_robots()` → `fetch_bytes()` / `check_url()`.

Each resolution starts a fresh daemon Python thread executing blocking `socket.getaddrinfo()`. Deadline/cancel releases the caller, but does not cancel, join, reap or retain ownership of that helper. There is no application-enforced concurrency cap or resolver lifetime bound. An already-set cancel Event also starts a helper before it is checked. The source comment relies on the system resolver eventually finishing; that is not lifecycle management by the application.

**Finite controlled OS-resolver-boundary schedule, using real CatalogService and real MainWindow:**

- Only `socket.getaddrinfo('slow-dns.test', ...)` was replaced with a finite, maximum-eight-second Event gate followed by `gaierror`; no public DNS or public host was contacted. No CatalogService or Qt operation was replaced.
- With the metadata request budget reduced to **0.1 seconds**, four sequential actual `details()` calls returned their expected errors in **0.1008, 0.1009, 0.1009 and 0.1009 seconds**. **Four resolver threads were still alive** after the calls had ended.
- Four further `details(..., cancel=already_set_event)` calls raised cancellation errors immediately but increased the count to **eight live daemon resolver helpers**.
- Restored the production metadata budget for a ninth real details operation in MainWindow, then called the actual close path during that DNS gate. The window correctly closed in **0.2067 seconds** and `catalog_busy` was false, but **nine resolver helpers were still alive** in the process.
- Finally released the fixture gate and explicitly joined those helpers. **Zero owned helpers remained** afterward. This was fixture cleanup, not cleanup provided by production code.

The shipped regression `tests/test_catalog_review_regressions.py:288–320` also releases its resolver gate and joins resolver threads in test teardown. Its passing result therefore does not establish that production owns or drains those helpers after cancellation.

**Impact and scope:** this violates the review's explicit **no abandoned helpers** acceptance criterion and allows pending resolver threads to accumulate across retries while the operation registry reports idle. It does **not** demonstrate a hung Qt close, a live production resolver incident, or that the host's ordinary system resolver runs forever. The injected eight-second delay establishes the lifecycle mechanism under a finite slow-resolver schedule; production resolver timing/NSS configuration was deliberately not investigated outside the allowed fixture scope.

**Narrow fix:** check cancellation/deadline before starting resolution and use genuinely owned abortable resolution, or a bounded helper process with deadline/cancel termination and mandatory reap. Merely marking threads daemon, releasing the caller, or relying on resolver configuration does not meet the no-abandonment requirement. Keep DNS pinning/private-answer rejection intact. Add an assertion before fixture-gate release that cancelled/completed operations have no abandoned resolver helpers.

## Disposition of the four original findings

The original report `/home/lino/AI/personal/games/.tmp/gamedock-build/catalog-review.md` was read completely, **lines 1–392**, including both appendices. It reviewed `6bb86d24ab8b18dddb96fafc50e0e1301b63f1d6`; this report independently evaluates the fixed SHA stated above.

| Original finding | Result at the tested fixed SHA | Actual evidence |
|---|---|---|
| CAT-R1: encoded internal entity expansion | **Fixed in the tested scope.** | Replayed the original **2,179,364-byte** hostile XML body in UTF-16 LE and BE through the real HTTP fetch and `sync_index()`, under 512 MiB address-space / eight CPU-second limits. Both variants rejected the DTD and continued to index one valid control sitemap; no expansion or MemoryError. Maximum RSS was **55,240 / 55,348 KiB**. Also passed tiny encoded-entity, normal UTF-16 and pre-`urlsplit` length regressions. |
| CAT-R2: unbounded trickled reads / cancellation / shutdown | **Partially fixed; remaining blockers CAT-R2a/b above.** | Sub-chunk body cancellation, redirect/header total deadlines, pending TCP connect, stalled TLS handshake, verified TLS reads, transfer deadline/idle limits and actual MainWindow body-trickle close regressions passed. Pending writes and DNS-helper ownership remain incomplete. |
| CAT-R3: retained archive cannot be retried from UI | **Fixed in the tested scope.** | Real-service/offscreen-Qt cancel → retained archive → fresh panel → actual Extraer retry passed. Recoverable disk-space failure → retry passed. A failed download without an archive did not offer extraction. No extraction implementation was mocked for the real cancel/reopen retry. |
| CAT-R4: publication-before-ready crash strands job | **Fixed at the original boundary.** | Actual child forced exit **23** immediately before the real ready update: restart marked failed; public retry adopted the same published directory inode, reconstructed one executable candidate, committed ready and released the owner record, retaining the archive. The suite also exercised UI retry and explicit registration. Additional forced exit **24** after owner recording but before rename recovered by cleaning abandoned staging and re-extracting. Foreign, replaced-inode and member-size-mismatched trees were refused and preserved in the executed checks. |

The owner-record change was not accepted solely from a static read: the original post-publication crash and an earlier record-before-rename crash were both executed in reaped child processes. The explicit foreign-tree control retained its marker and archive. No foreign directory adoption, clobber or deletion was demonstrated.

## Executed verification

### Runtime and import identity

Runtime output: **Python 3.14.4**, **PySide6 6.12.0**, **defusedxml 0.7.1**, **libarchive-c 5.3**, **pytest 8.4.2**. The declared dependency is `defusedxml>=0.7.1,<1`; no installation or editable-package changes were made.

All commands using production code set:

```sh
QT_QPA_PLATFORM=offscreen
PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=/home/lino/AI/personal/games/apps/worktrees/gamedock/verify-3-catalog-review/src
```

`gamedock.archives`, `gamedock.catalog`, `gamedock.catalog_http`, `gamedock.downloads` and `gamedock.ui.catalog` each printed an absolute `__file__` beneath that exact `src/`, both before and after testing. The shared interpreter was `/home/lino/.venv/bin/python`.

### Pytest and Ruff

Working directory for the following commands was the immutable checkout. HOME and XDG data/config/cache/runtime paths were explicitly isolated under each named disposable fixture root, not the user's directories. The first child invocation was launched by a TemporaryDirectory/subprocess wrapper with a **180-second timeout**; its actual argv was:

```sh
/home/lino/.venv/bin/python -m pytest \
  tests/test_catalog_review_regressions.py tests/test_downloads.py \
  tests/test_archives.py tests/test_catalog_ui.py \
  -q -p no:cacheprovider \
  --basetemp=/home/lino/.hermes/cache/scratch/gamedock-fixed-targeted-xx92t1a_/pytest
```

**Result:** exit 0, **98 passed in 37.26s**; measured child wall time **37.667s**. The wrapper used HOME `.../gamedock-fixed-targeted-xx92t1a_/home` and XDG_RUNTIME_DIR `.../gamedock-fixed-targeted-xx92t1a_/run` (0700); other XDG roots were beneath that home.

Additional catalog baseline invocation, with the same explicit Qt/bytecode/import settings and HOME/XDG paths under the second fixture root:

```sh
/home/lino/.venv/bin/python -m pytest tests/test_catalog.py -q -p no:cacheprovider \
  --basetemp=/home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/catalog-tests
```

**Result:** exit 0, **17 passed in 9.25s**. These are the only independently executed pytest files here; no full-suite or coverage-percentage claim is made.

```sh
/home/lino/.venv/bin/ruff check --no-cache \
  src/gamedock/archives.py src/gamedock/catalog.py src/gamedock/catalog_http.py \
  src/gamedock/downloads.py src/gamedock/ui/catalog.py \
  tests/test_catalog_review_regressions.py tests/test_catalog_ui.py
```

**Result:** exit 0, `All checks passed!`.

**Known independent parent observation, not a production finding:** the parent reported a full run at this same frozen SHA of **293 tests: 292 passed, one fixture failure**. At `tests/test_catalog_ui.py:662`, `qtbot.waitUntil(lambda: catalog.jobs and panel.is_busy())` can return the empty list rather than a bool, and pytest-qt raises ValueError. My scoped 98-test run passed; that does not disprove this timing-dependent fixture defect. It was not changed here, is not included among the two production blockers, and is not presented as an independently run full-suite result.

### Additional finite actual-service probes

These commands ran from `/home/lino/AI/personal/games` with the explicit Qt/bytecode/PYTHONPATH settings above. The helpers were created only under the inherited TMPDIR fixture root and removed after verification. Their hashes before removal were:

- `probe_lifecycle.py`: `18b8cb4d6b3019eeb0b1a0b36eb14d3d9623dd31034ad958ba0ae2a72476c361`.
- `probe_content.py`: `fc1e87924c50861da565fb808e52daf37ccfa92dc6c110ca246baf5c9ec49ef8`.

Literal timeout/interpreter/script arguments executed:

```sh
timeout --signal=TERM --kill-after=5s 30s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/probe_lifecycle.py sendall
timeout --signal=TERM --kill-after=5s 25s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/probe_lifecycle.py dns
timeout --signal=TERM --kill-after=3s 20s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/probe_content.py xml
timeout --signal=TERM --kill-after=3s 30s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/probe_content.py recovery
timeout --signal=TERM --kill-after=3s 45s /home/lino/.venv/bin/python /home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz/probe_content.py long-transfer
```

All five returned **exit 0**; no outer timeout fired. The first two asserted the negative schedules documented in the findings; exit 0 does not mean those product behaviors were correct.

The default-budget positive transfer used a real article, selected link and actual `CatalogService.download()`: **34 synthetic bytes over 33.0766 seconds** completed as `downloaded`, with the exact bytes and SHA256 verified. Production limits were unchanged: header budget **30s**, body budget **86,400s**, idle limit **60s**. This confirms that a legitimate continuing body is not universally cut off by the metadata/header budget. It is not a large-file throughput or 24-hour endurance test, and the synthetic PK-prefixed payload was not extracted or executed.

### Network controls preserved

- In a separate direct production-transport check, resolver answer one was a public IPv4 address and answer two was loopback. `open_url('http://rebind.test/x')` refused the second answer with `Destino no público rechazado: rebind.test`: **two resolver calls, zero connect calls**. No external connection was made.
- A mixed public/private resolver answer was rejected. The executed baseline tests also rejected private/loopback/link-local URLs, dangerous schemes, URL credentials and private redirects.
- The effective TLS context still had **CERT_REQUIRED** and **check_hostname=True**. The executed new regressions included rejection of an untrusted certificate, a successful fixture-CA-verified TLS request, and cancellation of a verified TLS read; trust was added only for the fixture CA in that positive TLS test.
- Test loopback exceptions were confined to fixture processes; no production bypass toggle was introduced or enabled.

## Budgets and method boundaries

| Operation/check | Executed budget/schedule |
|---|---|
| Production metadata HTTP request | 30s wall-clock default; individual deadline tests reduced it to 1s. DNS/connect/handshake/header/cancellation assertions passed for their caller outcomes. DNS helper lifecycle remains CAT-R2b. |
| Production post sitemap request | 120s configured; the XML replay was small/fast and did not exercise a full 120s transfer. Response cap 12,582,912 bytes. |
| Cancellation polling | 0.2s socket slice; service regressions assert cancellation under 1s for their tested read/connect/handshake schedules; MainWindow body-trickle close under 3s. Pending send violates that path, CAT-R2a. |
| Transfer body | 24h wall-clock and 60s idle defaults. Separate regressions reduced body budget to 1s and idle limit to 0.5s, and asserted finite failure. Default-body success beyond 30s was independently measured above. |
| Hostile XML | 512 MiB **address space**, eight CPU seconds, 20s outer wall bound. Both original-size encoded bodies were parser-rejected. RSS figures are measured maximum RSS, not the address-space limit. |
| DNS ownership reproduction | Four 0.1s timeouts, four pre-cancelled requests, one actual Qt-close request; resolver gates finite at eight seconds and explicitly released/joined in cleanup. |
| Pending write reproduction | Unmodified 30s header budget; controlled peer held for five seconds; observation at 1.2035s after close; outer wall bound 30s. |
| Crash reproduction | Expected exits 23 / 24, child subprocess timeout 10s, outer recovery probe limit 30s; all children reaped. |

No real source crawl, real game transfer, downloaded executable launch, Proton preparation, Desktop shortcut write or installed-entrypoint change was performed. All Qt windows were **offscreen**, not an X11/Wayland/final visual inspection. No original game, prefix, save, user library or Desktop path was accessed by the fixture workflows.

The reviewed controls do not authenticate publisher bytes or establish commercial-game compatibility. Manual/captcha/premium hosts and universal Proton compatibility remain explicit source/product limits, not vulnerabilities. CAT-R1 remains an internal entity-expansion issue in the original report, **not** an assertion of XXE file reading or RCE. The ownership tests cover the enumerated process-crash schedules, not power-loss durability, malicious same-user filesystem mutation or an exhaustive concurrency proof. No further high-confidence blocker was established in the scoped diff.

## Exact changed-file inventory and complete read coverage

The full fix diff was reviewed, including config/contract changes and the entire newly added regression file; every changed production file was then read completely. For the newly added test file, its complete current content is the full added diff. **Nine changed files, 3,943 current lines; five production files, 2,411 current lines.** Ranges below are inclusive, not search-only coverage.

| Changed path | Change | Complete read range | SHA256 at final integrity check |
|---|---|---:|---|
| `docs/catalog-contract.md` | Modified | 1–82 | `f7e9e50ae04d622b8f417beec9836a29f0db14b3521e3430b15ed8a5c87f223d` |
| `pyproject.toml` | Modified | 1–30 | `b633b55ef7cb1086740991fb0c65a2ce8f419a66bf27be5cbd89ac5282235d41` |
| `src/gamedock/archives.py` | Modified | 1–312 | `99e606c2d4318336638a7355a1c08da058122ae65d451a0829d592e972fad582` |
| `src/gamedock/catalog.py` | Modified | 1–539 | `9101d1b3226a6f7bac5ca7143c2fb6c5f81b40c248edf2d085e424b60dd529b4` |
| `src/gamedock/catalog_http.py` | Modified | 1–336 | `274762f8da84b200c5d04657fe763ca0d906b5fa3b90bba8700d555b56481ec5` |
| `src/gamedock/downloads.py` | Modified | 1–241 | `4090e1bb6fb7be309e0b4115ca1100e0b3e5945ebee4b7811050600474446567` |
| `src/gamedock/ui/catalog.py` | Modified | 1–983 | `9f4a2ace87fcde44fddfde64a7af27ff5f1091c473966fde9aefc09b9639113b` |
| `tests/test_catalog_review_regressions.py` | Added | 1–754 | `70d69a3ce513714cefe9cd47f75178164b21baefa72cca6f11ff5f6c38162f08` |
| `tests/test_catalog_ui.py` | Modified | 1–666 | `9cd4d993dbd004c514dd211465e493efa9fc4416044925be4ab362c010bb1e34` |

Completely read supplemental files: `tests/test_catalog.py` 1–374, `tests/test_downloads.py` 1–347, `tests/test_archives.py` 1–360, `src/gamedock/catalog_store.py` 1–129, `src/gamedock/runtimes.py` 1–135, `src/gamedock/ui/workers.py` 1–103, `src/gamedock/ui/__init__.py` 1–25. Supplemental partial reads, not claimed complete: `ui/window.py` 1–190, 300–439 and 710–812; `service.py` 1–130; `ui/dialogs.py` 1–90, including its PlainText label builder. This was not a fresh audit of the unchanged core runner/library implementation or historical GD-01..GD-05.

### Security / bug checklist disposition

| Area | Scoped disposition |
|---|---|
| SQL, command and template injection | No new high-confidence finding; SQL values parameterized, dynamic update field names are internal constants, no new shell/eval path in this diff. |
| XSS/native rendering | No new finding; source HTML parsed as data, shared labels use PlainText, no source script execution or remote image loading added. |
| Authentication, sessions, CSRF | No native-feature web authentication/session/CSRF surface added; not applicable to these fixes. |
| Authorization/ownership | Selected-link membership and owned archive/executable gates retained; foreign-tree negative tests passed. |
| Races/crash consistency | Original publication crash recovered and inode-bound adoption exercised. No exhaustive interleaving or power-loss proof claimed. |
| Cryptography | Certificate and hostname verification retained. Calculated download SHA256 is byte integrity evidence, not publisher authentication. |
| SSRF/redirect/DNS pinning | Private/mixed/rebinding/redirect controls exercised as above; no bypass identified. Resolver resource ownership is CAT-R2b, not an SSRF bypass. |
| File handling | Real archive traversal/link/type/non-clobber tests passed; new publication ownership and retained-archive recovery exercised. |
| Information disclosure | No additional high-confidence finding; no private credentials or real user data used. |
| Resource exhaustion/cancellation | XML amplification fixed in the exercised cases. Remaining request-write and resolver-helper defects are CAT-R2a/b. |
| Business logic/recovery | Real UI retained-archive retry and original publication-boundary recovery passed; cancellation can still be persisted as failed in CAT-R2a. |

## Cleanup and final integrity

Owned server threads/sockets were stopped and joined, forced-exit children were reaped, and the resolver helpers from the negative schedule were explicitly drained. A final owned-probe process scan returned **`[]`**. Both `/home/lino/.hermes/cache/scratch/gamedock-fixed-targeted-xx92t1a_` and `/home/lino/.hermes/cache/scratch/gamedock-fixed-independent-h4n4hffz` were confirmed absent after cleanup; owned documentation-fetch caches were removed too. Temporary helper files and fixture state are not retained.

`git status --porcelain=v1` was empty and `git diff --exit-code` passed. Final HEAD was again `41dbf66e523a377e25856af0d84401a4e74d43ee`; all nine changed files and all five production import locations matched the tested checkout after execution. One mistyped base-SHA inventory read failed with git exit 128 and was rerun successfully with the exact validated base above; it changed no state. This report is the only retained review artifact. No production/test edit, commit, package installation or external-system write was performed.
