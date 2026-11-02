# Catalog backend handoff

Branch `feat/1-catalog-engine`, base `189ab4d`. Implements the frozen `CatalogService` from
`docs/catalog-contract.md`. **API differences: none.** Signatures, dictionary keys and statuses are exactly
the contract. Tests inject nothing through the constructor: they point `svc.index_url` and
`svc.allowed_hosts` (plain instance attributes) at a local server and patch the address validator.

## Modules (all new)

| File | Role |
|---|---|
| `src/gamedock/catalog.py` | `CatalogService`: index, search, details, jobs, download, extract, register |
| `src/gamedock/catalog_http.py` | Public-only HTTP(S): per-hop and per-connect address validation, bounded reads |
| `src/gamedock/catalog_store.py` | SQLite (`<data_dir>/catalog/catalog.sqlite3`, WAL, fresh connection per call) |
| `src/gamedock/downloads.py` | Mirror classification/resolution and the streamed transfer |
| `src/gamedock/archives.py` | libarchive-c preflight + staged extraction, executable discovery |
| `tests/test_catalog.py`, `test_downloads.py`, `test_archives.py` | 17 + 22 + 32 tests |

Optional helper for the UI, not part of the frozen API: `gamedock.archives.is_installer(path)`
(same rule that appends ` (instalador)` to the registered game name). Jobs live in
`<data_dir>/catalog/jobs/<job_id>/`; extracted payload in `.../extracted/`.

## Stage commits (RED, then GREEN)

```
921ea7a fix(catalog): Keep search-named games and read the real h1
6abbb1e test(catalog): Reproduce two defects found by the live source check
17b9436 feat(archives): Extract validated archives and register explicitly
0359d3a test(archives): Reproduce safe extraction and explicit registration
fcc704c feat(downloads): Transfer one selected mirror with persisted job states
51619f1 test(downloads): Reproduce the transfer, cancel and recovery contract
47cdd2f feat(catalog): Index the public sitemap and search it durably
09f73a3 test(catalog): Reproduce the public index, search and details contract
```

Sequence: index RED (`09f73a3`) -> GREEN (`47cdd2f`); downloads RED (`51619f1`) -> GREEN (`fcc704c`);
archives RED (`0359d3a`) -> GREEN (`17b9436`); live-check defects RED -> GREEN (two last code commits).
The only test edit after a RED commit: a ZIP name with a backslash is normalised to `/` by libarchive
itself, so that case asserts safe extraction instead of failure (documented in the GREEN commit).

## Verification (this worktree, `/home/lino/.venv/bin/python`, inherited TMPDIR)

- Owned: `PYTHONPATH=src ... pytest tests/test_catalog.py tests/test_downloads.py tests/test_archives.py -q --cov=gamedock.catalog --cov=gamedock.downloads --cov=gamedock.archives --cov-report=term-missing` -> **71 passed in 26.3 s**; coverage archives 91%, catalog 93%, downloads 90% (total 92%). `catalog_http.py` and `catalog_store.py` are exercised by the same tests but are outside the `--cov` scope you specified.
- Full: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src ... pytest tests -q` -> **204 passed in 58.6 s** (133 baseline + 71).
- Ruff on the owned paths: all checks passed.

## Live source check (bounded, 2026-11-02)

Only metadata, no game bytes, no full crawl: `robots.txt`, `sitemap_index.xml`, first `post-sitemap.xml`, the
Pentacore article, plus one Pixeldrain `/info` probe.

- Index advertises **96** `post-sitemap*.xml`, all on the source host, no rejections.
- First sitemap: **995** distinct records saved and counted. The first run showed 994: a legitimate game page
  `/search-free-download-vi1/` was dropped by an over-broad `/search` filter. Fixed to block only `/search/`.
- Pentacore article: the real h1 sits in `div.entry-top` **outside** `<article>`; the first version found no
  title. Fixed (article h1, else first document h1). Result: title `Pentacore Free Download`, verified, one
  link `datanodes.to`, `automatic=false`.
- Pixeldrain `/api/file/<id>/info` for the known id returns `{"success":false,"value":"not_found",...}`, which
  the resolver turns into a failed job with `pixeldrain: not_found`.
- MediaFire: a plain `curl` was answered `403` with an HTML page, so the real `downloadButton` markup could
  **not** be observed live. The resolver reads `a#downloadButton[href]` (http/https, MediaFire host only) and
  fails honestly otherwise. Treat MediaFire as implemented from the documented markup, unverified against a live
  success page.
- A scratch file from that probe was first written to system `/tmp` by mistake and deleted at once; nothing else
  used it.

## Supported hosts and formats

- Index: public XML sitemap index only; `robots.txt` is fetched and honoured for index, sitemaps and articles
  (4xx = allowed, 5xx/unreachable = refused). Search routes are never fetched.
