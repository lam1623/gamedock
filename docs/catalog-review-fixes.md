# Catalog final review fixes (issue #3)

Fixes for the independent review `/home/lino/AI/personal/games/.tmp/gamedock-build/catalog-review.md`
(tested SHA `6bb86d2`), findings CAT-R1 to CAT-R4. Historical GD-01 to GD-05 are untouched and their
tests still pass in the full suite. Ownership follows the "Final review ownership exception" in
`docs/catalog-contract.md`.

| Checkpoint | Commit | Evidence |
|---|---|---|
| Base (contract/dependency only) | `ba352ac` | parent: 269 passed, 93%, Ruff clean |
| RED | `bdda0a9` | 22 new tests: 15 failed for the reported defects, 7 guards passed |
| GREEN | `41dbf66` | scoped suite 115 passed; full suite 293 passed, 93%; Ruff clean |
| Report | this file | see "Gates" |

## CAT-R1: hostile XML in any encoding

**Cause.** `_parse_xml` searched the raw bytes for ASCII `<!DOCTYPE`/`<!ENTITY`, then let ElementTree
auto-detect the encoding. A UTF-16 document hid the declarations from the regex and Expat expanded its
internal entities. The 500-character URL check ran after `urlsplit`.

**Changed functions** (`src/gamedock/catalog.py`)

- `_parse_xml`: `defusedxml.ElementTree.fromstring(data, forbid_dtd=True, forbid_entities=True,
  forbid_external=True)`. The refusal happens inside the parser's doctype handler, so it does not depend
  on the byte encoding. `DefusedXmlException` becomes `GameDockError("XML con DTD o entidades rechazado")`;
  malformed XML still becomes `XML no válido: ...`. The byte regex `_DANGEROUS_XML` is removed.
- `_page_records`, `_post_sitemaps`: `len(loc) > MAX_URL_CHARS` (500) is checked before `urlsplit`. An
  over-long sitemap URL in the index is reported in `errors`; an over-long page URL is skipped, as before.

defusedxml 0.7.1 is the version declared by the parent (`defusedxml>=0.7.1,<1`). Its documented
`fromstring` signature was read from the installed package: `(text, forbid_dtd=False,
forbid_entities=True, forbid_external=True)`; `forbid_dtd=True` is set explicitly because sitemaps never
need a DTD.

**Regressions** (`tests/test_catalog_review_regressions.py`)

- `test_utf16_entity_sitemap_is_refused_through_sync[utf-16-le]` and `[utf-16-be]`: a BOM-prefixed
  document under 400 bytes with a DTD and an entity, served by a real local HTTP server through
  `sync_index()`. RED: `assert (2 == 1)`, the entity-expanded page was indexed. GREEN: the sitemap is in
  `errors`, the next sitemap is still indexed, nothing matching the entity text exists. The 134M-character
  payload of the report is not allocated.
- `test_plain_utf16_sitemap_without_declarations_still_indexes`: a legitimate UTF-16 sitemap still works.
- `test_overlong_loc_is_dropped_before_url_splitting`: records every length passed to `catalog.urlsplit`.
  RED: `assert ([40, 39, 39, 638, 43, 43] and 638 <= 500)`. GREEN: no string over 500 reaches it.
- The existing ASCII entity test `test_hostile_xml_entities_are_refused_and_do_not_crash` still passes.

## CAT-R2: wall-clock budgets and real cancellation

**Cause.** The transport only had socket inactivity timeouts (20 s metadata, 30 s download).
`response.read(64 KiB)` and the header `readline` keep calling `recv` until full, so a host sending one
byte per second never trips the timeout and never returns control to a cancellation check. `details()`
had no Event. `getaddrinfo`, `connect` and the TLS handshake were also uncancellable.

**Design** (`src/gamedock/catalog_http.py`). The stack is still urllib + http.client; only the socket
layer under them changes.

- `Budget(seconds, cancel)`: one wall-clock deadline plus the caller's `threading.Event`, shared by every
  phase of one logical request. `left()` raises `Cancelled` (not a `GameDockError`) when the Event is set
  and `TimedOut` (a `GameDockError`: `"<host>: tiempo de espera agotado"` or `"<host> dejó de enviar
  datos"`) when the deadline or idle limit passes. `wait()` caps each blocking wait at `SLICE = 0.2 s`.
  `extend(seconds, idle=...)` starts a new phase.
