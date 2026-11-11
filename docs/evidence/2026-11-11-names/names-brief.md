# Brief: #17 release names misread inside a naming scheme (child: names)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/17 (read its body and acceptance first).
Read `docs/evidence/2026-11-10-redesign/COMMON.md` (environment, tests, git, handoff, safety), then the rules of
`docs/evidence/2026-11-10-wave2/WAVE.md` (copies only, no windows, his app may be open; its baseline and ownership
table are replaced below), then `docs/redesign-order-handoff.md` and the "Release order inside a game (#16)" section of
`docs/redesign-contract.md`: the order you change was rebuilt yesterday. You are the only child running.
Branch `fix/17-misread-release-names`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/fix-17-misread-release-names`, base main `07c80b6` (the owner's
installed build: full suite 1079 passed, gate `gdgate-parent-wave2h-023545`). Full suites only through
`bash docs/evidence/2026-11-10-redesign/run-gate.sh names "$PWD"` (it now exits 3 when a suite is cut). The suite is
offline. Scratch dir: `/home/lino/AI/personal/games/.tmp/gamedock-names/`.

Not the owner's report: the #16 child found these while measuring his catalog, and the parent filed them.

## Measured (the #16 child and the parent, his catalog read-only, 2026-11-11)

- 96,171 pages in 27,618 games; release identity comes from the title or the URL slug
  (`catalog_titles.parse_title`, `release_identity`, `version_sort`); inside one scheme it alone decides the order.
- 549 build pages carry a day as their "build" (`build-29022024-0xdeadc0de`, DDMMYYYY): they compare as Steam build
  numbers (Remnant 2's "Build 29022024" above "Build 23042024"); the Steam build clock dates some of them falsely
  (23042024 // 100,000 = 230 is inside its range). His catalog today (old order, stamp 2:2) shows Remnant 2 as
  v410.790, v409.464, v408.516, v402.015, then "v402459 Ultimate Edition": check whether that last one is the same
  family read as a plain number.
- Dotted versions that embed a counter: Luma Island "v1.20139" (2025) ranks above "v1.1.11.26948" (2026).
- One family split between the "number" and "dotted" schemes: Killer Bean "v0061" and "v0071h" (its list today:
  v0071h, v0070f, v0.100.058, v0.100.57, v0.100.055).
- Project Zomboid's mislabelled "v43.15.3" is handled by #16's proven-date cap: keep that test green, do not widen it.

## What to deliver

1. A measurement over a copy of his catalog (sqlite backup API) under the base rule: each family above counted (games,
   pages, which first page would change), plus any other misread family you find while measuring, each with three
   real examples. Commit the probe and its JSON under `docs/evidence/2026-11-11-names/`.
2. The fix in the release identity: day-shaped builds read as dates (their day as evidence, never a Steam build number,
   never dated by the build clock); counters and split families compare by what they are, decided from the measured
   examples (write each decision with its evidence in the handoff). Bump `PARSER_VERSION` so stored pages re-parse;
   measure that re-parse on a copy of his catalog (it runs once, on his first catalog open after the update): seconds,
   and what the reader sees meanwhile. If it takes more than a few seconds, keep the UI responsive and say how.
3. Tests first (RED on the base) from the real slugs above; the #4 and #16 cases (`tests/test_version_order.py`,
   `tests/test_catalog_games.py`, `tests/test_catalog_titles.py`) stay green. Smallest change that satisfies this; no
   new module, flag or guard without a failing test that needs it.

## Work, in order (commit after each; first commit within about 15 minutes)

1. RED tests from the facts above. 2. The measurement probe and its JSON. 3. The fix, GREEN, the re-parse measured.
4. 15 changed games checked by hand (Steam news or real headings, at most 30 page reads at the catalog's pace), each
   with the old first page, the new one and why. 5. Full suite through the gate, ruff, handoff, result.

## Ownership (anything else: ask in the handoff)

`src/gamedock/catalog_titles.py`, `src/gamedock/catalog.py` (only where release identity and the clock meet), your own
new test file `tests/test_release_names.py`, `docs/redesign-contract.md` (append a section),
`docs/redesign-names-handoff.md`, `docs/evidence/2026-11-11-names/*`. Existing tests may change only where the new
rule changes an expected identity or order: list each one in the handoff with the reason.

Safety, as in WAVE.md: never run the installed app or touch `~/.local/share/gamedock`; no Proton, Wine, game or
installer; offscreen Qt only; never push. Commits end with `Refs #17`, then a blank line, then the `Co-Authored-By`
trailer (git reads it as a trailer only after a blank line); never a closing keyword. Handoff
`docs/redesign-names-handoff.md` and result `docs/evidence/2026-11-11-names/names-result.json` committed, then report
as COMMON.md says.
