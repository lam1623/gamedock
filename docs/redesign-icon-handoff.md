# Handoff: #10 a better app icon (child: icon)

Branch `feat/10-app-icon`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-10-app-icon`, base
`f5b35f0`. Lino: «bien me gusta mejora el icono de la app».

## What is applied, and why

**D. Grid** is the app icon until the owner picks: the library grid GameDock shows, three graphite cells and one violet
cell with a play cut. Library and launcher in one mark, one accent, no text, no sparkle, no glow.

Why Grid over the other three, from the renders:

- It is the only direction that stays crisp at every size: the small mark sits on the 32 px pixel grid (8 units = 1 px,
  9 px cells, 2 px gaps) and the 16 px mark is drawn on the 16 px grid (5 px cells) without the play cut, which blurred to
  one pixel there. At 16 px the violet cell alone still identifies it.
- The violet cell is the one focal point (the three other cells share one grey), so it reads on Yaru-dark, on a light
  panel and next to colourful dock neighbours.
- A. Shelf reads well but repeats the sidebar's Biblioteca icon (a shelf of books) right under the brand; B. Dock still
  reads as a small computer at 16-24 px; C. Pad is clear but is the generic gamepad every launcher uses, and the current
  mark already is one.

## Review pages and renders (docs/design/2026-11-10-icon/)

- `index.html`: a section per direction plus the comparison and the real-window state. `viewer.html`: menu on the left,
  one state as large as the window, Left/Right to step, the state from `#` in JS (unknown `#`: one reload, then the
  first state), images stamped `?v=<mtime>`. 18 states. Checked with headless Chrome (`--dump-dom`): `#real-sidebar`
  opens "All: Real window: sidebar now and with Grid, 3x (2 of 18)", `#nope` falls back to "Compare all (1 of 18)";
  the `#grid-dock` screenshot was reviewed.
- `compare.png`: all four, 16-128 px, dark and light. Per direction (`shelf/`, `dock/`, `pad/`, `grid/`):
  `sizes-dark.png`, `sizes-light.png` (16-256 px at 1:1 plus 4x zooms of 16/24/32, small mark beside the full mark
  scaled down), `dock.png` (dark and light dock at 64 px beside three neutral placeholders, app grid at 128 px, Alt+Tab at
  96 px), `sidebar.png` (the 28 px mark through QtSvg at 1x and 2x beside the 17 px bold title, and 72 px for the empty
  library). Sources: `<key>/<key>.svg`, `<key>/<key>-small.svg`, `grid/grid-16.svg`.
- `real/sidebar-compare-3x.png`: the real MainWindow, offscreen, over a sqlite backup copy of his library
  (`capture_window.py`): today's sidebar (left) and with the Grid mark drawn from its SVG (right). The full-window
  captures stay in the scratch dir (`.tmp/gamedock-wave2/icon/capture/`), not committed (game art).
- Every render was looked at; fixes made on review: Grid's light top-left cell competed with the violet one (now one
  grey), Grid's 16 px play cut blurred (now a 16 px mark without it), Dock's notched cartridge read as an SD card (now
  grip ridges and a label), the compare rows crowded their labels, the 72 px sidebar label overlapped the 2x render.
- Build: `QT_QPA_PLATFORM=offscreen /home/lino/.venv/bin/python docs/design/2026-11-10-icon/build.py` (librsvg through
  `/usr/bin/python3` for the icons, QtSvg for the sidebar mark, PIL for the sheets; deterministic, a rebuild changes no
  committed PNG).

## Switching to another direction (one step)

```
QT_QPA_PLATFORM=offscreen /home/lino/.venv/bin/python docs/design/2026-11-10-icon/apply.py <shelf|dock|pad|grid>
```

It rewrites `src/gamedock/assets/gamedock.svg`, `assets/app-icon/gamedock-small.svg`, `gamedock-16.svg` (the small mark
when the direction has no 16 px mark) and `gamedock-16.png` to `gamedock-256.png` (librsvg). Then run
`tests/test_app_icon.py`: its last test checks the 16 px pixmap's centre is violet, which holds for Grid only; for another
direction change that one assertion to the new mark's centre colour.

## Where his desktop takes the icon from (measured)

- Session (read-only, `systemctl --user show-environment`, gsettings, Mutter DisplayConfig): Ubuntu GNOME, GNOME Shell
  50.1, Wayland (`XDG_SESSION_TYPE=wayland`); Ubuntu Dock at the bottom, `dash-max-icon-size` 48; eDP-1 2560x1440 at
  scale 1.333 (`scale-monitor-framebuffer` on), so the dock icon is 64 physical px; Yaru-dark, `prefer-dark`.
- On Wayland the Shell ignores the Qt window icon for a window it matches to an app: Qt sends `desktopFileName`
  ("gamedock", set in `cli.py`) as the xdg_toplevel app id, the Shell resolves it to `gamedock.desktop` and draws that
  entry's `Icon=` in the dock, the app grid and Alt+Tab. His entry (`~/.local/share/applications/gamedock.desktop`,
  written by `scripts/install_app.py`) says `Icon=/home/lino/AI/personal/games/apps/gamedock/src/gamedock/assets/gamedock.svg`.
- An absolute SVG path is always the full mark, rendered by librsvg at the requested size (crisp, being vector, but
  never the tuned 16-32 px marks). A theme name, `Icon=gamedock`, makes the Shell pick from
  `$XDG_DATA_HOME/icons/hicolor`: the exact PNG where one exists and the scalable SVG otherwise. Measured with a GTK3
  icon theme (`probe_theme_lookup.py`; St copies this code) over a scratch data dir: 16@1 -> 16x16 PNG, 16@2 -> 32x32,
  24 -> 24x24, 32 -> 32x32, 48@1 -> 48x48, 48@2 -> scalable SVG, 64@2 -> 128x128, 96@1 and 96@2 -> scalable SVG,
  128 -> 128x128.