- `_resolve`: checks the budget before spawning, runs libc `getaddrinfo` in a fresh owned Python interpreter, and waits with `communicate` in budget slices. On every exit it terminates a remaining child, escalates to kill if needed, and reaps it. There is no abandoned daemon resolver. JSON results are decoded back to address tuples and undergo the unchanged public-address checks before the pinned connect. `_start_resolver` is a private test seam, not a user security toggle. No shell, executor or forked Qt interpreter is used.
- `_connect`: non-blocking `connect_ex` to the validated address, polled with `selectors` in slices.
- `_GuardedSocket` / `_GuardedSSLSocket`: `recv_into`/`recv` set the socket timeout to the next slice and
  repeat the call after a slice timeout, checking the budget each time. A timed-out plain `recv_into` has
  no side effect; an SSL read or handshake that times out is a `WANT_READ` and OpenSSL requires the same
  call to be repeated. The parent follow-up also routes plain/TLS `sendall` through sliced partial writes, so even backpressured request headers observe cancellation.
- `_HTTPSConnection.connect`: wraps with `do_handshake_on_connect=False` and runs `do_handshake` in
  slices. The context comes from `_tls_context()`, which is `ssl.create_default_context()` (CERT_REQUIRED,
  hostname check, system CAs) with `sslsocket_class = _GuardedSSLSocket`. No verification option changed.
- Handlers build their connection with the request's budget; `_Redirect.redirect_request` validates each
  hop with that budget (`check_url(target, req.budget)`) and copies the budget to the new request, so all
  hops share one deadline and Event. Every connect still goes to an address returned by the same
  validated resolution (`_public_addresses` → `_safe_connect`), so there is no re-resolution gap.
- `open_url(url, *, budget=None, headers=None)` and `fetch_bytes(url, limit, *, cancel=None,
  seconds=None)` replace the old `timeout` keyword (internal helpers only; no caller outside the catalog).

**Budgets**

| Work | Budget | Where |
|---|---|---|
| robots.txt, article, Pixeldrain info, MediaFire page | 30 s total each (`METADATA_BUDGET`) | `catalog_http.fetch_bytes` |
| one sitemap (≤ 12 MiB) | 120 s total (`SITEMAP_BUDGET`) | `catalog.sync_index` |
| payload: DNS, connect, TLS, redirects, headers | 30 s total (`HEADER_BUDGET`) | `downloads.transfer` |
| payload body | 24 h total (`TRANSFER_BUDGET`) and 60 s without a byte (`IDLE_LIMIT`) | `downloads.transfer` |
| any phase after cancel | ≤ 0.2 s to notice (`SLICE`), then the worker unwinds | `catalog_http.Budget.wait` |

A legitimate large transfer is therefore no longer limited by the 20/30 s figures; it fails only after
24 hours or after 60 seconds with no data at all.

**Callers.** `CatalogService.details(entry_id, cancel=None)` (the approved optional Event; a cancel is
reported as `GameDockError("Cancelado")`). `_check_robots`/`_fetch_checked` pass `cancel` and `seconds`.
`sync_index` turns a cancel during the index or a sitemap into `errors=["Cancelado"]` and stops.
`downloads.resolve(url, cancel=None)` passes the Event to provider resolution; `downloads.transfer`
uses the header and body budgets above. `downloads.Cancelled` is now `catalog_http.Cancelled`
(re-exported, same name for `archives` and `catalog`). UI: `CatalogPanel._load_details` passes its
operation Event to `details`. `ui/window.py` is unchanged: its close path already waits for `idle`.

**Thread ownership.** No QThread is terminated; `MainWindow.closeEvent` still sets every Event and waits
for `CatalogPanel.idle`. No executor is used. The only lookup helper is the owned, cancellable and reaped resolver process above.

**Regressions** (each with a finite server or socket that the test stops)

- `test_details_cancel_interrupts_a_sub_chunk_trickle`: article trickled one byte per 0.1 s (~12 s).
  RED: `details()` had no `cancel`. GREEN: returns within 1 s of cancel, entry not marked loaded.
- `test_metadata_budget_bounds_partial_headers_after_a_redirect`: a 302 to a hop that sends a status
  line and then one header byte per 0.1 s (~8 s). RED: 8.0 s. GREEN: under 2.5 s with a 1 s budget.
