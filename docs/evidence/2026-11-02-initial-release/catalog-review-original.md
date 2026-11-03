# Independent GameDock catalog integration review

- **Tested SHA:** `6bb86d24ab8b18dddb96fafc50e0e1301b63f1d6`
- **Checkout:** `/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-2-release-review`
- **Verdict: REQUEST CHANGES.** Two high-confidence P1 release blockers and two P2 recovery defects reproduced below. These are new catalog findings, not historical GD-01 through GD-05 findings.
- **Independent checks:** 114 tests passed in 27.98 s; Ruff passed for all eight scoped production files. All eight working files were compared byte-for-byte with `git show <tested SHA>:<path>` after the experiments and matched. The checkout remained clean at the tested SHA.
- **Write scope:** No source, test, real game, prefix, library, Desktop, host-permission or installed-app configuration changes. Disposable fixture data lived under inherited `TMPDIR=/home/lino/.hermes/cache/scratch` and was removed. This report is the only retained review artifact.

## Findings

### CAT-R1 — P1 / High: UTF-16 XML bypasses the DTD/entity rejection and expands a bounded response into very large allocations

**Locations:** `src/gamedock/catalog.py:39`, `:71-81`, `:146-159`; caller `:185-198`.

**Actual path:** `sync_index()` → `_fetch_checked(..., MAX_SITEMAP_BYTES)` → `_page_records()` → `_parse_xml()`. The remote sitemap bytes are untrusted. The supposed DTD/entity ban searches the raw bytes for ASCII `<!DOCTYPE` / `<!ENTITY`, then gives those same bytes to `ElementTree.fromstring()`, which also accepts UTF-16. Encoding the declarations in UTF-16 defeats that byte regex; the parser expands internal entities. The later 500-character URL check does not protect the parser, and is itself after `urlsplit(loc)`, which makes further large allocations.

**Finite reproductions:**

1. In a subprocess limited to 512 MiB **address space** and eight CPU seconds, a UTF-16 sitemap of **2,179,364 bytes**, below the **12,582,912-byte** sitemap cap, was accepted by `_parse_xml()`. It contained an internal entity of 16,384 characters, 8,192 references in one `<loc>`, and a preceding 1,048,576-character comment. The comment keeps amplification below Expat's built-in ratio limit; this is not blocked by modern Expat.
2. The resulting `<loc>` had **134,217,754 characters**. The direct parse reported maximum RSS **301,752 KiB**; the subsequent actual `_page_records()` call returned no records but raised the process maximum RSS to **432,352 KiB**. Runtime: `expat_2.7.4`.
3. A second subprocess served exactly this body through a real controlled HTTP server and called the real `CatalogService.sync_index()`. Requests were `/robots.txt`, `/sitemap_index.xml`, `/post-sitemap.xml`. It hit **`MemoryError` in `urllib.parse._splitnetloc`**, called from `catalog.py:150`, under the imposed 512 MiB address-space cap. The expected-error replay exited 0 after verifying that outcome; maximum RSS was **308,108 KiB**. The cap includes virtual mappings/thread reservations, so this is not a claim that RSS reached 512 MiB.

**Impact:** A small allowed sitemap can impose memory consumption far beyond the response-byte bound and abort the sync; a normal application without the fixture's resource cap is exposed to memory exhaustion. This is internal entity expansion, **not** a claim of external-entity file reading or RCE.

**Narrow fix:** Forbid DTDs/entities in the XML parser independently of encoding, for example a hardened parser configured with `forbid_dtd=True` and `forbid_entities=True`. Alternatively enforce the sitemap's UTF-8 encoding before parsing a decoded string, rejecting unsupported encodings rather than letting ElementTree auto-detect them. Do not rely on this raw ASCII regex or Expat's default amplification ratio. Check URL length before `urlsplit()` as an additional bound, not as the primary XML fix. Add UTF-16 LE/BE entity regressions through `sync_index()`; the current hostile-XML test only supplies ASCII/UTF-8 declarations (`tests/test_catalog.py:202-215`).

**Reproducer:** Appendix A. The HTTP version additionally exercised the real capped fetch and sync call; no public source was contacted.

### CAT-R2 — P1 / High: trickle-fed HTTP bodies defeat cancellation and keep the native window open indefinitely

**Locations:** `src/gamedock/downloads.py:183-204`; `src/gamedock/catalog_http.py:122-155`; uncancellable details caller `src/gamedock/ui/catalog.py:624-655`; shutdown `src/gamedock/ui/catalog.py:316-325` and `src/gamedock/ui/window.py:796-809`.

