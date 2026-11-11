# Brief: #18 release names still misread (child: names2)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/18 (read its body and acceptance first).
Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety), then the rules of
`docs/evidence/2026-11-10-wave2/WAVE.md` (copies only, no windows, his app may be open; its baseline and ownership
table are replaced below), then `docs/redesign-order-handoff.md` (#16) and `docs/redesign-names-handoff.md` (#17): the
order and the identities you touch were rebuilt in the last hours, and their tests must stay green. You are the only
child running.
Branch `fix/18-release-names-left`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-18-release-names-left`, base main `3f7a5c0` (the owner's
installed build: full suite 1093 passed, gate `gdgate-parent-wave2i-033740`). Full suites only through
`bash docs/evidence/2026-11-10-redesign/run-gate.sh names2 "$PWD"` (exit 3 means the suite was cut). The suite is offline.
Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-names2/`.

Not the owner's report: the #16 and #17 children found these while measuring his catalog; the parent filed them.

## The kinds (measured; details and examples in the issue and in `docs/redesign-names-handoff.md`, "Not fixed")

1. Decimal-style versions whose page dates follow the decimals (Liar's Bar 0.956 above 0.98; Night Runners, Hellish
   Quart, Pyrene, 1000xResist), while in other games "1.16" against "1.9" means the opposite.
2. Numbers that dropped their dot (The Thaumaturge v72719, Cartel Tycoon v1096429) and likely store or GOG build ids
   (Skyrim's GOG v70738, Hollow Knight v7442300): 888 plain-number pages in 373 games beside dotted versions.
3. Builds shaped YYYYMMDD: 46 pages; three provably days (Arizona Sunshine 2 20240430, Noita 20240812, The Troop
   20241125), while real Steam builds 20,0xx,xxx to 20,3xx,xxx share the shape.
4. Day-shaped Steam builds read as days by #17 (parent's check): Aooni "Build 18112020" (posted 2025-05-27; the build
   clock dates 18,112,020 to 2025-04-19) and Idle Fleet "Build 25012016" (posted 2026-08-30; clock 2026-09-02) fit
   Steam builds; their games' first page does not change with the reading today.

## What to deliver

For each kind, in this order of priority (4, 3, 1, 2): measure on a copy of his catalog (sqlite backup API) how many
games and pages it covers and which first pages a candidate rule would change, check changed games by hand (Steam news
or real headings; at most 30 page reads and 40 Steam requests in total, at their paces), and then either ship the rule
(tests first, RED on the base) or leave the kind as it is with the measurement that no rule beats its misorders. Both
outcomes close the kind; write each decision with its evidence in the handoff. Never move the 0xdeadcode days, the
#16 Project Zomboid cases or the #17 families. Smallest change that satisfies this; no new module, flag or guard
without a failing test that needs it. If any rule changes how stored pages rank, bump `GROUPING_VERSION` and measure
the one-time regroup on a copy (seconds; the reader sees skeleton cards meanwhile).

## Work, in order (commit after each; first commit within about 15 minutes)

1. The measurement probe and its JSON under `docs/evidence/2026-11-11-names2/`. 2. Per kind: RED tests, the rule,
GREEN, or the recorded no-rule decision. 3. Hand checks for every changed first page (up to 20), each with the old
first page, the new one and why. 4. Full suite through the gate, ruff, handoff, result.

## Ownership (anything else: ask in the handoff)

`src/gamedock/catalog_titles.py`, `src/gamedock/catalog.py` (only where release identity, evidence and the clock
meet), your own new test file `tests/test_release_names_left.py`, `docs/redesign-contract.md` (append a section),
`docs/redesign-names2-handoff.md`, `docs/evidence/2026-11-11-names2/*`. Existing tests may change only where a shipped
rule changes an expected identity or order: list each one in the handoff with the reason.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock`; no Proton, Wine, game or
installer; offscreen Qt only; never push. Commits end with `Refs #18`, then a blank line, then the `Co-Authored-By`
trailer; never a closing keyword. Handoff `docs/redesign-names2-handoff.md` and result
`docs/evidence/2026-11-11-names2/names2-result.json` committed, then report as COMMON.md says.
