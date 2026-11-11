#!/usr/bin/python3
"""Probe: which file does a GTK3 icon theme lookup (GNOME Shell's St uses a copy of it) pick for
Icon=gamedock, per size and scale, from a scratch data dir? Read-only for the real system.

Usage: probe_theme_lookup.py <scratch data dir>
"""
import json
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402


def main(data: str) -> int:
    theme = Gtk.IconTheme.new()
    # Only the scratch dir plus the system hicolor (its index.theme), never the user's own data dir.
    theme.set_search_path([f"{data}/icons", "/usr/share/icons"])
    theme.set_custom_theme("hicolor")
    rows = []
    for size, scale in ((16, 1), (16, 2), (24, 1), (32, 1), (48, 1), (48, 2), (64, 2), (96, 1), (96, 2), (128, 1)):
        info = theme.lookup_icon_for_scale("gamedock", size, scale, 0)
        rows.append({"size": size, "scale": scale,
                     "file": info.get_filename().replace(data, "<scratch>") if info else None})
    print(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