The network timeouts are socket inactivity timeouts, not absolute operation deadlines. `response.read(CHUNK)` waits to fill its requested amount or reach EOF; `read_limited()` similarly performs a single full-body read. A server sending a byte periodically can keep those reads alive without returning control to the cancellation checks. `details()` receives no cancellation Event at all. MainWindow correctly refuses to destroy live QThreads, but consequently cannot finish closing while these calls remain in the reads.

**Actual backend + Qt reproduction, not a FakeCatalog test:**

- Used the production MainWindow, CatalogPanel, `_Operation`, CatalogService, GameService and HTTP transport. Seeded only a disposable catalog database. The sole transport exception was the same test-only loopback allowance used by the existing tests.
- Started a real selected download of a 128-byte controlled body and a second selected entry's real article-details request. Each server response sent one byte immediately, one byte per second for 32 seconds, then the remainder. Body sizes were far below a download chunk or the metadata limit. Both handlers were finite.
- Called the actual `win.close()`. Verified every owned worker's cancellation Event was set.
- At **30.504 seconds after close**, the window was still visible, `catalog_busy=true`, active kinds were `['download', 'details']`, and the download was still persisted as `downloading`, despite the configured **30-second download** and **20-second metadata** timeouts. A GUI heartbeat had fired **1,528** times: this is a responsive window unable to close, not a frozen GUI thread.
- The window closed only after the controlled servers finished, **32.121 seconds** after close. The final download state was `cancelled` and no `.part` remained.

**Impact:** A slow/untrusted mirror or source response can prevent Cancel/close from completing for as long as it continues trickling. Extending the fixture's finite trickle extends the wait; neither existing timeout bounds it. This violates the explicit bounded cancellation/close contract. It does not require an unsupported host, an archive bomb, or a large download.

**Narrow fix:** Introduce real wall-clock deadlines and cancellation-aware transport for metadata, host resolution and transfers. Use reads that return available data so cancellation is checked between bounded reads; ensure headers/connect/resolution cannot evade the total deadline either. Propagate the existing scan/download Event through resolution/fetch paths, and give details a genuinely bounded network budget even if its frozen public signature stays unchanged. Merely changing `20`/`30`, or setting another inactivity timeout, does not fix a trickle. Preserve the current rule against destroying a running QThread. Add an actual-service MainWindow close regression with a finite sub-chunk trickle; the existing tests send full 64 KiB chunks or use cooperative fake-service gates.

**Reproducer:** Appendix B. No commercial bytes, executable launch or real app state were involved.

### CAT-R3 — P2 / Medium: cancelling extraction makes the preserved archive unretryable in the UI

**Locations:** `src/gamedock/ui/catalog.py:884-902` and `:916-920`; backend retry support at `src/gamedock/catalog.py:440-474`.

The backend intentionally keeps the archive and permits retrying an extraction with status `cancelled` or `failed`. The UI both disables Extraer unless status is exactly `downloaded` and refuses the action in `extract_selected_job()` for every other status. There is no separate retry action.

**Actual-service/Qt reproduction:** Created a ZIP with 4,000 small files and one synthetic MZ executable under the disposable job directory. Clicked the real Extraer button; after an actual extraction progress signal, clicked the real Cancelar button. No extraction function was mocked.

```json
{"phase":"after_real_ui_cancel","job_status":"cancelled","archive_exists":true,"extract_enabled":false,"register_enabled":false,"executables":[],"staging_left":0}
{"phase":"after_ui_reopen","job_status":"cancelled","extract_enabled":false,"register_enabled":false}
{"phase":"explicit_backend_retry","job_status":"ready","executable_count":1,"original_archive_exists":true}
```

Reopening a panel with a fresh CatalogService did not restore an action. Calling the public backend `extract(job_id)` immediately succeeded from the same preserved archive. The existing backend regression already establishes that this retry is intended (`tests/test_archives.py:236-241`), but the fake UI tests do not exercise it.

**Impact:** A routine Cancel during a large extraction strands a valid download in the native workflow. A transient extraction failure, such as insufficient space, has the same UI guard. The user cannot retry from the preserved archive without a programmatic workaround or starting a new download.

**Narrow fix:** Enable and accept extraction for `downloaded` and for `failed`/`cancelled` jobs that have a retained `archive_path`, while continuing to block live owned operations. Change both the button predicate and the method guard. Keep backend ownership validation authoritative. Add real-service UI cancel/retry and recoverable-failure/retry tests.