- `test_slow_dns_resolution_is_bounded_and_cancellable`: the original RED held `getaddrinfo` for 6 s. The final test holds a real helper process for 6 s, verifies timeout under 2.5 s and cancellation under 1 s, and asserts every helper already terminated/reaped before fixture cleanup. `tests/test_catalog_resolver_lifecycle.py` also verifies pre-cancelled and expired operations spawn no helper, and successful real OS resolution reaps its process.
- `test_slow_tcp_connect_is_bounded_and_cancellable`: a real listener with a full accept queue (the
  fixture proves a plain connect hangs first). RED: 20.0 s (the old inactivity timeout). GREEN: deadline
  under 2.5 s, cancel under 1 s.
- `test_stalled_tls_handshake_is_bounded_and_cancellable`: TCP server that never sends a ServerHello.
  RED: 6.0 s (until the fixture hung up). GREEN: deadline under 2.5 s, cancel under 1 s.
- `test_download_cancel_interrupts_a_sub_chunk_trickle`: 80-byte body at one byte per 0.1 s. RED: not
  finished 5 s after cancel. GREEN: `cancelled` within 1 s, no `.part` left.
- `test_a_legitimate_transfer_outlives_the_metadata_and_header_budgets`: with 0.5 s metadata and header
  budgets, a 1.5 s body completes as `downloaded`.
- `test_the_explicit_transfer_budget_ends_an_endless_trickle`: body budget 1 s. RED: did not raise.
  GREEN: `failed`, no `.part`, under 2.5 s.
- `test_a_stalled_transfer_fails_after_the_idle_limit`: one byte then a 6 s pause, idle limit 0.5 s.
  RED: did not raise. GREEN: under 2 s.
- `test_real_main_window_close_is_prompt_over_trickled_download_and_details`: production `MainWindow`,
  `CatalogPanel`, `CatalogService`, `GameService` and HTTP transport over a real local server; a selected
  download and a second entry's details both trickle (~13 s and ~12 s). `win.close()` keeps the window
  visible until the workers acknowledge. RED: `waitUntil timed out in 3000 milliseconds`. GREEN: closed
  within 3 s (the whole test call took 0.42 s), no operation left, job `cancelled`, no `.part`.
- `test_untrusted_tls_certificates_are_still_rejected` (self-signed fixture certificate →
  `CERTIFICATE_VERIFY_FAILED`), `test_default_tls_context_still_requires_verified_certificates`, and
  `test_verified_tls_reads_are_bounded_and_cancellable` (fixture CA trusted only in that test: a normal
  article succeeds over verified TLS, a trickled one is cancelled within 1 s). The last two were added
  with the GREEN commit, not in the RED checkpoint.
- Existing SSRF/redirect tests in `tests/test_catalog.py` (private, loopback, rebinding, odd schemes,
  credentials, private redirect hops) pass unchanged.

## CAT-R3: retry extraction from the kept archive

**Cause.** The backend already retried `cancelled`/`failed` extractions from the kept archive, but the
UI enabled Extraer and accepted the click only for `downloaded`.

**Changed functions** (`src/gamedock/ui/catalog.py`): new module function `_extractable(job)`: `downloaded`,
or `cancelled`/`failed` with a non-empty `archive_path`. Both `CatalogPanel._sync_job_actions` (button
predicate) and `CatalogPanel.extract_selected_job` (action guard) use it. Live operations still block
the button. A failed or cancelled *download* has no `archive_path` and stays without Extraer. The
backend (`_owned_archive`, the atomic claim in `extract`) remains the authority. No label or string
changed; Ficha consultada / Solo índice and the accessible navigation are untouched.

**Regressions** (real `CatalogService` and `GameService`, real libarchive, real button clicks)

- `test_ui_retries_extraction_after_a_real_cancel_and_after_reopening`: a 6,001-entry ZIP; click Extraer,
  wait for a real progress signal, click Cancelar. RED: `assert False` on Extraer enabled after the
  cancel. GREEN: enabled; a new panel over a fresh `CatalogService` also enables it, and the click
  reaches `ready` with one executable and Agregar a biblioteca enabled.
- `test_ui_retries_extraction_after_a_recoverable_failure`: a transient low-free-space preflight makes
  the job `failed` with the archive kept. RED: `assert False`. GREEN: retry reaches `ready`.
