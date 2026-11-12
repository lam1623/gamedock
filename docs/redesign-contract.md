# GameDock redesign contract (issues #4, #5, #6, #7)

Owner of this file: the parent (integrator). Children build against it; a child that finds it wrong reports the exact
correction in its handoff instead of diverging. Base: `feat/4-redesign-base` (cut from `feat/4-visual-library`,
364 tests green, ruff clean).

## What the owner asked (2026-11-10, verbatim)

> y de paso mejora esa iterfaz eso lo hizo gpt pero esta feo, y que el catalogo dale una mejora,, pero quiero el gam
> funconando  y que la interfaz permita instalar todo de forma automatica o dando click, y se actualice busque updats

- #4: a real redesign of every screen and a much better catalog.
- #5: one Instalar action that takes a catalog game (or a local archive/installer) to "ready to play", automatically
  or one click per stage.
- #6: GameDock updates itself; the catalog refreshes itself; installed games show and apply updates.
- #7: a sandbox failure must never again read "El instalador de VC++ falló".
- The game must keep working: the Satisfactory record (`909c3010-...`), its external prefix and saves under
  `/home/lino/AI/personal/games/.tmp/satisfactory-linux/state/` are never moved, rewritten or launched by tests.

## Visual identity (decision of the parent, his to change)

Stallion family from the vault note `02 Areas/UI identity.md`:

| Token | Value |
|---|---|
| bg / panel / surface / elevated / raised | `#1a1b1f` / `#1f2025` / `#26272d` / `#2e2f36` / `#3b3c44` |
| hairlines | white at 7 % (default) and 12 % (strong) |
| text primary / secondary / muted | `#f2f2f5` / `#a9aab3` / `#70717b` |
| accent (one) | violet `#958bff` |
| primary action and progress fill only | gradient `#6f63e8` to `#9f58d0` |
| selection and focus | white, never the accent (2 px ring or white 8 % fill) |
| state colours (dots and failure text only) | ok `#4ade80`, failure `#f87171` |
| type | Inter Variable (bundled, OFL), features `cv11 ss01 ss03`, tabular figures for numbers |

Rules: one accent, no glows, no blur over art, no sparkle icons, no em dashes or text arrows in copy, SVG icons,
little text (titles of a few words, one-line notices, details behind an (i) or a Detalles fold), Spanish first with
English parity in one strings table per area, never usage figures in place of content.

## Data the UI consumes

All calls are synchronous and run in UI workers (never on the GUI thread). Long calls accept `progress` (a callable
receiving one dict) and `cancel` (`threading.Event`); cancellation raises `GameDockError("Cancelado")` or returns a
record in a cancelled state as documented per call.

### Library record (additive fields, validated by `GameService`)

Existing fields keep their meaning. New optional fields (default `""` unless noted), all accepted by `add_game` and
`update_game`:

| Field | Meaning |
|---|---|
| `hero_path`, `logo_path` | absolute path to an owned cached image (same rule as `cover_path`) |
| `art_appid` | Steam app id used only for artwork/metadata, never for the runtime (`app_id` stays runtime-only) |
| `source_key` | catalog game key (see grouping) |
| `source_entry_id`, `source_url` | the catalog page installed |
| `installed_label` | the installed release label shown to the user, for example `v1.3.2` |
| `installed_at` | epoch seconds (float, default `0.0`) |
| `install_dir` | GameDock-owned install root (empty for imported/registered games) |
| `previous_install_dir` | the install root kept after an update (never deleted automatically) |
| `installed_by` | `"gamedock"` for pipeline installs, `""` otherwise |

### GameService additions (`service.py` delegates; implementations live in the owners' modules)

```python
settings() -> dict                                   # updates child: gamedock.settings
update_settings(values: dict) -> dict                # updates child
check_updates(*, progress=None, cancel=None) -> UpdateReport   # updates child: gamedock.updates.check_all
apply_app_update(*, progress=None, cancel=None) -> dict        # updates child: gamedock.selfupdate
restart_argv() -> list[str]                          # updates child: argv that relaunches the GUI
sandbox_health() -> dict                             # updates child (#7): gamedock.sandbox
repair_sandbox() -> dict                             # updates child (#7)
game_art(game_id: str, *, cancel=None) -> dict       # meta child: gamedock.artwork.library_art -> updated record
```

Settings keys and defaults (unknown keys refused, types validated):

```python
{"language": "es", "auto_install": True, "create_shortcut": True, "check_app_updates": True,
 "auto_apply_app_updates": False, "check_game_updates": True, "auto_refresh_catalog": True,
 "catalog_max_age_hours": 12}
```

`UpdateReport`:

```python
{"checked_at": float,
 "app": {"current": str, "latest": str, "available": bool, "can_apply": bool, "reason": str,
         "commits": [{"sha": str, "title": str, "date": str}]},
 "catalog": {"refreshed": bool, "age_seconds": int | None, "error": str},
 "games": [{"game_id": str, "name": str, "key": str, "entry_id": str,
            "current_label": str, "new_label": str}],
 "errors": [str]}
```

`apply_app_update` returns `{"updated": bool, "from": str, "to": str, "deps_changed": bool, "restart": bool,
"message": str}` and refuses (raises `GameDockError` with a Spanish reason) when the checkout is dirty, not on its
default branch, not a fast-forward, or a game is running.

`sandbox_health` returns `{"ok": bool, "portal_path": str, "error": str, "message": str}`; `repair_sandbox` returns
`{"ok": bool, "steps": [{"name": str, "ok": bool, "detail": str}], "message": str}`. Preparation gains a check
`{"name": "portal", "passed": bool, "detail": str, "action": "repair_sandbox"}` before any sandboxed step; any
check may carry an optional `action` naming a GameService method the UI can offer as a button.

### Catalog games (`CatalogService` additions, meta child)

Pages are grouped into games. A page title is parsed into `game` (display title), `key` (casefolded alphanumerics of
the game title), `version`, `edition`, `group` (release group such as `TENOKE`), `build`. Every page belongs to
exactly one key; the newest page (by sitemap `lastmod`, then version) is the game's latest release.

```python
search_games(query="", *, sort="recent", offset=0, limit=60, filter="all") -> {"total": int, "items": [GameCard]}
get_game(key) -> GamePage                                  # local only, no network
game_details(key, entry_id=None, *, cancel=None) -> GamePage  # loads the chosen (or latest) page's links/media
game_art(key, *, hero=False, screenshots=False, cancel=None) -> GamePage   # never raises for missing art
set_library(games: list[dict]) -> None                    # installed and update badges use these records
check_game_updates(games: list[dict]) -> list[dict]       # same item shape as UpdateReport["games"]
sync_index(progress=None, cancel=None, *, incremental=False) -> dict   # existing + "changed_sitemaps": int
index_age() -> float | None                               # seconds since the last complete sync
```

`sort`: `"recent"` or `"az"`. `filter`: `"all"`, `"installed"`, `"updates"`.

```python
GameCard = {"key": str, "title": str, "latest_label": str, "latest_date": str,   # ISO date or ""
            "versions": int, "cover_path": str, "art_state": "cached" | "missing" | "unknown",
            "installed_game_id": str, "update_available": bool}
GamePage = GameCard | {"description": str, "hero_path": str, "logo_path": str, "screenshot_paths": [str],
                       "art_appid": str, "genres": [str], "release_date": str,
                       "versions": [Version]}                                     # newest first
Version = {"entry_id": str, "url": str, "label": str, "version": str, "edition": str, "group": str,
           "date": str, "details_loaded": bool, "links": [Link], "recommended_link": str}
Link = existing details() link dict | {"kind": "auto" | "manual", "host": str, "label": str}
```

Artwork: Steam store matched by normalized title (`storesearch`), or by `art_appid` when known; cover
`library_600x900.jpg` (fallback `header.jpg`), hero `library_hero.jpg`, `logo.png`, up to six screenshots and the
Spanish short description and genres from `appdetails`; the page's own og/featured image when Steam has no match;
otherwise empty paths (the UI draws a typographic cover). Measured 2026-11-10: storesearch, appdetails and both CDN
hosts (`shared.akamai.steamstatic.com/store_item_assets/steam/apps/<id>/`, `cdn.cloudflare.steamstatic.com/steam/apps/<id>/`)
answer without a key; store robots.txt does not disallow `/api/`. Use the reviewed `catalog_http` transport with an
explicit host allowlist, the existing 4 MiB / 16 MP limits, owned cache files and a retry cooldown.

### Install pipeline (`gamedock.install_pipeline.InstallService`, install child)

```python
InstallService(data_dir, game_service, catalog_service, *, runner=None, settings=None)
start(key, entry_id, *, link_url=None, mode=None, shortcut=None, update_game_id=None,
      progress=None, cancel=None) -> Install
start_local(path, *, name=None, mode=None, shortcut=None, progress=None, cancel=None) -> Install
resume(install_id, *, choice=None, progress=None, cancel=None) -> Install
list() -> list[Install]          # newest first
get(install_id) -> Install
dismiss(install_id) -> None      # forgets a finished record; never deletes files
```

`mode`: `"auto"` (every stage runs after one click) or `"steps"` (the record stops at `waiting` before each stage);
`None` reads the `auto_install` setting. `shortcut=None` reads `create_shortcut`. `update_game_id` installs a newer
release over an existing record (new install root, record switched, prefix/userdata/saves kept, old root kept as
`previous_install_dir`).