**Executed command shape:** the common command below, with an inline `CatalogPanel` fixture. The fixture used `TemporaryDirectory(prefix='gamedock-review-retry-', dir=os.environ['TMPDIR'])`, `zipfile.ZipFile`, the real public `extract()` method and real button `.click()` calls. Its owned directory was removed after the test.

### CAT-R4 — P2 / Medium: a crash after extraction publication permanently strands the job

**Locations:** `src/gamedock/archives.py:166-188` (especially `:184`); `src/gamedock/catalog.py:339-375`, `:455-474`.

The extracted directory is atomically renamed into place before executable discovery and the durable `ready` update. If the process dies in that interval, recovery marks the job `failed` but leaves the successfully published `extracted/` directory, while the database still has empty `extracted_dir`/`executables`. A subsequent backend retry refuses that directory unconditionally. Registration is also unavailable because the job has neither ready status nor persisted candidates. CAT-R3's UI fix alone does not repair this case.

**Controlled crash reproduction:**

- Created one harmless ZIP and a normal downloaded job in a disposable database.
- In a finite child process, subclassed CatalogService only to call `os._exit(23)` when `_update_job(..., status='ready')` was about to execute. No extraction, validation, publication or recovery logic was mocked or modified. This places termination exactly after the production publication and before its metadata commit.
- The child exited 23, with the real extracted tree present. A fresh CatalogService then reconciled its dead owner:

```json
{"crash_boundary_exit":23,"after_restart_status":"failed","published_tree_exists":true,"persisted_executables":[],"archive_exists":true}
```

- The public retry raised: **`Ya existe una carpeta extraída para esta descarga; no se sobrescribe`**. Payload and archive were preserved, but no supported API/UI transition could finish the job.

**Impact:** A crash/forced exit at this publication boundary leaves a successfully downloaded/extracted game unusable through the catalog job. This is a persistence/recovery defect, not an archive escape or deletion of unrelated user data. The current recovery test covers abandoned `.staging-*`, not a published tree before the ready commit (`tests/test_archives.py:352-360`).

**Narrow fix:** Make the publication boundary recoverable: durably identify a staging tree as belonging to the job/archive before publishing, and on restart validate and adopt that owned published result, reconstruct candidates, and commit `ready`. Preserve the refusal to overwrite or blindly adopt a foreign/pre-existing directory. Add a forced-termination test at this exact boundary. Do not “fix” it by deleting every existing `extracted/` directory.

**Fault-injection code actually used:**

```python
class CrashAfterPublication(CatalogService):
    def _update_job(self, job_id, **fields):
        if fields.get('status') == 'ready':
            os._exit(23)
        return super()._update_job(job_id, **fields)

CrashAfterPublication(sys.argv[1]).extract(sys.argv[2])
```

The child was invoked with `[sys.executable, '-c', code, str(service.data_dir), job_id]`, `subprocess.run(..., capture_output=True, text=True, timeout=10)`; only its own temporary data root was passed.

## Independent verification and boundaries

### Commands/results

All commands were run with working directory `/home/lino/AI/personal/games`. Production import path was explicitly pinned to the reviewed checkout, rather than an installed or sibling copy:

```sh
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen \
PYTHONPATH=/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-2-release-review/src \
/home/lino/.venv/bin/python - <<'PY'
# Finite inline fixture; TemporaryDirectory(..., dir=os.environ['TMPDIR']).
PY
```

The independent pytest invocation used this prefix, a disposable basetemp under inherited TMPDIR, `-q -p no:cacheprovider`, and these exact test files:

```text
tests/test_catalog.py
tests/test_downloads.py
tests/test_archives.py
tests/test_catalog_ui.py
tests/test_ui.py
=> 114 passed in 27.98s
```

`/home/lino/.venv/bin/ruff check --no-cache` over the eight scoped production paths returned **All checks passed!** No independent coverage percentage is asserted. The parent's full-suite/coverage result was not substituted for an independent run here.

### Additional actual checks