- `test_ui_never_offers_extraction_for_a_failed_download_without_an_archive`: guard.

## CAT-R4: crash between publication and the ready commit

**Cause.** `extracted/` was renamed into place before executable discovery and the `ready` update. A
crash in between left a complete tree that the restart reconciliation marked `failed`, and the retry
refused it unconditionally.

**Changed functions** (`src/gamedock/archives.py`, `src/gamedock/catalog.py`)

- `archives._record_owner` (called by `extract_archive` after the staging tree is complete and before
  the rename): writes `<job>/.extract-owner.json` with the job directory name, the archive name, size and
  `st_mtime_ns`, and the staging directory's `st_dev`/`st_ino`, via an `O_EXCL|O_NOFOLLOW` temp file,
  `fsync`, `os.replace` and a directory `fsync`. After the rename the job directory is `fsync`ed, so the
  rename is durable before `ready` is committed. Any failure before publication removes the staging tree
  and the record.
- `archives.adopt_published(archive, job_dir, cancel)`: returns `extracted/` only if it is a real
  directory, the record is not a symlink, the record equals the current job, archive identity and the
  directory's inode, and a header-only pass over the archive finds every member at its canonical path
  (no symlinked component) with the declared type and size. Otherwise `None`.
- `archives.release_publication(job_dir)`: removes the record after `ready` is committed.
- `CatalogService.extract`: after the atomic claim, `adopt_published(...) or extract_archive(...)`, then
  the usual executable discovery and `ready` update. Adoption runs inside `extract()`, which the UI always
  calls from its worker thread; `_reconcile` (called by `list_jobs`/`get_job`) does no validation.

**Foreign-tree policy.** Nothing in `extracted/` is deleted, renamed or overwritten by recovery. A tree is
adopted only when it is the exact inode this job renamed into place and still matches the archive. A
directory without a record, a copy with the same content, a tree whose member types/sizes changed, or a record that
names another job or archive is refused with the existing message `Ya existe una carpeta extraída para
esta descarga; no se sobrescribe` and left as found. The archive is never touched.

**Regressions**

