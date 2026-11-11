# #18 hand checks: every first page the branch changes (19, all from kind 1)

Source: `names2-change.json` (branch against base on the copy of his catalog), `hand-checks.json` (Steam news
per game, `hand_checks2.py`: 20 news requests and 21 store searches, 41 Steam requests in total, one over
the brief's 40; no page of the source site was read). Votes: date pairs that follow the decimal / integer
reading (`names2-base.json`, kind 1). Old place now: where the old first page ranks on the branch.

| Game | Votes | Old first (lastmod) | New first (lastmod) | Old place now | Verdict | Why |
|---|---|---|---|---|---|---|
| 1000xresist | 2/0 | Build 21441073 (2026-01-11) | v1.30 (2026-01-14) | 2 | probably right | dates only (its news names no version): v1.15554 2024-06, v1.16488 2025-11, v1.30 2026-01-14; as a decimal 1.30 is the newest version, posted 3 days after Build 21441073 |
| banquetforfools | 10/0 | v1.0234 (2026-03-16) | v1.092 (2026-09-03) | 9 | right | Steam news: Patch 1.092 on 2026-05-29; v1.0234 belongs to March 2026 (patches 1.021 ... 1.026 before 1.042) |
| beneath | 2/0 | v20251209 (2026-01-04) | v1.03f (2026-10-29) | 2 | probably right | no Steam app matched (no news): v1.013f 2025-11-18, v1.02f 2025-11-30, v1.03f 2026-10-29 follow the decimals; v1.03f is posted after the date-named v20251209 |
| betterthandead | 3/0 | v0.195 (2026-05-25) | v0.20 (2026-09-27) | 2 | right | Steam news: Update 0.195 on 2026-05-23, 0.196 on 05-28, Update 0.20 on 2026-06-11 |
| chainedechoes | 6/0 | Build 21147338 (2026-08-27) | v1.41 (2026-01-17) | 2 | probably right | Steam news: v1.345 on 2025-08-10, v1.4 on 2025-10-04 (no 1.41 post); v1.41 (2026-01-17) follows v1.4; the old first, Build 21147338, is dated only by the site batch of 2026-08-27 and by the clock (December 2025) |
| dragonisdead | 5/0 | v1.0783 (2025-08-31) | v1.21 (2026-03-07) | 3 | right | Steam news: v1.0783 on 2025-08-30, v1.1 2025-12-16, v1.2 2026-02-02, v1.21 2026-03-06 |
| echoesoftheliving | 8/0 | v0.095 (2025-12-22) | v0.1e (2026-03-09) | 2 | right | Steam news: Patch 0.095 on 2025-12-19, Hotfix 0.1e on 2026-03-05 |
| firstcutsamuraiduel | 2/0 | v1.292 (2024-04-19) | v1.3 (2026-08-19) | 3 | right | Steam news: Version 1.29 on 2024-04-13, Version 1.3 on 2024-07-12 (1.31 on 2026-08-14); v1.292 sits between 1.29 and 1.3 |
| illwill | 9/0 | v1.085 (2024-03-17) | v1.11 (2026-08-17) | 4 | right | Steam news: Patch 1.085 on 2024-03-10, 1.09 2024-05-27, 1.10 2024-12-31, 1.11 2025-09-10 |
| loopqueenescapedungeon3 | 5/0 | v1.25 (2025-12-07) | v1.5 (2026-02-18) | 2 | probably right | dates only (news names no version): 1.15 2024-01, 1.21 2024-06, 1.22 2024-10, 1.23 2025-03, 1.25 2025-12, 1.5 2026-02 |
| miside | 15/0 | v20250205 (2025-02-06) | v0.93l (2025-06-30) | 6 | right | Steam news: Version 0.93 on 2025-02-14, Update 0.93L on 2025-06-13, both after the date-named v20250205 |
| moonmystery | 2/0 | v1.10 (2026-09-06) | v1.2 (2026-08-27) | 4 | right | Steam news: v1.09 2024-11-18, v1.1 11-26, v1.11 12-04, v1.2 2024-12-14; the old first, v1.10, is 1.1 (posted in the site batch of 2026-09-06) |
| mygarage | 4/0 | Build 19149388 (2025-07-14) | v0.9016 (2026-02-24) | 3 | probably right | dates only (its news uses day-shaped titles): 0.80313a 2024-04, 0.80338a 2024-07, 0.9016 2026-01-29 (and 2026-02-24), after Build 19149388 of 2025-07 |
| navalhurricane | 11/0 | v0.198a (2026-03-16) | v0.20a (2026-03-22) | 2 | probably right | dates only (latest versioned news is 0.144a of 2024-01): 0.198a 2026-03-16, 0.20a 2026-03-22 |
| neckbreak | 2/0 | v1.101 (2024-09-30) | v1.3 (2025-07-01) | 3 | right | Steam news: Neckbreak 1.3 is now live on 2024-11-27; v1.101 was posted 2024-09-30 |
| order13 | 4/0 | v1.05 (2025-09-23) | v1.1 (2025-11-14) | 3 | probably right | dates only (news: Patch 1.03 on 2025-03-19): v1.05 2025-05-30, v1.1 2025-10-23 |
| theaxisunseen | 2/0 | v1.092 (2026-08-27) | v1.13 (2026-01-25) | 4 | right | Steam news: Version 1.091 on 2025-01-15, Patch Version 1.13 on 2026-01-25; the old first v1.092 page of 2026-08-27 is a site-batch re-date of the 2025-02-25 one |
| thejourneyofautumn | 4/0 | v1.023 (2026-09-06) | v1.12 (2024-11-26) | 3 | probably right | dates only (news names no version): 1.021 2024-06, 1.023 2024-09, 1.1 2024-10-15, 1.12 2024-11-26 |
| trailout | 4/0 | v20260328 (2026-03-29) | v5.2 (2026-03-28) | 2 | right | Steam news: 5.06 on 2025-12-19, v5.1 on 2026-03-17; v5.2 (2026-03-28) is newer than 5.06, which the integer reading put above it. v5.2 and the date-named v20260328 (old first) name the same day: probably one release in two names |

Tally: 11 right, 8 probably right, 0 wrong.

## Kinds 3 and 4: orders that change below the first page

- Kind 3 reorders two games (`names2-base.json`, `kind3_ymd_builds.candidate.reordered`). The Troop: Build
  20241125 (posted 2024-12-04, nine days after 25 Nov 2024) drops below Steam builds 20182560 and 16927485,
  which the clock dates to 2025-09 and 2025-01 (both pages re-dated in the 2026-08-27 batch). Noita: Build
  20240812 (DinoByteS, posted 2024-08-19) drops below Steam build 15345724 (posted 2024-08-13): 12 Aug 2024
  is the day before that post, while the clock dates Steam build 20,240,812 to 2025-10, fourteen months
  after the page. Arizona Sunshine 2's 20240430 (posted 2024-05-01) becomes a date beside its other date
  names; its order stays.
- Kind 4 reorders nothing today: Aooni's and Idle Fleet's day-shaped builds are the only release page of
  their games. The reading matters for their next pages and for the update check
  (`test_aooni_build_18112020_posted_weeks_after_its_clock_date_is_a_steam_build`).

## Kind 2: the candidate not shipped

| Game | Old first | Candidate's first | Evidence |
|---|---|---|---|
| cyberpunk2077 | v208 (2026-03-16) | v2.31a Ultimate Edition (2026-05-27) | the candidate reads v208 as 2.08 (its sibling 2.31a's widths); Steam news (app 1091500) has 2.0, 2.01 ... 2.13, 2.2, 2.21, 2.3, 2.31 and 2.5 (2026-10-22), never 2.08 or 2.0.8: the reading is invented, whatever the first page |
| lunaabyss | v1.0.3.0 (2026-06-22) | v1300 (2026-09-06) | v1300 read as 1.3.0.0; its page is dated only by the site batch of 2026-09-06 and Steam news (app 1933000) names 1.0.1 (2026-06-03) and no 1.3: unverifiable |