```python
Install = {"id": str, "key": str, "entry_id": str, "title": str, "label": str, "cover_path": str,
           "mode": "auto" | "steps",
           "stage": "queued" | "resolving" | "downloading" | "extracting" | "installing" | "detecting"
                    | "registering" | "preparing" | "shortcut" | "ready" | "waiting" | "failed" | "cancelled",
           "waiting_for": "" | "next_stage" | "choice" | "installer_window",
           "next_stage": str, "progress": float, "bytes_done": int, "bytes_total": int | None,
           "speed": float, "eta_seconds": int | None, "message": str, "error": str,
           "action": str,           # "" or a GameService method the UI offers as a button (e.g. "repair_sandbox")
           "candidates": [{"path": str, "score": float, "reason": str}],
           "game_id": str, "job_id": str, "created": float, "updated": float}
```

`progress` receives an `Install` snapshot at least on every stage change and at most every 250 ms during transfers.
`waiting_for="installer_window"` means an installer without a silent mode is open for the user to click through; the
stage ends when that process exits. An ambiguous executable always stops at `waiting_for="choice"`, in both modes.
A failed or cancelled record resumes from its failed stage without downloading again while its archive exists.

## File ownership

| Owner | Files (new files marked NEW) |
|---|---|
| parent | this contract, `docs/evidence/2026-11-10-redesign/**`, `tests/fakes_redesign.py`, `tests/test_redesign_contract.py`, the delegating block and record-field validation in `service.py` (marked `# redesign contract`), `README.md`, `pyproject.toml`, `scripts/install_app.py` |
| meta | `src/gamedock/catalog.py`, `catalog_store.py`, `catalog_media.py`, `catalog_http.py` (host allowlist additions only), NEW `catalog_titles.py`, NEW `artwork.py`, NEW `steam_store.py`; `tests/test_catalog.py`, `test_catalog_media.py` (additive), NEW `tests/test_catalog_titles.py`, `tests/test_catalog_games.py`, `tests/test_artwork.py`; `docs/redesign-meta-handoff.md` |
| install | NEW `src/gamedock/install_pipeline.py`, `exe_detect.py`, `installers.py`; `archives.py` (additive helpers only); NEW `tests/test_install_pipeline.py`, `tests/test_exe_detect.py`, `tests/test_installers.py`; `docs/redesign-install-handoff.md` |
| updates | NEW `src/gamedock/settings.py`, `selfupdate.py`, `updates.py`, `sandbox.py`; in `service.py` only the bodies of `_prepare_locked`, `_prepare_windows`, `diagnose_game` and the failure-message paths of `run_game`/`launch_game` (#7); `cli.py` (new subcommands only); `runner.py` only a failure-classification helper; NEW `tests/test_settings.py`, `tests/test_selfupdate.py`, `tests/test_updates.py`, `tests/test_sandbox.py`; `docs/redesign-updates-handoff.md` |
| ui | `src/gamedock/ui/**`, `src/gamedock/assets/**` (keep `gamedock.svg`), `tests/test_ui.py`, `test_catalog_ui.py`, `test_art_fit.py`, `test_visual_ui.py`, `test_visual_integration.py`, NEW `tests/test_redesign_ui.py`; `docs/redesign-ui-handoff.md` |

A child that needs a change in a file it does not own writes the exact request in its handoff (the fakes included).

## Invariants every child keeps

- The #2/#3 guarantees: cancellable owned network work, bounded reads, validated extraction, no automatic execution of
  anything downloaded before the user's click, installers never treated as installed games, no DRM patched or
  emulated, read-only original install roots unless a record opts in.
- No network in unit tests; controlled local servers or seams only.
- Never touch `/home/lino/.local/share/gamedock`, `/home/lino/AI/personal/games/reference/`, the Satisfactory prefix
  or saves, or the main checkout `/home/lino/AI/personal/games/apps/gamedock` (the installed editable app, in use).
- No game, installer or Proton process is started by tests or probes; Qt runs with `QT_QPA_PLATFORM=offscreen`; no
  window ever opens on the owner's monitors.
- Spanish user-facing strings first, English parity, no em dashes.

## Contract updates after the first wave (parent, 2026-11-10)

These supersede the sections above where they differ. Each comes from a measurement or a delivered branch.

- **Latest release** (parent decision from the meta child's measurement, the owner did not state it): pages of one game
  are ordered by release identity first (`catalog_titles.release_identity`: build number, else a dated, single-number
  or dotted version, compared within the same scheme), and by sitemap `lastmod` only when two pages carry no
  comparable identity. The game's dominant scheme ranks first. Update detection uses the same comparator: a record is
  outdated only when the latest page is strictly newer than its `source_entry_id` page. Reason: the source re-dates
  thousands of old pages at once; the lastmod-first rule picked another latest page for 4,290 of 27,278 games.
  The "Más recientes" sort follows each game's latest release date (the date of the page the rule picks),
  so a bulk re-dating of old pages no longer floods it.
- `CatalogService.game_details(key, ...)` may return a page whose `key` differs (the page's real heading moved it):
  follow `page["key"]`.
- `CatalogService` real shapes: `stats() -> {"indexed", "last_sync": ISO str, "complete"}`;
  `sync_index(...) -> {"indexed", "sitemaps_done", "sitemaps_total", "complete", "errors", "changed_sitemaps"}`;
  extra helpers used by `artwork.library_art`: `steam_art(appid, *, cover=True, hero=False, cancel=None)`,
  `steam_appid_for(title, *, cancel=None)` and the `steam` attribute (a `steam_store.SteamStore`).
  The first grouped call on the owner's 95,780 pages takes about 5 s once per parser version: workers only.
- `GameService.diagnose_game` adds a top-level `sandbox` key (the `sandbox_health()` dict).
- `check_updates` and `apply_app_update` report progress as `{"phase", "message"}`: phases `catalog`, `app`,
  `games`, `done`, and `check`, `merge`, `deps`, `done`.
- Records gain the protected `last_action` (set by failures only, cleared by the next success); `game_status` and
  therefore `launch_game` results carry `action` (`"repair_sandbox"` after a run that died in the sandbox or a dead
  portal at preparation, else `""`).
- `InstallService`: the real service skips stages that do not apply, in both modes (no `installing` for a portable
  archive, no `shortcut` when disabled); `Install.progress` is the current stage's fraction. Defaults: `runner` is
  `installers.ProtonRunner()`, settings are read from `settings.json` on every call, so the UI passes neither.
- "Solo descargar" is UI-side: `start(..., mode="steps")`, then `resume` until `next_stage == "extracting"`.
- #8: `CatalogService.recommend_version(key, *, cancel=None) -> {"key", "entry_id", "link", "checked", "loaded", "page"}`: the newest version with an `"auto"` link ("Recomendada"), reading unread pages newest first (the newest plus at most `catalog.RECOMMEND_PAGES` = 5 older per call, cached pages free, nothing downloaded); `entry_id`/`link` `""` when no checked version installs by itself; `page` is the `get_game` page.

## Software (#13, second wave)

Read-only inventory in NEW `gamedock.components` (no Qt, nothing executed, bounded reads). `GameService` adds:

```python
software_inventory(*, cancel=None) -> {"runners": [Runner], "layers": [Layer], "unmatched": [GameRef],
                                       "scanned_at": float}
game_software(game_id) -> GameSoftware
set_game_software(game_id, *, runtime_id=None, renderer=None) -> record   # validated, saved with update_game
runner_releases(*, cancel=None) -> [Release]                               # milestone 4 (GE-Proton)
install_runner(tag, *, progress=None, cancel=None) -> Runner               # milestone 4
```

```python
Runner = {"id": "<backend>:<folder>",     # the runtime_id records store (same as runtimes.discover)
          "name": str, "folder": str, "kind": "proton" | "ge-proton" | "custom",
          "backend": "flatpak" | "native", "source": "steam" | "compatibilitytools.d", "path": str,
          "proton_path": str, "runtime_path": str, "steam_root": str,
          "version": str, "wine": str, "dxvk": str, "vkd3d": str, "nvapi": str,   # "" when unreadable
          "runtime": str,                 # Steam Linux Runtime folder the tool requires
          "available": bool, "reason": "" | "incomplete" | "runtime_missing",
          "detected": {field: "how it was read"},
          "games": [{"id", "name", "auto": bool}]}          # software_inventory only
Layer = {"id": "dxvk" | "vkd3d", "name": str, "apis": ["dx9", "dx10", "dx11"] | ["dx12"], "target": "vulkan",
         "versions": {runner_id: str}}
GameRef = {"id", "name", "auto", "runtime_id"}          # a game whose configured runner is not found
GameSoftware = {"game_id", "platform", "engine", "runtime_id", "auto": bool,
                "runner": Runner | None,                # what the next Jugar/Preparar uses
                "runners": [{"id", "name", "version", "backend", "available"}],   # the choices
                "renderer": str, "renderers": ["auto", "dx11", "dx12", "vulkan"],  # choices for this game
                "direct3d": {"exe", "imports": [dll], "apis": [api], "renderers": [str],
                             "runtime_loaded": bool, "how": "imports" | "unreal-rhi" | "runtime" | "none",
                             "error": str},
                "prefix": None | {"path", "exists", "kind": "proton" | "wine" | "missing",
                                  "proton_version", "built_by", "truncated": bool, "detected": {},
                                  "dependencies": [{"name", "version", "publisher", "view": "64" | "32",
                                                    "component": bool, "from_wine": bool, "how": "registry"}],
                                  "dlls": [{"family", "files", "native": [str],
                                            "origin": "wine" | "native" | "mixed", "how"}]}}
Release = {"tag": "GE-Proton11-12", "name", "date": "2026-11-03", "prerelease": bool, "folder": str,
           "tarball_name", "tarball_url", "size": int, "checksum_url", "sha256": str,   # "" when GitHub gives none
           "installed": bool, "target": str}       # target: the compatibilitytools.d it would go to
# install_runner progress: {"phase": "verify" | "download" | "extract" | "done", "done": int, "total": int};
# cancel raises GameDockError("Cancelado"); failures leave nothing behind (no .part, no staging folder).
```

`runner_releases` reads only GitHub's release list (`api.github.com`); `install_runner` downloads from the
allow-listed hosts (`api.github.com`, `github.com`, `objects.githubusercontent.com`,
`release-assets.githubusercontent.com`) through `catalog_http`, checks free space (4x the tarball), verifies the
release's `.sha512sum` (and GitHub's sha256 digest), extracts member by member (one top folder, no `..`, no
absolute or escaping links, no devices) into a staging folder and moves it into the `compatibilitytools.d` of
the Steam whose runner "auto" resolves to. One install at a time per process.

`list_runtimes()` also returns available runners from the Flatpak's `data/Steam/compatibilitytools.d`. Measured
2026-11-10: "Proton Hotfix" on the owner's machine is a 40 KB leftover (no `proton` script, no `version`, no
`appmanifest_2180100.acf`): Steam removed it, so it is listed as not installed (`reason: "incomplete"`) and is
not a choice until it is installed again from Steam.

## Artwork after #15 (second wave, parent)

- `CatalogService.game_screenshot(key, index, *, cancel=None) -> str`: the full-size (1920x1080) file of the page's
  screenshot `index`, cached under the game's art folder; `""` when there is none. The strip keeps the thumbnails; the
  larger view (`catalog_games.ShotDialog(..., full=)`) shows the thumbnail, then this file. The library game page passes
  the same loader (`GameView.full_loader`, set by the window).
- Cover chain: `library_600x900.jpg` on the CDN, then the item API's portrait (`IStoreBrowseService/GetItems` on
  `api.steampowered.com`, keyless, up to 50 apps per request, URLs refused unless they stay on Steam), then the header
  (landscape, stored as `header.jpg`, never as the cover).