- Pitfall found and handled: his `~/.local/share/icons/hicolor/icon-theme.cache` (written 2026-11-09, lists only
  `hermes`) has the folder's own mtime. GTK and St trust a cache that is not older than the theme folder, and writing
  `48x48/apps/gamedock.png` does not change `hicolor`'s mtime. On a copy of that cache with the files present and the
  folder not bumped, the lookup returned nothing at every size; after `install_app_icon` (bumps the folder, rebuilds an
  existing cache with `gtk-update-icon-cache -q -t -f`) every size resolved as listed above.

So the decision is the theme icon: `desktop.install_app_icon()` installs it, and the entry should say `Icon=gamedock`
(request 2). Until the parent changes the installer, his entry keeps its absolute path and the dock shows the new full
mark from the stable checkout after the merge and `gamedock update`.

## What changed in code

- `src/gamedock/assets/gamedock.svg`: the Grid full mark (256 grid). `src/gamedock/assets/app-icon/`: the small and 16 px
  marks and PNGs at 16, 24, 32, 48, 64, 128, 256. `pyproject.toml` package-data: `assets/app-icon/*`.
- `src/gamedock/desktop.py` (an appended block, nothing else touched): `APP_ICON_NAME`, `APP_ICON_SIZES`,
  `app_icon_source(size)` (the SVG for a size: 16 px mark, small mark up to 32, full mark above), `app_icon_png(size)`,
  `app_icon_theme_files()`, `install_app_icon(data_home=None)` (writes only differing files, atomically through
  `mkstemp`, mode 0644, refuses symlinks and non-regular files, bumps the folder, rebuilds an existing cache, never
  creates one; returns `{"theme", "written", "cache": "unchanged"|"absent"|"refreshed"|"outdated"}`).
- `src/gamedock/cli.py` (icon lines): `window_icon()` (a QIcon with every PNG size) replaces the single-SVG window icon;
  `open_gui` also calls `_install_theme_icon()`, best effort, so the theme icon follows each installed version (an
  update that changes the icon refreshes the hicolor copies on the next start).

## Verification

- Scoped: `QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests/test_app_icon.py
  tests/test_desktop.py tests/test_cli.py tests/test_install.py -q -p no:cacheprovider`: 40 passed (11 of them new in
  `tests/test_app_icon.py`; RED first: 11 failed at commit `9cbde29`).
- Full suite through `run-gate.sh icon` on `ec197bc`: 877 passed, 0 failed in 229.9 s (unit `gdgate-icon-213636`,
  log `.tmp/gamedock-redesign/logs/gdgate-icon-213636.log`); base 862 + 4 slot tests + 11 new. Later commits change docs
  only.
- `ruff check src scripts tests docs/design/2026-11-10-icon`: clean.
- No test writes outside tmp dirs; the icon cache tool in tests is a fake on PATH. Nothing ran against his data dir,
  his entries or the installed app; the probes used copies in `.tmp/gamedock-wave2/icon/`.

## Not verified

- The live dock: the Shell's own app-id-to-entry mapping could not be read (`org.gnome.Shell.Introspect` answers
  AccessDenied), and no GameDock window was opened here. The chain above comes from Qt's documented app id behaviour, his
  entry and a GTK3 lookup, not from the running Shell.
- `Icon=gamedock` in his real entry: needs request 2; the Shell's icon texture cache may keep the old picture until the
  entry or the file changes (GNOME watches both) or until the next login.
- The brand mark in the shipped window: drawn by `ui/art.py`, which this child does not own (request 1). The capture shows
  it with the requested change monkeypatched in.

## Requests for the parent

1. `src/gamedock/ui/art.py` `brand_mark(size)` still draws the old controller (the same mark as the old SVG). Draw the
   app icon instead, so the sidebar (28 px) and the empty library (72 px) match the dock. Exactly what
   `capture_window.py` `proposed_brand_mark` does and the capture shows:

   ```python
   def brand_mark(size: int) -> QPixmap:
       """The sidebar mark: the app icon from its SVG (the tuned small mark at 32 px and below), at 2x."""
       from PySide6.QtSvg import QSvgRenderer

       from gamedock import desktop

       scale = 2
       pixmap = QPixmap(size * scale, size * scale)
       pixmap.fill(Qt.GlobalColor.transparent)
       painter = QPainter(pixmap)
       painter.setRenderHint(QPainter.RenderHint.Antialiasing)
       QSvgRenderer(str(desktop.app_icon_source(size))).render(painter, QRectF(0, 0, size * scale, size * scale))
       painter.end()
       pixmap.setDevicePixelRatio(scale)
       return pixmap
   ```

   Keep `_draw_controller`: the cover placeholder (`art.py` line 92) still uses it.
2. `scripts/install_app.py`: call `gamedock.desktop.install_app_icon()` before writing the entries and write
   `Icon=gamedock` (`desktop_content(interpreter, icon)` takes the theme name; `tests/test_install.py` passes a path there
   today and needs the matching edit). Note `write_entry` refuses to replace an existing entry whose text differs
   ("Ya existe otro acceso"), so on his machine the switch also needs the installer to recognise and replace its own
   previous `gamedock.desktop` (for example: `Name=GameDock` and an `Exec` that runs `-m gamedock gui`), or a one-time
   manual edit of the `Icon=` line in both copies.
3. Publish `docs/design/2026-11-10-icon/` (index.html and viewer.html) for the owner to pick; to switch, run `apply.py`
   with his pick (section above).
