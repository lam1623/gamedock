# Brief: #15 covers and screenshots appear fast (child: artspeed)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/15. Lino: «ademas se demora en mostrar las captunas y
las caratulas». Read `docs/evidence/2026-11-10-redesign/COMMON.md`, then `docs/evidence/2026-11-10-wave2/WAVE.md`.
Branch `fix/15-slow-art`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-15-slow-art`.

## Measured (parent)

- Every Steam request (store search, app details, images) waits on one token bucket: `steam_store.py` `RATE = 1.0`
  request per second, `BURST = 4`.
- The catalog grid fetches art for at most 2 cards at a time from a queue of 8 (`ui/catalog_games.py` `ART_RUNNING`,
  `ART_QUEUE`).
- His catalog: 27,618 games; 35 with `art_appid`; `steam_matches` 41 rows; `steam_images` 19 rows. The first view of
  each card searches the store by title.
- The parent's real-data previews (1440x900): after 45 s most visible cards still showed the title-only cover.
- #14 (Me gusta / Me encanta and recommendations) runs after you and will build on your Steam matches: keep every
  title-to-appid result stored per game key.

## Work, in order (commit after each)

1. Measure before changing code, and commit the probe under `docs/evidence/2026-11-10-wave2/`: with the real services
   over a copy of his data, open the catalog (first screen at 1440x900), scroll one screen, open Satisfactory's page
   and one never opened; log per request the host, the kind (store search, app details, CDN image), the time waiting in
   the limiter, the transfer time and the bytes, and per card and page the time to the first and the last image. Cap
   the probe (about 150 requests). Put the numbers in the handoff.
2. Fix what the numbers name, smallest change first, measuring again after each. Candidates, to keep or drop by the
   numbers: Steam CDN images on a bounded parallel path outside the store's 1 per second bucket; more visible cards
   fetched at once, visible first, the next screen prefetched; cached art painted without a worker round trip; a
   remembered "no match" so a title is not searched on every view (retried after some days); screenshot thumbnails in
   the strip with the full image on open; a cheaper way to match many titles at once if Steam offers one publicly
   (measure it; keep the per-title search as the fallback). The store API keeps its current politeness.
3. Targets: the matched covers of the first screen within 5 s of opening the catalog after a first visit, and a game
   page's screenshots within 3 s; say what a first visit costs and why. Tests with local servers only.
4. Before and after: the numbers, and real-data captures of the catalog at 5 s and 15 s after opening, in the handoff.
