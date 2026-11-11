# Redesign handoff: likes child (#14, Me gusta / Me encanta and "Para ti")

Branch `feat/14-likes`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-14-likes`, base main
`a9e29dc` plus the brief commit `5b40a20`. Lino, 2026-11-10: «y marcar me encata me gusta y que te recomiende en
base a eso».

## M1 Marks (in progress record, updated per milestone)

- `CatalogService.set_mark(key, mark) -> {"key", "mark"}` (`"like"`, `"love"` or `""` to clear; one mark per game),
  `marks() -> {key: mark}`, and `get_game(key)["mark"]`. Stored in the catalog database (`marks` table), so they
  survive restarts. Unknown games, bad keys and other marks raise `GameDockError`.
- `ui/catalog_games.MarkButtons`: thumbs-up and heart (Lucide 1.71.0, `assets/icons/thumbs-up.svg` and `heart.svg`,
  copied unmodified from the same tarball `PROVENANCE.txt` names, sha256 checked) in muted ink (`TEXT_2`); the set
  mark takes the selected style (white 8 % fill, `TEXT_3` hairline) and a solid white glyph. No accent colour.
- Catalog game page: the two buttons after the actions (`catalogLikeButton`, `catalogLoveButton`); writes run in a
  one-thread runner (click order kept); a refused write reverts the buttons and says so in the status line.
- Library game page (`GameView`): the same pair (`libraryLikeButton`, `libraryLoveButton`) for the matched catalog
  key (`info["key"]` of `artwork.library_details`), hidden without a match. The page reaches the catalog through
  `GameView.catalog_provider`, or the window's `catalog_service` when it is unset (request 1 below).
