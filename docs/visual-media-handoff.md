# Visual media handoff (issue #4, media owner)

Scope: `src/gamedock/catalog.py`, `catalog_store.py`, new `catalog_media.py`, `tests/test_catalog.py`
(additive keys only), new `tests/test_catalog_media.py`. No UI, downloads, archives, runner, CLI or
dependency changes. The API is exactly the one frozen in `docs/visual-contract.md`.

## API

- Every `Entry` dict gains `description: str`, `image_urls: list[str]` (cover first, max 4),
  `cover_path: str`, `screenshot_paths: list[str]` (max 3). Fresh and migrated entries default to
  `""` / `[]`. Paths are absolute and are only returned while the file still exists as a regular,
  non-symlink file under `<catalog root>/art/<entry id>/`; a deleted or replaced file reads as `""`.
- `details(entry_id, cancel=None)`: same title/link semantics, plus the description and image URLs
  of the selected article. It downloads **no** image. `_parse_article(data)` still returns
  `(title, links)`; the new `_parse_page(data, base_url, allowed_hosts)` returns four items.
- `artwork(entry_id, *, screenshots=False, cancel=None) -> Entry`: loads details only when the entry
  has none yet (or was loaded by an older build, `media_loaded=0`), caches the cover, and with
  `screenshots=True` up to three more images. Cached art is returned with no request at all.
  Missing/refused/oversized images are not errors: paths stay empty, title and mirrors stay saved.
  A failed image is retried only after `catalog_media.RETRY_SECONDS` (300 s) so a visible batch
  cannot hammer the source.
- Cancellation: `ArtworkCancelled(GameDockError, catalog_http.Cancelled)`, message `Cancelado`,
  raised before any network when the Event is already set, between images, and from inside a
  stalled fetch (the transport `Budget` wakes every 0.2 s). A cancelled details call inside
  `artwork` is also reported as cancellation. A details failure that is not a cancellation (source
  unreachable) propagates as `GameDockError`, exactly like `details`.

UI integration needs nothing else: `callable(getattr(catalog, "artwork", None))`. `artwork` is safe
to call from at most two worker threads; calls for the same entry serialise on a per-entry lock
whose wait is cancellable.

## Registration keeps the downloaded cover (follow-up)

`CatalogService.register(job_id, exe, library)` now passes the entry's already validated cached
cover to `library.add_game` as `cover_path` (the existing, validated library field). It reads the
cover through `get_entry`, so only a real regular non-symlink file under `art/<id>/` qualifies; an
unknown entry, no cached art or a deleted file gives no `cover_path` and registration proceeds as
before. Registration fetches and executes nothing, executable selection is still the explicit,
validated `exe`, idempotency is unchanged (an existing registration returns the library's existing
game untouched, other games are never updated), and the cover is referenced in place (not copied or
moved), so `game["cover_path"] == entry["cover_path"]`.

## Where the media comes from (observed, not guessed)

One public article (`satisfactory-rune-free-download`) was fetched once with the existing transport
and analysed (HTML kept only in the scratch TMPDIR, not committed). Structure found:

- `<meta property="og:image">` = full-size hero (`..._library_hero.jpg`, 1920x620).
- inside `<article>`: `div.media-single-content img.wp-post-image` (830x268 thumbnail of the same
  hero), a `Logo Image` PNG (+ `lazyload` copy with a `data:image/svg+xml` placeholder), and
  `div.gallery` images (`...-1-1024x576.jpg`, `...-2-1024x576.jpg`), each duplicated in `<noscript>`.
- outside `<article>`: header logo, top slider, sidebar "recommended" posts, gravatars, footer.
  None of these is used.

Rules: cover = `og:image` when it is the full-size twin of the featured image, else the featured
image, else og:image, else the first article image; then the other article images in order,
de-duplicated by path without the `-WxH` suffix (lazy/noscript twins collapse), max four. Skipped:
`data:`/`blob:`/`javascript:`, SVG and any non-raster extension, other hosts than the source site,
URLs with credentials, logos, avatars, share/social/ads/pixel/banner names, images declared <120px.
Description = first article paragraph of >=40 chars that is not the "Free Download / direct link /
torrent / repack / pre-installed / crack" blurb and is not mostly a link; plain text, max 400
characters. It is the page's own text and says nothing about authenticity or playability.

## Cache and image safety

- Fetch: `_fetch_checked` (robots.txt, source-host check on the final URL, `catalog_http` public
  address validation and pinning, redirects re-validated, cancel, 30 s budget) with a 4 MiB cap.
  Stored URLs are re-validated (scheme, allowed host, no credentials) because the database is not
  trusted either.
- Format comes from the leading bytes (JPEG/PNG/GIF/WebP only), never from URL or Content-Type, and
  must agree with `QImageReader.format()`. HTML, SVG, garbage and truncated files are refused.
- `QImageReader.size()` is read first: > 16,000,000 pixels or > 16384 per side is refused **before**
  any full decode (test: `read()` replaced by an assertion). Longer edges are decoded already scaled
  to 1600 px.