- Pace: the store and the item API keep 1 request per second, burst 4; CDN images have their own bucket (8 per second,
  burst 8) and stop for 2 minutes after a 429 or 5xx.
- Library page details: an answer with Steam's data (a description or a screenshot) is kept for the session; an empty
  answer is asked again the next time the reader opens the page.


## Marks and "Para ti" (#14, likes child)

```python
set_mark(key, mark) -> {"key": str, "mark": str}   # "like" (Me gusta), "love" (Me encanta) or "" (clear)
marks() -> {key: "like" | "love"}                   # local only
get_game(key)["mark"]                               # "" | "like" | "love" (GameCard rows of search_games: no field)
recommend_games(*, limit=30, cancel=None) -> {"items": [GameCard | {"reason_key": str, "reason_title": str,
                                                        "reason_mark": "like" | "love", "score": float}],
                                 "marked": int, "pending": int, "scored": int}   # local only, best first
enrich_recommendations(*, progress=None, cancel=None) -> {"requests": int, "items": int, "matched": int,
                                                         "similar": int, "errors": [str]}
```

- One mark per game, stored in the catalog database (`marks`), kept across restarts; unknown games and other marks
  raise `GameDockError`.
- `recommend_games` never lists installed games (the `set_library` records: their `source_key`, else the key of
  their name) or marked ones; `pending` counts marked games with nothing to compare yet, `scored` the catalog games
  the recommender can compare (its coverage). Scoring is `gamedock.recommend`: cosine of Steam store tag weights
  (generic tags such as Indie, Singleplayer or Co-op left out), genres when a side has no tags, a small bonus for a
  shared developer or publisher; "love" weighs 2, "like" 1; the reason is the marked game that contributed most.