- Automatic transfer: public direct binary http(s) link with an archive extension on a host that is not a known
  hosted-page host; Pixeldrain `/u/<id>` through the documented `/api/file/<id>/info` and `/api/file/<id>?download`;
  MediaFire `/file...` through its `downloadButton`. Everything else (Gofile, Datanodes, MEGA, 1fichier, qiwi,
  etc.; list in `downloads.MANUAL_HOSTS`) is `automatic=false` and `download()` raises with a manual-link message,
  without creating a job.
- Archives: whatever libarchive 3.x reads. Verified here with real ZIP, 7z, ISO9660 and TAR files. **RAR is not
  verified**: no RAR writer is available, so no RAR fixture exists; it goes through the same libarchive path.
- Encrypted ZIP: refused with a message (libarchive raises "Passphrase required" when data is read; the staging
  directory is removed). Multipart (`.partN.rar`, `.r00`, `.z01`, `.7z.001`, `.001`) is refused up front.

## Security behaviour covered by tests

- Every request and redirect hop: http/https only, no URL credentials, host must resolve to global addresses
  only; the socket connects to the address just validated (no re-resolution between check and connect).
  Proxies from the environment are ignored. Tests only allow `127.0.0.1` by patching the validator.
- XML with `DOCTYPE`/`ENTITY` is refused before parsing; bodies are size-capped (index 2 MiB, sitemap 12 MiB,
  article 3 MiB). Off-host sitemaps/records and records with a query or fragment are dropped (off-host sitemap is
  reported in `errors`). HTML is parsed with BeautifulSoup `html.parser` and never executed; only
  `a.gp-download-buttons` / `a.enjoy-css` inside the article with http(s) hrefs are kept.
- `download()` only accepts a URL that is one of the entry's stored links and requires `details()` first.
  Content-Type HTML or an HTML-looking first chunk is rejected; Content-Length, announced size and free space
  (plus 64 MiB margin) are checked; unique `O_EXCL|O_NOFOLLOW` `.part` files; publish by hard link so an
  existing file is never replaced; server filenames reduced to a safe basename. Job `mirror_url` drops query and
  fragment; errors name only the host.
- Extraction: header-only preflight rejects `..`, absolute, drive-letter, backslash-`..`, control characters,
  symlinks, hardlinks, devices/fifos, duplicates (case-insensitive) and entry-count overflow, then checks
  declared total size against free space. Files are written with `O_EXCL|O_NOFOLLOW` into a new `0700` staging
  directory and published with a rename; an existing `extracted` directory is never touched.
- Recovery: jobs record the owner PID plus its kernel start time. `list_jobs`/`get_job` fail `downloading`/
  `extracting` jobs whose owner is gone or whose PID was recycled (`Interrumpido...`) and delete their `.part`
  files and `.staging-*` directories; a job owned by a live process is left alone.
- `register()` accepts only a path that is in the job's discovered `executables`, is canonical, inside
  `extracted/`, not a symlink and a regular file; calls `library.add_game({'name', 'exe'})` only (service
  defaults); stores `(job, exe) -> game_id` and returns the same game on repeat while it still exists in the
  library. Setup candidates are named `<title> (instalador)`.

## Real limitations

- Transferred or extracted is **not** playable: nothing here runs a downloaded file; the status ladder ends at
  `registered` (a library entry with status `new`). Preparation/Play stay explicit user actions in GameService.
  The `sha256` is a digest of the bytes received, not a publisher authenticity check.
- Titles from the index are slug guesses (`title_verified=false`). Sitemap `lastmod` is stored as given.
- Most mirrors on the real site are manual hosts; with the first article only `datanodes.to`, so a one-click
  download will often be unavailable. Dead mirrors surface as failed jobs (HTTP 404 etc.).
- No resume. A failed or cancelled download needs a new `download()` call; a failed or cancelled extraction can
  be retried with `extract()` because the archive is kept.
- Extraction reads the archive twice (preflight, then write), which doubles decompression time for large solid
  archives. The expanded size is checked against the sizes declared in the headers; a header that lies about
  size is detected while writing (error, staging removed) but that branch has no dedicated test.
- `sync_index()` raises `GameDockError` when the index itself cannot be read or robots refuses it; per-sitemap
  problems are returned in `errors` and `complete=False`. Fetches are sequential (one request at a time).
  Parent still owns the full 96-sitemap live crawl.
- Free-space checks are advisory (other writers can fill the disk afterwards); a full disk mid-write fails the
  job with a message and removes the partial file.
- `search()` is a SQL `LIKE` over a casefolded title+slug key; fine for the ~95k pages expected, not full-text.
- Executable heuristics are name based (helpers such as `unins*`, `vcredist*`, `redist` folders excluded;
  `setup*`/`install*` flagged as installers) plus an `MZ`/ELF magic check; an odd layout can hide or add a candidate.
