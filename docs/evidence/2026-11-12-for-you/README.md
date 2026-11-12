# #20 "Para ti" over the whole classified catalog, prepared in the background

Lino, 2026-11-12: «Sí por ejemplo que cuando tú abras lo puedes utilizar Pero bueno tampoco quiero que la aplicación
se ponga lenta no que haga como un proceso en segundo plano».

Copies of the owner's data only (sqlite backup API); his catalog is read read-only. Steam answered for real; the
catalog's source site was refused in-process. Measured 2026-11-12 on the worktree build before the merge; the live
check on the installed build is on the issue.

## Copies

- `classify_copy.py`: a fresh copy classified by the installed `6ab2948` (no weights kept): 138 store pages, 22,045
  apps described, 251 requests, 519 s. That copy is the "classified before #20" case.
- `reweigh_copy.py`: the same copy described again with this branch's code (111 requests, 239 s): 22,045 apps with
  their tag weights in `steam_items`, the "classified by #20's build" case.

## The ranking (`measure20.py`, his marks: Battlefield V, Battlefield 3, Battlefield 6, all «Me encanta»)

| copy, build | games compared | first ranking | again |
|---|---|---|---|
| classified by `6ab2948`, installed `6ab2948` | 336 | 0.046 s | 0.035 s |
| classified by `6ab2948`, this branch (tag order) | 22,047 | 0.537 s (rank 0.177 s) | 0.011 s |
| weights kept, this branch | 22,047 | 0.639 s (rank 0.196 s) | 0.014 s |

The first 24 cards are the same games in all three (Battlefield 4, Medal of Honor, Battlefield 1, Battlefield 2042,
Call of Duty titles...): the best-seller tie-break and the 2:1 share keep the known games first; with the tag order
one older shooter (Frontlines: Fuel of War) enters at 20th. `bench_rank.py` (synthetic, 22,047 candidates):
0.20 s with 3 marks, 0.63 s with 10, 1.84 s with 30.

## The window (`probe20.py`, offscreen, 1440x900, a 5 ms precise timer on the UI thread)

| | installed `6ab2948` | this branch |
|---|---|---|
| background preparation | none | 3 s after the first screen, 0.66-0.70 s, in a worker |
| "Para ti" opened after it | 0.042 s (336 games) | 0.019 s (22,047 games, kept ranking) |
| opened again | 0.044 s | 0.023 s |
| after a new mark (Me gusta on Battlefield 4) | 0.061 s | prepared at once (0.82 s), opened in 0.025 s |
| after a restart | | prepared in 0.70 s, opened in 0.020 s |

The first branch run ranked again on every opening (0.73-0.95 s): covers fetched for classified games recorded their
Steam app, which was part of the kept ranking's stamp. Fixed (`test_covers_found_while_browsing_do_not_rank_again`).

## The UI thread while the ranking runs

- `gil_gaps.py` (no window): the UI thread's longest gap 8-15 ms over the ranking's phases (rows 0.15-0.23 s,
  features 0.25 s, rank 0.22 s).
- In the window, at Python's default 5 ms switch interval: 26-42 ms during the preparation (6.5-7.5 ms right before
  it); the UI thread enters Python many times per repaint and waits up to the interval each time.
- `PROBE_SWITCH_MS=1` (`probe-worktree-restart-switch1ms.json`): 14.7-16.1 ms, the preparation as fast
  (0.66-0.69 s against 0.70-0.84 s). The GUI now sets 1 ms (`cli.UI_SWITCH_INTERVAL`).
- The installed build's own gap after the first screen (covers arriving): 28.6 ms with no ranking at all.

## Live check on the installed builds (`live20.sh`, `probe20.py`)

- `646dcaf`, his first open of the new build (fresh copy, automatic refresh on): the catalog classified itself in
  531 s with its progress line, storing 22,045 facets and 22,045 weighted descriptions; at its end "Para ti" was
  prepared (0.69 s, 22,047 games, UI gap 13.5 ms) and opened in 0.011 s, again in 0.019 s; restart 0.024 s.
- `646dcaf`, a catalog classified by `6ab2948`: 22,047 games compared at once by tag order, opened in 0.007 s.
- Two defects found there, fixed in `b189a20`: Steam's answer after "Para ti" was left was not prepared (the next
  opening ranked again, 0.578 s; now 0.012 s), and a liked Battlefield 4 whose look-alikes the loved Battlefields
  take put 8 barely alike games in the first 60 (`share-check-*.json`; `share_rules.py` compares the share rules).

## The UI thread after a mark on a game page (`gapdiag2.sh`, `gapdiag3.sh`)

Longest gap in the second after "Me gusta" on Insurgency: Sandstorm (Steam answering in the background too):

| | runs | median | max |
|---|---|---|---|
| no ranking at all (`PROBE_NO_PREPARE`) | 5 | 28.5 ms | 55.4 ms |
| ranking at 1 ms switch interval | 8 | 38 ms | 113.4 ms |
| ranking at 0.5 ms | 8 | 21.0 ms | 79.6 ms |
| ranking at 0.2 ms | 4 | 21.8 ms | 29.1 ms (the ranking up to 0.9 s) |

Freeing the compared data of 22,047 games in one go took 50 ms (`feat_mem.py`); keeping it between rankings would
hold 58 MB. The ranking now frees it game by game (the catalog page's gap while it is prepared: 7-11 ms) and the GUI
uses 0.5 ms.
