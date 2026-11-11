# Brief: #10 a better app icon (child: icon)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/10. Lino: «bien me gusta mejora el icono de la app».
Read `docs/evidence/2026-11-10-redesign/COMMON.md`, then `docs/evidence/2026-11-10-wave2/WAVE.md` (ownership and the
rules of this wave). Branch `feat/10-app-icon`, worktree
`/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-10-app-icon`.

## Facts (parent)

- Current icon: `src/gamedock/assets/gamedock.svg` (520 bytes). `cli.py` sets it as the window icon with
  `setDesktopFileName("gamedock")`; `desktop.py` writes the desktop entries (his: `~/.local/share/applications/gamedock.desktop`
  and `~/Desktop/GameDock.desktop`, `Icon=` the absolute path of that SVG). The sidebar brand mark is `ui/art.py`
  `brand_mark(28)`: check whether it draws the same mark; if it does, the new mark must work there too.
- Identity: graphite and violet with Inter (tokens in `ui/styles.py`); his reference look is his Stallion app
  (graphite + violet). His rules: no text in the icon, no sparkle (reads as AI to him), one accent, no glows.
- Read his desktop session read-only (`systemctl --user show-environment`: desktop, Wayland or X11) to know where the
  icon shows (dock, app grid, window switcher).

## Work, in order (commit after each)

1. Alternatives, within about 30 minutes of starting: three or four directions for a game library and launcher mark,
   each an SVG on a 256 grid, with a tuned small variant when 16-32 px needs it. Render each at 16, 24, 32, 48, 64, 128
   and 256 px on a dark and a light panel, in a mock dock row beside three neutral placeholder icons (no real brands),
   and as the sidebar brand mark at 28 px. Put them in `docs/design/2026-11-10-icon/`: one `index.html` (a section per
   direction) and one `viewer.html` (a menu of directions on the left, one state at a time as large as the window,
   Left/Right to step, the state chosen from JS by `#`, images with `?v=<mtime>`). Look at every render yourself.
2. Apply your recommended direction as the app icon until the owner picks: replace `gamedock.svg`, add PNG sizes under
   `src/gamedock/assets/app-icon/`, and make the entries GameDock writes show the icon crisply in his dock and app grid
   (measure what his desktop uses for a window whose app id is `gamedock`: the entry's `Icon=` path, or a hicolor
   theme icon installed under the user's data dir; say why). Tests for `desktop.py` in tmp dirs only. You may edit the
   `package-data` line of `pyproject.toml` if a new asset folder needs it.
3. Handoff: which direction is applied and why, the render paths, and how to switch to another direction (one copy).
   The parent publishes the page and the owner picks.

Ownership: the icon row of WAVE.md plus the `package-data` line of `pyproject.toml`.