- #20: every game the classification described is compared: the classification stores each app's tag weights,
  developers and publishers with the enrichment's helper (`steam_items`), from the same GetItems answer. A catalog
  classified before that compares by the stored tag order (`recommend.order_weights`: the first of n tags weighs n)
  until the next weekly pass. The ranking is kept in the service until a mark, the library or the stored Steam data
  changes (`CatalogService._for_you_stamp`), one ranking runs at a time and a second caller gets the first one's;
  `cancel` stops a ranking under way with `GameDockError("Cancelado")`. The catalog panel asks for it in a worker
  (`catalog_games.FOR_YOU_PREPARE_MS` after the session's first screen, after a mark, a library change or the end of
  a classification) and only while something is marked, so opening "Para ti" shows the list at once.
- `enrich_recommendations` (worker only): the marked games' Steam apps (cached match, else one store search), one
  `IStoreBrowseService/GetItems` request per 50 apps (store tags, developers, publishers; at most
  `catalog.ENRICH_BATCHES` per run), and once a week per marked app `catalog.ENRICH_QUERIES` = 2
  `IStoreQueryService/Query` requests (keyless, `api.steampowered.com`, sort 12 = best sellers first) for released
  games with its strongest defining tags; look-alikes whose name is exactly a catalog game are stored with their
  tags and recorded as that game's Steam match. Store pace (1 per second, background reserve), cached a week,
  Steam failures in `errors`, cancellation raises `GameDockError("Cancelado")`. Progress: `{"phase": "match" |
  "items" | "similar" | "done", "done": int, "total": int}`.