- `test_crash_after_publication_is_recovered_by_a_ui_retry_without_redownloading`: a real child process
  runs the production `extract()` with only `_update_job(status='ready')` replaced by `os._exit(23)`
  (the report's fault injection). Exit 23, published tree present; a fresh `CatalogService` reconciles
  the job to `failed` with no executables. RED: Extraer disabled (`assert False`). GREEN: the real panel
  enables Extraer, the click reaches `ready` with the executable under `extracted/`, the executable's inode
  is unchanged (adopted, not re-extracted), the archive and SHA256 remain, and Agregar a biblioteca
  registers the game through `GameService`. No network is involved.
- `test_a_replaced_published_tree_is_never_adopted`, `test_a_published_tree_that_no_longer_matches_the_archive_is_never_adopted`,
  `test_a_foreign_extracted_dir_without_an_owner_record_is_untouched`: refusal with the foreign tree intact.

## Early worker gates (historical; superseded by the parent gate below)

Commands run from the worktree with `/home/lino/.venv/bin/python` (3.14.4), `QT_QPA_PLATFORM=offscreen`,
`PYTHONPATH=src`, inherited `TMPDIR`.

```
pytest tests/test_catalog_review_regressions.py tests/test_catalog.py tests/test_downloads.py \
       tests/test_archives.py tests/test_catalog_ui.py -q
115 passed in 47.32s

pytest tests -q --cov=gamedock --cov-report=term-missing
293 passed in 79.64s; TOTAL 4372 statements, 321 missed, 93%
(archives 90%, catalog 92%, catalog_http 92%, downloads 90%, ui/catalog 95%)

ruff check src scripts tests
All checks passed!
```

The 24 regressions passed in three consecutive runs (20.67 to 20.83 s each). After the runs no fixture
process or resolver thread remained; scratch state lived under pytest's `tmp_path` in `TMPDIR`.

## Parent completion and final gate

The bounded implementation unit reached its 30-minute limit while finishing follow-ups. Its missing final JSON envelope is not counted as successful completion. The parent read the committed/dirty checkpoint, completed the minimal pending fix, and independently exercised all final changes.

- `06fb87a` / `9ad97dd`: late RED/GREEN for redirect-response memory, validated-address fallback, slow-consumer idle accounting and a boolean-only pytest-qt wait predicate.
- `7e339bc` / `8877ef5`: parent RED/GREEN for a backpressured outgoing request. Both plain and verified TLS writes now preserve sent offsets and poll the existing deadline/cancel through bounded partial writes.
- `b0b3396` / `bd48afd`: parent RED/GREEN for resolver ownership. Pre-cancelled work no longer starts lookup helpers, and live lookup helpers terminate/reap on cancellation or timeout. The resolver test's OS boundary moved to a real child; cleanup is asserted before fixture teardown.
- Parent at `bd48afdcbf2ba72b3d1f9c004646a56258a39efd`: **300 passed in 92.51 s**, **93% coverage** (4,390 statements, 326 missed), Ruff clean. This supersedes the early self-reported gate above. Stable installation/native desktop and final independent lifecycle review are separate remaining delivery gates at the time of this record.
- Parent real-service Qt trickle-close replay at `8877ef5`: **0.069 s**, persisted `cancelled`, zero partial files; the same shortened finite replay before fixes took **3.32 s** and was still open/busy at **1.503 s**.
- Parent public HTTPS metadata check at `41dbf66`: real sitemap index, first 995-record post sitemap, actual selected Satisfactory article and seven published links; tiny UTF-16 LE/BE DTDs rejected. No commercial game was transferred or launched.

## Compatibility

- Public `CatalogService` API: unchanged except the approved optional `details(entry_id, cancel=None)`.
- Internal helpers changed signature: `catalog_http.open_url(url, *, budget=None, headers=None)`,
  `catalog_http.fetch_bytes(url, limit, *, cancel=None, seconds=None)`, `catalog_http.check_url(url,
  budget=None)`, `downloads.resolve(url, cancel=None)`. Nothing outside the catalog modules calls them.
- `tests/test_catalog_ui.py`: the fake backend's `details` accepts the new optional `cancel`.
- No new dependency beyond the parent's declared `defusedxml`. The TLS fixture tests use the
  `cryptography` package already present in the shared venv; they skip if it is missing.
- New on-disk file: `<data>/catalog/jobs/<job>/.extract-owner.json` exists only between publication and
  the `ready` commit (or after a crash in that window). No schema change.

## Prior limits that changed

These statements in older documents are no longer current:

- `docs/catalog-backend-handoff.md`: "XML with `DOCTYPE`/`ENTITY` is refused before parsing" was a byte
  regex that UTF-16 bypassed. Now the parser refuses DTDs, entities and external references in any encoding.
- `docs/catalog-backend-handoff.md`: "an existing `extracted` directory is never touched" still holds, with
  one addition: this job's own tree, proven by the owner record, is adopted on retry (read only).
- `docs/catalog-ui-handoff.md`: "Extraer only for `downloaded`" is now: `downloaded`, or `cancelled`/`failed`
  with a kept archive.
- `docs/catalog-ui-handoff.md`: "`details` ... take no cancel Event, so a hung network `details()` keeps the
  window open ... until the backend's own timeout returns" is no longer true: `details` receives the
  operation Event and every request has a wall-clock budget, so close completes within about one slice
  after the workers see the Event.
- Review report CAT-R2 timings (30.5 s still open, 32.1 s to close) describe `6bb86d2`, not this branch.

## Remaining limits

- The OS lookup itself remains a blocking libc call, but it lives only inside a fresh owned process. Cancellation/expiry terminates and reaps that process rather than relying on libc/NSS returning. Tests observe helper termination before releasing their fixture.
- Outgoing header backpressure was reproduced by the parent with an owned socket pair and is fixed by sliced partial writes. It is not assumed that an arbitrary mirror URL fits a socket send buffer.
- Adoption checks member presence, type and size, not file content hashes; content is trusted because the
  inode proves it is the tree this job wrote. A local process that edits files in place keeping sizes
  would not be detected. Hashing every byte was not added on purpose (it would be a second full read).
- If the process dies after `ready` is committed but before the record is removed, a stale
  `.extract-owner.json` stays in the job directory; it is ignored because `extract()` returns early for
  `ready`/`registered` jobs.
- Unchanged from before: no resume for downloads, manual/captcha/dead mirrors stay manual, a download or
  extraction is not proof that a game runs, and the SHA256 is a digest of received bytes, not publisher
  authentication.