- **Real UI registration boundary passed:** A separate production MainWindow/CatalogPanel used real CatalogService extraction and GameService registration on a tiny synthetic MZ-header ZIP. The job became `registered`, the library entry remained `new`, one game existed, the correct game was selected in Biblioteca, Prepare/Play/Desktop controls were enabled, and repeat registration returned the same ID. No executable was run and no shortcut was written. This proves API/UI registration wiring only, not executable validity or gameplay.
- **Ordinary concurrent extraction was refused correctly:** Held one extraction at a finite gate after it had claimed the job, invoked extraction from a second real service instance, and observed `La descarga sigue en curso`. Releasing the owner produced `ready`; the rejected overlap did not corrupt its state. This is a tested schedule, not an exhaustive concurrency proof.
- **DNS/URL checks:** Controlled resolver answers showed a public first lookup followed by loopback at connect was rejected (`Destino no público rechazado: rebinding.test`) before connection. Mixed public/private answers were rejected. Default validation also rejected IPv4-mapped loopback, integer loopback, `file:` and URL credentials. Production redirect/private-target tests passed. No high-confidence SSRF bypass was identified.
- **Archives:** The real libarchive tests exercised ZIP/7z/ISO and hostile ZIP/TAR traversal, duplicate, symlink/hardlink/device/fifo cases, encrypted input, disk-space checks, cancellation cleanup and registration ownership checks. No high-confidence path escape, arbitrary overwrite or automatic payload execution was identified. RAR success remains unverified; no RAR fixture was available in the existing suite, and none is claimed here.
- All named owned fixture directories (`gamedock-catalog-review-tests-xa3oduv3`, `gamedock-review-slow-2o5rt19d`, `gamedock-review-retry-g814m6h7`, `gamedock-review-transitions-2rma_tnm`, `gamedock-review-register-1tzckqi9`) were confirmed absent afterward. XML subprocess fixtures also used TemporaryDirectory and exited after teardown; HTTP servers and owned child processes were stopped/reaped.

### Explicit limits

- No live public-site crawl or game transfer was performed during this independent review. Source-host availability, dead/manual mirrors, protected WordPress APIs, captcha/premium gates and universal Proton compatibility are not reported as invented code vulnerabilities.
- Native GUI experiments used real PySide6 widgets and workers with `QT_QPA_PLATFORM=offscreen`; they are not a claim of a final X11/Wayland visual inspection.
- The parent's controlled HTTP archive → real ELF → registration → native worker/desktop chain and real Proton write-permission proof were not performed by this reviewer and are **not asserted to have passed**. No real user game/prefix/library/Desktop was altered.
- No external-entity file-read, arbitrary native code execution, or archive traversal was demonstrated. CAT-R1 concerns memory amplification; CAT-R2 concerns unbounded cancellation/shutdown.
- Review and reproduction only: no fixes were applied. The initial deliberately capped HTTP XML experiment exited nonzero with the expected MemoryError; it was repeated with explicit expected-error checking and returned exit 0. Other fixture runs and the scoped suite completed successfully.

### Security checklist disposition

| Area | Disposition |
|---|---|
| SQL/command/template injection | No additional high-confidence finding; SQL values are parameterized, no shell/eval path was found in the scoped integration. |
| Native text/HTML rendering | Catalog labels use the shared PlainText QLabel builder; list/combo values are text. No auto-rendered source HTML/images found. |
| Authorization/ownership/workflow | Mirror membership and extracted-executable ownership checked; recovery workflow defects are CAT-R3/R4. |
| Authentication, session fixation, CSRF | No web server/session/authentication surface in this native feature; not applicable. |
| Race/concurrent operations | Atomic ordinary extract claim checked; crash consistency fails at CAT-R4. No exhaustive interleaving proof is claimed. |
| Cryptography | Download SHA256 is a received-byte checksum, not publisher authentication; no security-token generation issue reported. |
| File handling | Traversal/type/non-clobber checks exercised by real libarchive tests; publication recovery is CAT-R4. |
| SSRF/redirect/DNS | Revalidation and pinned connect reviewed and tested as bounded above; no bypass identified. |
| Information disclosure | No additional high-confidence finding established in this review; no private credentials were used. |
| Resource exhaustion/cancellation | Concrete findings CAT-R1/R2; response byte limits do not prevent either reproduction. |
| Business logic/recovery | Concrete findings CAT-R3/R4. |

## Reviewed-file inventory

### Entire exact production scope, read completely

All line ranges below are inclusive and were read, not merely searched. Total: **8 files, 3,221 lines**. All matched the tested SHA byte-for-byte at the end.