- Measured on a copy of the owner's catalog (`docs/evidence/2026-11-10-wave2/likes-coverage.json`): 21 of 27,618
  games comparable before; Satisfactory marked "Me encanta" and one enrichment (4 requests, 3.9 s): 146.
- Best sellers among near-equals (parent, #14 review): each look-alike keeps its best place in this week's Query
  answers (`steam_rank`, 0 = first; an older place is replaced). Its popularity is `1 - place / 100` (0 when
  unknown) and multiplies its score by `1 + recommend.POPULARITY_WEIGHT * popularity` (0.1): a best seller leads
  games that are nearly as alike, a clearly less alike game is never lifted above. Measured: Satisfactory's first
  15 look-alikes scored within 13 %; Factorio, fifth in the store's best sellers for its tags, ranked fourth.
- Every mark shows near the top (parent, #14 review): after scoring, `recommend.share` interleaves the games of each
  reason in proportion to its mark's weight (two games like a "Me encanta", one like a "Me gusta", and so on); inside
  a reason the score order stays, and with one marked game nothing changes. Measured: with Satisfactory "Me encanta"
  and Stardew Valley "Me gusta" on a copy of his catalog, the first game like Stardew Valley was 28th by score.


## Release order inside a game (#16, order child)

One order, `catalog._rank_keys`, stored as `entries.rank_key` and read by the card (`latest_label`, `latest_date`),
`get_game()["versions"]` (newest first, so "Recomendada"), `recommend_version` and `check_game_updates`. No API shape
changes.

- Inside one naming scheme (Steam build, dotted version, plain number, date-named) the release value decides (#4).
- Across schemes, dated evidence decides: a date-named release's own day; else the sitemap lastmod when it is in no
  re-date batch (a minute with 30+ pages catalog-wide, or 3+ pages of the game each within 10 minutes of the
  previous); a build page whose read heading names its slug's own build counts at most 60 days after its build's date
  on the build clock; a batch-dated build page takes its clock date. The clock maps Steam build numbers to dates from
  the catalog's own build pages (25th percentile per 100,000 builds, monotone fit; numbers outside it get no date).
- A release is placed at the earliest evidence of itself and the higher releases of its scheme; undated releases as
  low as their neighbours allow; ties fall back to the scheme most pages use. Pages naming no release come last.
- `check_game_updates`: a page is an update when it ranks above the installed one and is not the same release; a page
  naming no release compares by lastmod.
- `GROUPING_VERSION` = 3: stored games regroup once on the first grouped call (1.5 to 1.7 s on the owner's 27,618
  games); evidence: `docs/evidence/2026-11-11-order/`.
- Mislabelled releases (parent, #16 review): a lastmod is always at or after its page's content, so a release with
  no evidence of its own is never placed after its own last change when a lower release of its scheme has a proven
  date (a date-named release's day, or a page whose read heading names another release than its slug: updated in
  place, so its lastmod is that release's date). Project Zomboid's "v43.15.3" (unchanged since a batch of 2026-04-25;
  Steam news has no 43.x) sits below v42.22.2 (posted in place on 2026-11-10) instead of first. Measured: it changes
  that one game on a copy where its heading was read and none on the owner's own catalog (26 headings read); the
  regroup time is unchanged.

## Release names read for what they are (#17, names child)

`catalog_titles.release_identity(version, build, posted="")` and the new per-game
`catalog_titles.release_identities([(version, build, posted), ...])`, which `catalog._rank_keys` uses. No API shape
changes; labels keep the page's own text ("Build 29022024").

- A day written DDMMYYYY (as a build or a plain number) or DD.MM.YYYY is the "date" scheme with value YYYYMMDD,
  unless its year is before 2014 or the day is after `posted` (the page's lastmod): Remnant 2's "Build 29022024" is
  29 Feb 2024, Back to the Dawn's "Build 15012039" (page of 2024) stays a Steam build. Its day is its evidence; it is
  never dated by the build clock and never feeds it (`_order_evidence`). A date name may carry a letter (20260415a).
- A plain number with a letter hotfix ("0071h") is the "number" scheme (it was "dotted").
- Inside one game, a bare counter (a 3+ digit number, or major.counter with 4+ digits) within a factor two of a
  counter that ends one of the game's dotted versions (3+ numeric parts, last part 3+ digits) reads as that family's
  version with its counter: Killer Bean's "v0061" is 0.100.0061, Luma Island's "v1.20139" is 1.1.0.20139, The
  Universim's "v46191" is the release 1.0.0.46191.
- `GROUPING_VERSION` = 4 (no parsed column changes, so pages are not re-parsed): stored games regroup once on the
  first grouped call, 1.7 s on the owner's 27,618 games (1.5 s before), off the UI thread. 110 games change their first
  page. Evidence: `docs/evidence/2026-11-11-names/`.

## Release names only dates and the clock decide (#18, names2 child)

`catalog._identities(rows, trusted, clock)` gives `_rank_keys` its identities: `release_identities` (#17), then the
readings below, which need a page's trusted lastmod (in no site or game re-date batch) or the build clock. No API
shape changes; labels keep the page's own text. `_regroup` now also selects `grp`.

- A day-shaped build (DDMMYYYY, read as a day by #17) posted within `CLOCK_LATE` (60 days) of the clock's date for
  that Steam build number and more than a year after the day it spells is the Steam build: Aooni's "Build 18112020"
  (posted 2025-05-27, clock 2025-04-19), Idle Fleet's "Build 25012016". Never on a page of the 0xdeadcode group
  (`DAY_GROUPS`), which names its builds by day: Handball 17's "17112016" is 17 Nov 2016, six days after its
  release, though the clock fits.
- A build shaped YYYYMMDD posted 0 to 60 days (`DAY_LATE`) after that day, while the clock dates the number (if at
  all) more than `CLOCK_LATE` after the post, is that day: The Troop's "Build 20241125" (posted 2024-12-04, clock
  2025-10). Such a day still feeds the build clock (deciding needs the clock; 3 pages in his catalog).
- `catalog_titles.decimal_identities(identities, [(version, trusted lastmod or ""), ...])`: in a major whose dotted
  versions all have two numeric parts, the versions read as decimals (0.956 < 0.98 < 0.985; 3.2 < 3.20) when the
  game's dated pairs that the two readings order differently follow the decimals 2+ times and 5 times as often as
  the integers (Liar's Bar 27 to 1, Hellish Quart's 0.x beside its 2026.01.09.0, Dragon is Dead). Hades II's
  counters (72 integer votes) and Fears to Fathom (1.4 < 1.6 < 1.10) keep the dotted reading.
- Plain numbers beside dotted versions (889 pages in 374 games) keep comparing across schemes by dated evidence: no
  rule restores a dropped dot without inventing versions (Cyberpunk's "v208" would read 2.08).
- `GROUPING_VERSION` = 5: stored games regroup once on the first grouped call, 1.9 s on the owner's 27,618 games
  (1.6 s before), off the UI thread. 42 games reorder, 19 change their first page. Evidence:
  `docs/evidence/2026-11-11-names2/`.

## Default runner in Settings (#13, default child)

Lino, 2026-11-11: the Proton chosen in Settings applies to every game; a game made individual on its page keeps
its own. No new runtime dependency; every shape above stays, with these additions:

- Settings key `default_runtime_id`: `""` (default: the first usable runner, as before) or `"<backend>:<folder>"`
  (the `runtime_id` records store; `backend` is `flatpak` or `native`, the folder has no `/`). Other values are
  refused; a stored invalid one reads as `""`. `GameService.update_settings` also refuses a NEW default that is
  not usable now; a saved one Steam removed since is kept (it applies again once Steam installs it).
- `runtimes.pick(found, runtime_id, default="")`: a game's own runner; for `"auto"`/`""`, the default when it is
  usable, else the first usable runner. `runtimes.resolve_default(found, default) -> {"setting", "id", "name",
  "missing": bool}` (`missing`: a non-empty default that is not usable, so "auto" fell back).
- `GameService.default_runtime() -> {"setting", "id", "name", "missing"}`.
- `list_runtimes()` entries gain `"default": bool` (the runner "auto" resolves to); a usable chosen default comes
  first, so a reader taking the first usable runner names it (the window's facts line and runtime row do).
- `Runner` (software_inventory) gains `"default": bool`; `GameSoftware` gains `"default"` (the
  `resolve_default` dict); `runner` already follows the default.
- Every resolution follows it: launch, Preparar and diagnosis (`_runtime_for`), the software info and inventory,
  the GE-Proton install target, and `installers.ProtonRunner.runtime_for` through its `default_runtime` seam (a
  callable returning the id; `""` without it): `InstallService` passes its GameService's setting, read at each
  install from the app's own data dir (parent, #13 review: a default data dir read the wrong settings.json under
  `--data-dir`).
- UI: Settings > Sistema > «Proton» card, row «Proton por defecto» (`setting_default_runtime_id`, the usable
  runners; the runner in use is selected) with the one-line fallback note `settingsDefaultRuntimeNote`. After a
  save the dialog calls `MainWindow.settings_saved(key, values)`, which re-reads the runners and redraws the library
  facts line, the open game page and the Software page. The game section's first runner choice reads «Por
  defecto» («Default»); the Software page captions the default runner «Por defecto», lists games that follow it
  with no mark and a game with its own runner as «<name> (propio)» («(own)»; parent, #13 review: «Satisfactory
  (local) (por defecto)» was cut at 1440 px). The edit dialog's first runtime choice and the help text say «Por
  defecto» too.

## Genre, year, tags, rating and developer (#19, facets child)

Lino, 2026-11-11: «permita organizar el catalogo por genero ano  y eso»; asked about developer and tags: «si estaru bien
tambien». Additive API; every shape above stays.

```python
classify(progress=None, cancel=None) -> {"pages", "apps", "matched", "described", "requests": int, "complete": bool,
                                          "busy": bool, "errors": [str]}          # worker only
search_games(query="", *, sort="recent", offset=0, limit=60, filter="all", genre="", decade="", tags=()) -> ...
facets(query="", *, filter="all", genre="", decade="", tags=()) -> {"total": int,
        "genres": [{"id", "es", "en", "count"}], "decades": [{"id": "2020", "count"}], "tags": [{"id", "es", "en", "count"}],
        "unclassified": {"genre": int, "decade": int}, "any": {"genre": int, "decade": int}}   # local only
get_game(key) adds "genre_tags": [{"id", "es", "en"}], "year": int (0 unknown), "developers": [str],
                    "developer": str, "rating": {"score": 0-9, "percent", "reviews"} | None
```

- `sort`: also `"newest"`, `"oldest"` (first release), `"rating"` (Steam review score, then review count) and
  `"developer"` (A-Z, then title); games without the value come last, and the cards of these sorts carry `year`,
  `rating` and `developer`. `genre`: a tag id of `catalog.GENRES` or `"none"` (no menu genre: unmatched games
  included); `decade`: `"1990"`, `"2020"`... or `"none"` (no year); `tags`: tag ids a game must all carry (at most 20).
- `catalog.GENRES` (parent's reading, his to change): Steam's genres without Indie, Early Access and Free to Play,
  plus the sub-genres and themes his matched games carry most (20 entries, measured counts).
- `classify`: one paged pass of `IStoreQueryService/Query` (keyless, `api.steampowered.com`; sort 2 = app ids
  ascending, measured stable; 1,000 apps a request, release and reviews) into `steam_apps`, at most once a week and
  resumable at its next page; catalog games without a Steam app are matched against that map with
  `steam_store.match`'s tests (`steam_store.match_local`: two apps of one name are decided by a release after the
  game's first catalog page, then five times the reviews, else unmatched); store-search matches are never replaced.
  Then `IStoreBrowseService/GetItems` (200 apps a request) for the matched apps' 20 strongest tags, developers,
  first release and reviews (`steam_facets`), and Steam's tag names in Spanish and English (meta). Store pace with
  the background reserve; one run per database (a second caller gets `busy`). Progress: `{"phase": "facets",
  "step": "store" | "match" | "describe" | "done", "done", "total", "message"}`.
- `sync_index` runs `classify` (result key `"facets"`) once the catalog was classified, so the automatic and the
  manual refresh both do. The UI starts it on the first catalog open of a session when `auto_refresh_catalog` is on,
  and a manual refresh starts it when it never ran.
- A first release is the earliest of `original_release_date`, `original_steam_release_date` and
  `steam_release_date`; an app that left early access without an original date has an unknown one.
- Measured on a copy of his catalog (`docs/evidence/2026-11-11-facets/`): 137,415 store apps in 138 requests, 22,047 of
  27,668 games matched (79.7 %), 22,045 with tags and developers, 21,920 with a year; the classification took
  8.3 min (cut and resumed once), 158.5 MB, the database grew by 17.9 MB.
