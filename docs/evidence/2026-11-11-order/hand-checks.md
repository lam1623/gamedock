# #16 hand checks (2026-11-11)

Twenty games drawn at random (`random.seed(16)`) from the 1,404 games, among 4,128 that mix naming schemes, whose
first page changes under the new order on a copy of the owner's catalog. Data: `hand-checks.json` (built by
`hand_checks.py`). Each row shows the old first page (rule of main 8ac4490) and the new one, with the evidence:
**B** = lastmod in a site-wide re-date batch, *clock* = the build clock's date for that build number, *ev* = the date
the new order used. Dated Steam news of the matched app, and the real heading where the slug was ambiguous (6 of
the 18 page reads in `page-reads.json`).

| # | Game | Old first | New first | Verdict | Why |
|---|---|---|---|---|---|
| 1 | Mortal Glory | Build 15102799 (B; clock 2024-07-27) | v1.8.1 (2025-08-13) | same release | News: "Update 1.8.1" 2024-07-21; the build dates 6 days later on the clock (median error 5 days). Heading "Mortal Glory v1.8.1", an old page posted late. Either names the 1.8.1 release. |
| 2 | Roots of Yggdrasil | Build 15878562 (B; clock 2024-10-01) | v1.2 (2025-01-09) | old a bit better | News: Update 1.2 on 2024-09-20, hotfixes 09-23 and 09-30. The build dates with hotfix 2; the v1.2 page (heading "v1.2-P2P") is the same version line, posted later. |
| 3 | Saleblazers | v0.21.0.5 (B) | Build 23919265 (2026-09-26; clock 2026-06-14) | right | Heading read: "Saleblazers Free Download (v0.21.3.4)", updated in place; news has v0.21.3.5 on 2026-10-06. v0.21.3.4 is newer than v0.21.0.5. |
| 4 | It Takes Two | v1.0.04 (B) | v20241213 (ev = its name, 2024-12-13) | right | A date-named release of December 2024 against an undated v1.0.04 (batch only). |
| 5 | Perennial Order | v1.0.3 (B) | Build 16825804 (2025-12-26; clock 2024-12-26) | right | News: Version 1.0.3 on 2024-09-19; the build dates three months after it on the clock. |
| 6 | GIFT | v2024.05.08 (2024-05-09) | Build 14579595 (B; clock 2024-06-04) | right | The version names 8 May 2024; the build dates 4 June 2024. |
| 7 | Re-Entry | Build 22317438 (2026-03-13; clock 2026-03-15) | v1.0.84 (2026-08-23) | probably right | Both lastmods agree with the clock and lie in no batch; no Steam match for news. |
| 8 | Academy Love Saga: Tennis Angel | Build 18385933 (2025-05-10; clock 2025-05-06) | v1.10 (2025-08-25) | probably right | Same: consistent dates, no patch titles in the news. |
| 9 | Paradise Lust | v1.1.5n (2025-09-12) | Build 23247944 (B; clock 2026-05-17) | right | News: Hotfix 1.1.5n 2025-09-11, Hotfix 1.1.5t 2026-05-15: the build is the May 2026 one. |
| 10 | Wanderstop | Build 18352510 (2025-06-14; clock 2025-05-06) | v15559 (2026-02-09) | probably right | Heading "Wanderstop v15559" (an old-style page, not updated in place), posted 2026-02-09 outside any batch; the build is of May 2025. |
| 11 | Hookah Haze | Build 14939645 (B; clock 2024-07-07) | v1.0.3 (2024-08-30) | right | News: "1.0.3 Update Notice" 2024-08-28, after the July build. |
| 12 | Gravity Circuit | Build 15650081 (one copy 2026-10-25, one in B; clock 2024-09-11) | v1.2.1 (2024-10-02) | same release | News: Patch 1.2.1 on 2024-09-10, the build's clock date. A release takes the earliest evidence of its pages, so the 2026 copy (a re-date) does not lift it. |
| 13 | Two Point Hospital | v1.30.0 (B) | Build 17363660 (B; clock 2025-02-14) | unverified | Both lastmods are batches; the build is dated by the clock, v1.30.0 by nothing; no news title names 1.30. |
| 14 | GeoDepths | Build 14105769 (B; clock 2024-04-28) | v1.2.152 (2024-04-25) | right | News: "Patch #1 - 1.2.152" 2024-04-24. The build's own first page is dated 2024-04-21, the same minute as v1.2.151. |
| 15 | A Game About Feeding A Black Hole | Build 21305563 (2026-01-01; clock 2025-12-30) | v1.4.1 (2026-03-21) | right | News: "Hotfix #1 - Patch 1.4.1" 2026-03-24. |
| 16 | Kiborg | v20260623 (B; ev = its name, 2026-06-23) | Build 24655420 (2026-09-15; clock 2026-08-13) | right | The build dates August 2026 on the clock, after the June date in the old page's name. |
| 17 | Knights of the Chalice 2 | v1.98 (2026-03-05) | Build 23436539 (2026-05-29; clock 2026-05-30) | right | News: Version 1.98 on 2026-02-23, Version 2.00 on 2026-05-27: the build is 2.00's. |
| 18 | Manor Lords | v0.8.065 (2026-04-30) | Build 23801833 (2026-11-01; clock 2026-06-14) | right | Heading read: "Manor Lords Free Download (v0.8.109)", updated in place; news: 0.8.065 beta 2026-03-17, 0.8.117 promoted 2026-10-31. |
| 19 | Wildmender | Build 14349984 (B; clock 2024-05-14) | v210d (2025-09-17) | probably right | Heading "Wildmender v210d" (old style); posted 2025-09-17 outside any batch, after the May 2024 build. |
| 20 | Desvelado | v1.1.1 (2024-12-27) | Build 18819722 (2025-09-15; clock 2025-06-15) | right | News: v1.1.1 on 2024-10-21; the build dates June 2025. |