| Path | Complete range |
|---|---:|
| `src/gamedock/catalog.py` | 1–515 |
| `src/gamedock/catalog_http.py` | 1–157 |
| `src/gamedock/catalog_store.py` | 1–129 |
| `src/gamedock/downloads.py` | 1–236 |
| `src/gamedock/archives.py` | 1–226 |
| `src/gamedock/ui/catalog.py` | 1–975 |
| `src/gamedock/ui/catalog_strings.py` | 1–174 |
| `src/gamedock/ui/window.py` | 1–809 |

The `ui/window.py` catalog/navigation/close diff against `ce4611e` was also read in full, in addition to the complete current file.

### Supplemental production/config callers

Read completely: `src/gamedock/service.py` (1–646), `storage.py` (1–146), `runner.py` (1–502), `desktop.py` (1–217), `ui/workers.py` (1–103), `ui/__init__.py` (1–25), `pyproject.toml` (1–30).

Read relevant portion: `src/gamedock/ui/dialogs.py` (1–240), including the PlainText label builder and add/edit inference. This supplemental file was not part of the exact production scope; its remaining dialogs are not claimed as completely reviewed.

### Tests read completely

- `tests/test_catalog.py` (1–374)
- `tests/test_downloads.py` (1–347)
- `tests/test_archives.py` (1–360)
- `tests/test_catalog_ui.py` (1–666)
- `tests/test_ui.py` (1–561)
- `tests/test_integration.py` (1–85)
- `tests/test_service.py` (1–434)
- `tests/test_runner.py` (1–291)
- `tests/test_storage.py` (1–74)
- `tests/test_desktop.py` (1–126)
- `tests/test_review_regressions.py` (1–659)

Only the first five files were independently executed as the scoped suite above; read coverage must not be confused with test execution.

### Contracts/history read completely

`docs/catalog-contract.md` (1–78), `docs/catalog-backend-handoff.md` (1–127), `docs/catalog-ui-handoff.md` (1–55), `docs/review-fixes.md` (1–211). The integration history/stat and current navigation/close diff were inspected. Fixed historical GD findings were not re-reported.

## Appendix A — finite XML guard reproduction

Run under the pinned production import path above. This is the direct-parser reproducer used for CAT-R1; it limits its own address space/CPU, does not contact any server, and creates/removes only its own temporary data directory.

```python
import json, os, resource, tempfile
from pathlib import Path
import xml.parsers.expat as expat
from gamedock.catalog import _parse_xml, CatalogService, MAX_SITEMAP_BYTES

resource.setrlimit(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
text = (
    '<?xml version="1.0" encoding="UTF-16"?>'
    + '<!--' + 'p'*1048576 + '-->'
    + '<!DOCTYPE urlset [<!ENTITY a "' + 'q'*16384
    + '">]><urlset><url><loc>https://repack-games.com/'
    + '&a;'*8192 + '/</loc></url></urlset>'
)
body = text.encode('utf-16')
rows = _parse_xml(body, 'urlset')
loc = rows[0][0].text
print(json.dumps({
    'xml_bytes': len(body), 'sitemap_byte_limit': MAX_SITEMAP_BYTES,
    'expanded_loc_chars': len(loc),
    'max_rss_KiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    'expat_version': expat.EXPAT_VERSION,
}))
del rows, loc
with tempfile.TemporaryDirectory(
    prefix='gamedock-review-xml-', dir=os.environ['TMPDIR']
) as owned:
    records = CatalogService(Path(owned)/'app')._page_records(body)
    print(json.dumps({
        'actual_page_records_returned': len(records),
        'max_rss_KiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }))
```

The real-HTTP replay used the identical body at `/post-sitemap.xml`, a normal same-server sitemap index/robots response, a loopback-only fixture allowance in `_is_public`, and the real `sync_index()`. Its verified result is recorded in CAT-R1 rather than represented as a normal successful sync.

## Appendix B — finite real MainWindow cancellation reproduction

Run using the pinned Python/PySide command above. The code below is the executed setup and protocol, with formatting expanded for readability. It has a finite 32-second server sequence and bounded waits; all owned server/UI/temporary state is cleaned up. No production source is edited.

