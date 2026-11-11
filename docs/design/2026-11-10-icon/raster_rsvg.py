#!/usr/bin/python3
"""Rasterize SVGs with librsvg through GdkPixbuf, the same loader GNOME Shell uses for file icons.

Usage: raster_rsvg.py <svg> <size> <out.png> [<svg> <size> <out.png> ...]
Run with the system python3 (it has gi, Rsvg and GdkPixbuf); the venv has no gi.
"""
import sys

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) % 3:
        raise SystemExit("arguments come in triples: svg size out")
    for i in range(0, len(argv), 3):
        svg, size, out = argv[i], int(argv[i + 1]), argv[i + 2]
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(svg, size, size)
        pixbuf.savev(out, "png", [], [])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
