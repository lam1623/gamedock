# Public catalog and download integration

## Scope and surface

Extend the existing native PySide6 GameDock library with a Spanish-first **Catálogo** workspace and a persistent download queue. Compact neutral dark UI, the existing warm gold accent, no new visual system. Preserve every existing library action and its object names. No browser app or web server is the product.

User request: "mira que escanee este catalogo lo descargue y se puedan jugar"; source exactly `https://repack-games.com/`. Part of issue #1. Release-review fixes are separately owned on `fix/2-release-review` and will be integrated before release.

## Source facts and limits, measured on 2026-11-02

- `/robots.txt` advertises `/sitemap_index.xml` and permits public article/sitemap reads, but disallows site search routes. Do not crawl `?s=` or `/search/`.
- The public sitemap index contains **96** `post-sitemap*.xml` URLs; the first has **995** URL records. These are counts observed during discovery, not constants to hardcode. Later live counts may change. Count unique records in code.
- `/wp-json/` is 403 and `/wp-json/wp/v2/posts` is 401. Do not bypass or use the protected API. Read the public XML index instead.
- Sitemap records provide exact source URLs and last-modified dates, not verified game titles or compatibility. Derive a search/display label from the slug initially and set `title_verified=false`; fetch the selected article's real h1 on demand. Do not label every indexed page as a verified game.
- Live article examples and immutable discovery copies are in `/home/lino/AI/personal/games/.tmp/gamedock-build/catalog-probe/`. Actual content sits inside `article`; game heading is h1; published download anchors are `a.gp-download-buttons` / `a.enjoy-css`. Ignore social-share links, advertising and recommendation cards, and never execute source HTML/JS.
- Verified pages: `pentacore-free-download-vi1`, `azure-striker-gunvolt-free-download-vi1`, `children-of-the-sun-rune-free-download`, `red-dead-redemption-2-download-vi512`, `resident-evil-4-remake-free-download-vi512`.
- Mirrors are offsite hosted pages, NOT direct files just because a URL ends in .zip/.rar. The Pentacore datanodes mirror and the Children of the Sun Pixeldrain mirror returned real 404s. Surface dead/unsupported hosts honestly.
- Automatic first adapters: public direct binary HTTP(S), Pixeldrain's documented public read/download API, and MediaFire's real downloadButton when available. Other hosts (Gofile, Datanodes, MEGA, filekeeper, etc.) may require browser/manual action unless an actual authorized public resolver is independently verified. Do not invent host API responses or bypass login, captcha or premium gates.
- Never mass-download the catalog. Only explicit user-selected content is downloaded. No downloaded executable/installer runs automatically. No DRM patching/emulation. Download/preparation/process start are not gameplay verification.
- Host had 27 GB available at discovery. Check actual remaining space before transfer and archive expansion, keep partials/status truthful, and never delete pre-existing user data.

## Ownership

| Owner | Files |
|---|---|
| Parent | this contract, pyproject.toml, README/CLI/install/evidence, tests/test_catalog_integration.py |
| Catalog backend | NEW src/gamedock/catalog.py, downloads.py and optional catalog_http.py/catalog_store.py/archives.py; NEW tests/test_catalog.py, test_downloads.py, test_archives.py; docs/catalog-backend-handoff.md |
| Catalog UI | NEW src/gamedock/ui/catalog.py, catalog_strings.py; existing ui/window.py integration only; NEW tests/test_catalog_ui.py; docs/catalog-ui-handoff.md |
| Release-review owner | service.py, storage.py, runner.py, desktop.py and backend review tests; no catalog or UI edits |

Do not change another owner's files, core public GameService contract, dependencies or CLI. No push/merge/amend/rebase by children. Commit explicit owned paths and the handoff, never game bytes, raw page dumps, user state or credentials.

### Final review ownership exception (issue #3)

The single final-review fix owner owns the catalog backend and catalog UI paths above, their focused tests, a new `tests/test_catalog_review_regressions.py`, any narrowly necessary `catalog_*.py` network helper and `docs/catalog-review-fixes.md`. This explicitly joins the network/cancellation caller path in one worktree. Parent owns this contract, dependency declaration, README, final integration test, install/CLI, evidence and release. Core GameService/storage/runner/desktop files remain out of scope. An optional `cancel` on `details` and cancellation/deadline options on internal HTTP helpers are approved backwards-compatible exceptions. Metadata/connect phases need short wall-clock bounds; legitimate bulk transfers must retain an explicit long-transfer budget instead of expiring universally after 20 or 30 seconds. Recovery must distinguish an owned publication from an unrelated existing directory. All new checks use isolated temporary roots and finite servers/processes, never real user game state.