```python
import json, os, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.service import GameService
from gamedock.ui.window import MainWindow

with tempfile.TemporaryDirectory(
    prefix='gamedock-review-slow-', dir=os.environ['TMPDIR']
) as owned:
    root = Path(owned)
    home = root/'home'; home.mkdir()
    run = root/'run'; run.mkdir(mode=0o700)
    os.environ.update(
        HOME=str(home), XDG_DATA_HOME=str(home/'data'),
        XDG_CONFIG_HOME=str(home/'config'), XDG_CACHE_HOME=str(home/'cache'),
        XDG_RUNTIME_DIR=str(run),
    )
    hits, starts, finished = {}, {}, {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            hits[self.path] = hits.get(self.path, 0) + 1
            if self.path == '/robots.txt':
                body = b'User-agent: *\nAllow: /\n'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers(); self.wfile.write(body)
                return
            if self.path not in ('/slow.zip', '/slow-free-download/'):
                self.send_error(404); return
            body = (b'PK' + b'x'*126 if self.path.endswith('.zip') else
                    b'<article><h1>Slow Fixture Free Download</h1>'
                    b'<p>metadata</p></article>')
            self.send_response(200)
            self.send_header('Content-Type',
                             'application/zip' if self.path.endswith('.zip') else 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body[:1]); self.wfile.flush()
            starts[self.path] = time.monotonic()
            try:
                for i in range(1, 33):
                    time.sleep(1)
                    self.wfile.write(body[i:i+1]); self.wfile.flush()
                self.wfile.write(body[33:]); self.wfile.flush()
            except OSError:
                pass
            finished[self.path] = time.monotonic()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    srvthread = threading.Thread(target=server.serve_forever)
    srvthread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    app = QApplication([]); app.setQuitOnLastWindowClosed(False)
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start(20)

    def until(pred, limit):
        end = time.monotonic() + limit
        while not pred() and time.monotonic() < end:
            app.processEvents(); time.sleep(.005)
        assert pred(), 'finite fixture timeout'

    win = None
    try:
        real = catalog_http._is_public
        with patch.object(catalog_http, '_is_public',
                          lambda ip: ip == '127.0.0.1' or real(ip)):
            data = root/'app'; svc = CatalogService(data)
            svc.allowed_hosts = {'127.0.0.1'}
            svc._save_batch([(base+'/cached-free-download/', ''),
                             (base+'/slow-free-download/', '')])
            entry = svc.search('cached')['items'][0]
            slow = svc.search('slow')['items'][0]
            links = json.dumps([{
                'url': base+'/slow.zip', 'label': 'Controlled slow fixture',
                'host': '127.0.0.1', 'automatic': True,
            }])
            with svc.store.write() as conn:
                conn.execute(
                    'UPDATE entries SET details_loaded=1,title_verified=1,links=? WHERE id=?',
                    (links, entry['id']),
                )
            win = MainWindow(GameService(data))
            win.catalog_service_factory = lambda: svc
            win.show(); win.catalog_nav.click(); panel = win.catalog_panel
            until(lambda: not panel.is_busy() and panel.result_list.count() == 2, 5)
            for r in range(panel.result_list.count()):
                if panel.result_list.item(r).data(256)['id'] == entry['id']:
                    panel.result_list.setCurrentRow(r); break
            assert panel.download_button.isEnabled()
            panel.download_button.click()
            until(lambda: '/slow.zip' in starts, 5)
            for r in range(panel.result_list.count()):
                if panel.result_list.item(r).data(256)['id'] == slow['id']:
                    panel.result_list.setCurrentRow(r); break
            until(lambda: '/slow-free-download/' in starts, 5)
            closed_at = time.monotonic(); win.close()
            assert win.isVisible()
            assert all(op.thread.cancel.is_set() for op in panel._ops.values())
            until(lambda: time.monotonic()-closed_at > 30.5, 31)
            print(json.dumps({
                'at_seconds_after_close': round(time.monotonic()-closed_at, 3),
                'window_visible': win.isVisible(), 'catalog_busy': panel.is_busy(),
                'active_kinds': [op.kind for op in panel._ops.values()],
                'download_state': svc.list_jobs()[0]['status'],
                'ui_heartbeat_ticks': len(ticks),
            }))
            assert win.isVisible() and panel.is_busy()
            until(lambda: not win.isVisible(), 6)
            job = svc.list_jobs()[0]
            print(json.dumps({
                'closed_after_seconds': round(time.monotonic()-closed_at, 3),
                'final_download_status': job['status'],
                'partial_files': len(list(svc.root.rglob('*.part'))),
                'server_hits': hits,
            }))
            assert job['status'] == 'cancelled'
            assert not list(svc.root.rglob('*.part'))
    finally:
        if win is not None:
            until(lambda: not win.catalog_panel.is_busy(), 5)
            win.close(); app.processEvents()
        timer.stop()
        server.shutdown(); server.server_close()
        srvthread.join(timeout=3)
        assert not srvthread.is_alive()
```