- Output is re-encoded (PNG for alpha/PNG/GIF, JPEG q90 otherwise): the original bytes are never
  stored. Written to `art/<id>/cover.<ext>` / `shot<N>.<ext>` via exclusive temporary file
  (`O_EXCL|O_NOFOLLOW`, 0600) + `fsync` + `os.replace`; the `art/` and `art/<id>/` directories are
  0700 and refused if they are or resolve through a symlink. A planted symlink at the final name is
  replaced, never written through (tests prove the victim file is untouched).
- Only `QImage`/`QImageReader`/`QBuffer` are used (no QPixmap, no new dependency, no bypass flags).

## Migration

`CatalogStore` adds seven columns (`description, image_urls, media_loaded, cover_path, cover_tried,
screenshot_paths, shots_tried`) with defaults via `ALTER TABLE ... ADD COLUMN`, idempotent and
tolerant of two processes racing. Verified on a `sqlite3` backup copy of the real production catalog
(read-only source, copy in the scratch TMPDIR): 95,780 entries / 18 loaded details / 0 jobs before
and after, `stats()` unchanged. The production database was never opened for writing; opening it
read-only for the backup may have touched the WAL's `-shm` timestamp, nothing else.
The first GameDock run with this build migrates the production DB in place.

## Tests and gates

- RED commit `084cdea` (module absent), GREEN commit `f88182a`; follow-up RED test commit (registration
  returned an empty cover) and its GREEN commit are the two latest on the branch (`git log`).
- `tests/test_catalog_media.py`: 32 test cases (metadata discovery without download, unsafe candidates,
  bounded description, tuple compatibility, old-DB migration with jobs, re-discovery of pre-feature
  entries, cache reuse across service instances, scaling, screenshot cap and cache, deleted cache,
  parametrised refusals html/svg/truncated/garbage/404/oversized/25 Mpx/private redirect/off-site
  redirect, header gate before decode, tampered stored URL, robots, failure cooldown, symlink
  directory and target, cancel before start / during a stalled body / between images).
- Follow-up: 2 more cases in `tests/test_catalog_media.py` (cover retained, no network, idempotent,
  unrelated game untouched; no art / unknown entry gives no cover) => 34 cases in that file.
- `tests/test_catalog.py`: only the exact-key assertion became additive (+4 keys).
- Measured after the follow-up (offscreen, shared venv): the parent's exact test
  `feat-4-visual-library/tests/test_visual_integration.py::test_registered_download_retains_its_source_cover_without_moving_originals`
  RED before (`'' != .../cover.png`), 1 passed after; catalog + media + archives + catalog_integration +
  review_regressions + resolver_lifecycle + downloads + catalog_ui + service + that parent test:
  199 passed in 100.6 s; Ruff clean on the five owned source/test files.

## Actual-source result (small artwork, one article)

Article `https://repack-games.com/satisfactory-rune-free-download/` (fetched once; its saved HTML was
fed to `details`, the images went through the real `catalog_http` transport; private data root
under the scratch TMPDIR; no game payload, no user state touched):

| role | source URL | cached size |
| --- | --- | --- |
| cover | `.../2024/09/satisfactory-rune-library_hero.jpg` | 1600x517 JPEG, 245,041 B (from 1920x620) |
| shot1 | `.../2024/09/satisfactory-rune-1-1024x576.jpg` | 1024x576 JPEG, 203,647 B |
| shot2 | `.../2024/09/satisfactory-rune-2-1024x576.jpg` | 1024x576 JPEG, 131,133 B |

Description found: "Satisfactory is a first-person open-world factory building game with a dash of
exploration and combat. ..." (the "Free Download ..." blurb was skipped). A second `artwork` call
made zero requests. No image is committed to git.

## Limitations / notes for the parent

- Images are accepted only from the source site's own hosts (`allowed_hosts`). If the site ever
  serves art from a CDN host, that host would have to be allowed deliberately.
- The cover is a wide landscape hero (about 3.1:1 for Satisfactory), not a portrait box art; the
  UI must contain-fit it. Pages without a featured/og image fall back to the first article image
  or to no art.
- `details()` keeps the existing title rule (`article h1` first): on the live page this returned
  "Satisfactory-RUNE Free Online Steam Games for PC" for the in-article h1. Not changed (out of scope,
  existing behaviour and tests).
- Partial screenshot sets stay partial until `details()` finds different image URLs; a run with no
  successful shot is retried after the cooldown. A cancelled screenshot run saves none and is redone.
- Decode runs on the calling worker thread and is bounded by the pixel gate; it cannot be
  interrupted mid-decode (worst case about the 16 Mpx decode time, with cancel honoured right after).
- A registered game references the catalog cache file in place. If `details()` later finds a different
  image set for that page (or the cache is deleted), the cache is dropped and the library falls back
  to its monogram for that game until the cover is cached again and the game edited; the original
  game record is never rewritten by the catalog.
- No native window or screenshot is produced by this layer; the rendered preview belongs to the UI owner.