## Backend public API (frozen)

`from gamedock.catalog import CatalogService`; errors use existing `GameDockError`.

`CatalogService(data_dir: Path | str)` uses the same app data root as GameService but a SEPARATE catalog/download database. Fresh SQLite connections per call for Qt workers. Downloads and extracted payloads are in owned subdirectories of this data root, never in the repo, reference binaries or existing Satisfactory prefix.

Methods (plain JSON-serializable dictionaries; synchronous I/O, always called off the GUI thread):

- `stats() -> {indexed: int, last_sync: str, complete: bool}`. Indexed means distinct source pages, NOT playable games.
- `sync_index(progress=None, cancel=None) -> {indexed: int, sitemaps_done: int, sitemaps_total: int, complete: bool, errors: list[str]}`. `cancel` is threading.Event or None. Read public index and every advertised post sitemap, dedupe exact canonical URL strings and save each batch durably; retries/partial failures never lose an earlier successful index. Polite sequential or bounded low-concurrency fetches, timeout and cancellation. No hidden thousand-article crawl.
- `search(query: str = '', limit: int = 80, offset: int = 0) -> {items: list[Entry], matched: int, indexed: int, next_offset: int | None}`. Counts from SQL, bounded result set, deterministic ordering; filter search literally rather than treating user % or _ as wildcards.
- `get_entry(entry_id: str) -> Entry` reads cached metadata only.
- `details(entry_id: str, cancel=None) -> Entry` fetches exact selected source page, updates actual h1 and only its download anchors; cache the result. The optional threading.Event is a backwards-compatible review exception approved for issue #3, so native close can cancel actual metadata I/O. No remote image loading is required in this release.
- `download(entry_id: str, link_url: str, progress=None, cancel=None) -> Job` resolves and downloads ONE selected mirror payload into a unique owned job directory. Require the mirror to belong to that selected page's actual discovered links. Unsupported/manual hosts fail actionably without saving HTML as an archive. Persist the job before long work; mark failures/cancellation honestly. A new retry may use a new job; resume is not required. Verify Content-Length when present, available disk, safe filename, and compute SHA256 over actual bytes. This calculated digest is not a publisher authenticity guarantee. Never overwrite unrelated files or follow download-target symlinks.
- `list_jobs() -> list[Job]`, newest first.
- `get_job(job_id: str) -> Job`.
- `extract(job_id: str, progress=None, cancel=None) -> Job` safely reads ZIP/RAR/7z (and ISO only if libarchive actually handles it) using installed libarchive-c 5.3 + libarchive.so.13, not shell commands. Reject traversal, absolute/Windows-drive names, symlinks, hardlinks/devices and unsafe entries; check actual expanded sizes/free space, extract to a new private staging directory and publish atomically without clobber. Fail visibly on encrypted/unsupported/multipart files; do not invent or prompt for private credentials. Keep original archive. Return real .exe/native executable candidates, excluding obvious redist/uninstaller helpers; no auto launch. A setup.exe is an installer, not verified game readiness.
- `register(job_id: str, exe: str, library) -> dict` validates an actual selected extracted executable belongs to this owned job, calls existing `library.add_game({'name': actual_title, 'exe': path, ...safe defaults})`, persists the library game ID and returns that game. Repeat registration of the same job/exe is idempotent while its library entry exists. Preserve existing imported Satisfactory and all unrelated game state. Installer candidates must be identified as such in the displayed name/notice, not called played/compatible. User uses existing Prepare/Play and .desktop actions afterward.

Entry keys: `{id: str, url: str, title: str, title_verified: bool, lastmod: str, details_loaded: bool, links: list[Link]}`. Link keys: `{url: str, label: str, host: str, automatic: bool}`. Automatic means a supported attempt, not a compatibility assertion. Generic binary URLs may still return HTML/errors; reject those at transfer time.

