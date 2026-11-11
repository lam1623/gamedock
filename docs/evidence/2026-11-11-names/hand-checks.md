# #17 hand checks: 15 games whose first page changes (2026-11-11)

Old = first page under main `07c80b6` on a copy of his catalog; new = this branch (`order-*.json` dumps of
`measure_names.py`, both from the same copy). "ev" is the evidence date the order placed the page at. Sources: Steam
news (`hand_checks.py`, `hand-checks.json`: 14 GetNewsForApp requests, 1.5 s apart; Killer Bean's news, a store search
for Killer Bean and one for Luma Island were read while writing the tests: 17 requests in all). No catalog page was
read (0 of the 30 allowed): every case is decided by the page names, their lastmods and Steam news.

Result: 11 right, 3 probably right, 1 unverified, 0 wrong.

| Game | Old first | New first | Verdict and why |
|---|---|---|---|
| Remnant 2 | Build 29022024 (re-dated 2026-09-06; the old clock dated it 2026-08-27) | Build 23042024 (its day, 2024-04-23) | Right. Three 0xdeadcode pages name days; 23 Apr 2024 is the latest of them and later than v410.790 (2024-03-15). Old: a Feb 2024 day ranked first as the biggest "build number". |
| Enshrouded | Build 30012024 (the old clock dated this Jan 2024 day 2026-08-27) | Build 11052026 (2026-05-11) | Probably right. The old first was a day of Jan 2024. The new first is the latest day page; the game's own version numbers (v1024233, highest, placed 2025-11-12) sit below it: Steam news gives version 1267041 for 1.0.0.1 on 2026-10-15, so 1024233 is well before 1.0, consistent with a date before May 2026. |
| Ready or Not | v117216 (game batch, ev 2025-08-09) | Build 05052026 (2026-05-05) | Right. Steam news: "Ready or Not v1.4.3 Changelog" on 2026-05-05, the day the page names. |
| Warhammer: Vermintide 2 | Build 20122023 (day 2023-12-20; old clock 2025-09-28) | Build 13062024 (2024-06-13) | Right. Two day pages: June 2024 is after December 2023. |
| Squad | Build 25092025 (a re-dated copy, ev 2025-10-01) | Build 23056220 (2026-05-14) | Right. A Steam build of May 2026 is after the day 25 Sep 2025 (Squad ships monthly hotfixes: 10.6.x in Oct 2026 news). |
| ULTRAKILL | Build 24122023 (day 2023-12-24; the old clock dated it 2026-08-11) | Build 22957324 (2026-04-26) | Right. Steam news: Patch 17d4 on 2026-04-25. |
| Killer Bean | v0061 (lastmod 2026-10-31) | v0071h | Right. Steam news: v0061 on 2026-06-29, v0071 on 2026-08-21 (h: its hotfix); v0.100.055 on 2026-06-09, then v0056. |
| Baldur's Gate 3 | v4.1.1.7151330 (GOG, posted 2026-10-17) | v7209685 Deluxe Edition (posted 2026-03-30) | Probably right. 7209685 is the higher counter of the 4.1.1 family and was posted four days after Steam's "Hotfix #36 Now Live!" (2026-03-26), the last patch in the news; 4.1.1.6995620 (2025-11-21) matches Hotfix #35. 7151330 sits between them: an earlier or GOG build, never a later patch. |
| Sons of the Forest | v53951 (2025-01-22) | Build 20228174 (2025-10-06) | Right. Steam news: "Unity security update" on 2025-10-03, the last one. Old: day pages read as the highest build numbers capped every build page at 2024-02-23, so Build 20228174 was 22nd. |
| Grand Theft Auto V | v1.3351 (site batch, no own date) | v1.73 (2026-08-31) | Unverified. v1.3351 now reads as build 3351 of the 1.0.x family (1.0.3179, 1.0.3258), so the two-part 1.73 page (posted 2026-08-31) outranks it; Steam news gives no version numbers to settle 1.73 against build 3351. |
| Subnautica: Below Zero | v31.05.2024 (read as 31.5.2024) | v02.07.2024 (its day, 2024-07-02) | Right. Both are days named by the release group; 2 July comes after 31 May. |
| Kenshi | v15.02.2024 (read as version 15.2.2024) | v1.0.68f (2024-04-26) | Right. Steam news: 1.0.65 hotfix on 2024-02-22 and 1.0.68 on 2024-04-01, both after 15 Feb 2024. |
| Subnautica | v11032024 (read as the number 11,032,024) | v83031 (2025-10-04) | Right. Steam news: "Subnautica Security Hotfix" on 2025-10-03, the last patch; 11 Mar 2024 is far older. |
| Luma Island | Build 24648414 (site batch, clock 2026-08-13) | v1.1.11.26948 (posted 2026-11-09) | Probably right. Old: v1.20139 (2025) ranked as the top dotted version and capped the whole family at 2025-03-06. Now it reads as counter 20139, so v1.1.11.26948 keeps its own date. Steam news: 1.1.10 on 2026-05-05, then the summer update on 2026-08-11 (no version given), so 1.1.11 is that release or a later one. |
| Longvinter | Build 27032025 (day 2025-03-27) | Build 27012026 (day 2026-01-27) | Right. Two day pages compared as numbers (27032025 > 27012026); Steam news has bug-fix releases on 2026-01-08 and 2026-01-15, so a January 2026 build exists. |