Tally: 12 right on dated outside evidence (Steam news, a read heading, the build clock or a date in the release's
name), 4 probably right (consistent dates, nothing outside to check), 2 the same release either way, 1 where the old
page was a little more precise (the same version line, the old one naming its last hotfix build), 1 unverified. None
puts an older release first where the evidence says otherwise.

## Project Zomboid, before and after

On the as-parent copy (its `build-23177452` page read: heading "Project Zomboid Free Download (v42.22.2)"):

| # | Before (main 8ac4490) | After (this branch) | Evidence date used |
|---|---|---|---|
| 1 | Build 22869276 | v43.15.3 | 2026-11-10 (undated, batch only: at least the newest version below it) |
| 2 | Build 22695648 | **v42.22.2** | 2026-11-10 (its lastmod, the in-place update) |
| 3 | Build 22583186 | v42.20.4 | 2026-08-28 |
| 4 | Build 22430415 | v42.17.0 | 2026-04-29 |
| 5 | Build 22398652 | Build 22869276 | 2026-04-19 (clock) |
| 6 | Build 22296185 | Build 22695648 | 2026-04-08 (clock) |
| ... | v42.22.2 is 37th | builds by number, then v42.14.1 and v42.13.1 below the batch builds | |

On the copy of his own catalog (the page still carries its slug title): Build 23177452 (2026-11-10) stays first before
and after; v43.15.3 moves from 37th (below all 36 builds) to second; the builds of the April batch follow v42.20.4 and
v42.17.0. Opening the game reads that page's heading and gives the as-parent order above.

v43.15.3: its heading and all 24 mirror file names say `Project.Zomboid.v43.15.3-0xdeadcode`; Steam news shows no 43.x
at all (42.15.0 to 42.15.2 shipped in March 2026, 42.22.2 on 2026-11-09). It is a mislabelled release, and only that
outside source shows it; inside the version scheme the value order (#4) keeps it above v42.22.2.