Job keys: `{id: str, entry_id: str, title: str, source_url: str, mirror_url: str, status: downloading|downloaded|extracting|ready|registered|failed|cancelled, bytes_done: int, bytes_total: int|null, archive_path: str, extracted_dir: str, executables: list[str], game_id: str, sha256: str, error: str}`. Empty strings/lists before available. Persist terminal states; stale interrupted jobs must not appear eternally active after app restart. No private credentials or signed ephemeral tokens in UI/logs.

Progress callback receives `{phase: index|download|extract, done: int, total: int|null, message: str}`. Callback is worker-thread code: UI bridges it through Qt signals, never touches widgets directly. `message` is short real state; indexed done/total count sitemaps, download counts bytes, extract counts entries. Cancel checks at each bounded network/chunk/entry boundary.

Use BeautifulSoup4 4.15.0 (html.parser) for real HTML, defusedxml ElementTree with DTD/entity/external rejection for bounded XML regardless of input encoding, urllib/httpx as appropriate and libarchive-c for validated archive iteration. Parent declares/installs dependencies. Validate public HTTP(S) URLs and redirects, reject private/loopback/link-local targets and dangerous schemes. No shell=True, eval, sudo or browser credential collection. Tests may inject/patch a transport; production does not expose a GUI security-bypass toggle.

## UI contract

Keep the real library first. Add an obvious **Biblioteca / Catálogo** navigation control that switches a NEW outer stack; the old library `pages` stack continues handling populated/empty library only. Library polling/reload must not throw the reader out of Catálogo. Hide library-only search/filter/Add controls while browsing catalog, or integrate them cleanly without duplicate searches.

Catalog workspace: real indexed count, source hostname, one search field, **Escanear**, bounded result list with **Más** pagination, selected title/source and actual mirror choices, **Descargar** only for supported automatic links or **Abrir enlace** for manual ones. Never auto-open offsite pages. Display unverified labels as indexed pages, then actual metadata after selection. No remote image previews of unclassified index pages.

Persistent **Descargas** area inside this workspace shows real job progress, bytes and status; **Cancelar**, **Extraer**, executable selection and **Agregar a biblioteca** only when valid. Setup candidates get a short installer notice. Registration emits `game_added(str game_id)` to MainWindow, which reloads/selects that game and offers the existing actions. Preparation is a separate explicit action, not auto-execution.

Object names: `catalogNavButton`, `libraryNavButton`, `catalogPanel`, `catalogSearchInput`, `catalogScanButton`, `catalogResultList`, `catalogMoreButton`, `catalogMirrorCombo`, `catalogDownloadButton`, `catalogOpenLinkButton`, `downloadJobList`, `downloadCancelButton`, `downloadExtractButton`, `downloadExeCombo`, `downloadRegisterButton`, `catalogProgressBar`, `catalogStatusLabel`.

All network/download/extract work runs in owned Qt workers. Operation identities suppress stale detail/progress callbacks after another selection. Expose `CatalogPanel(catalog_service, library_service, language='es', parent=None)` and `game_added = Signal(str)`; `is_busy() -> bool`, `cancel_all() -> None` let MainWindow close safely without destroying running QThreads. No network calls on startup. Cancel must act while buttons are busy. Closing with an active catalog operation must not abandon a QThread or hang indefinitely; keep the window responsive until owned work acknowledges cancellation.

Spanish/English strings in a NEW catalog_strings module, same tokens and short copy as existing UI. No em dashes or text-arrow icons. Titles <=4 words, one-line states, detailed limits in localized Help/tooltips rather than a wall of text.

## Verification

Children: TDD RED then GREEN commits; use shared `/home/lino/.venv/bin/python`, inherited TMPDIR, QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest owned tests; Ruff E/F/I/B. Full baseline has 133 tests before new review/catalog regressions.

Parent: independently run whole integrated suite/coverage/Ruff; real public full sitemap index with stored/deduped counts and failures; inspect selected real source pages/mirrors; real controlled HTTP download of a harmless archive, hostile-archive negative cases, extraction -> register -> native/Proton fixture launch -> trusted desktop chain. Keep controlled-fixture evidence distinct from real-site transfer and actual commercial gameplay. Open and inspect the final native catalog and library views on this PC, install from stable checkout, publish via MR and read back exact GitLab state.
