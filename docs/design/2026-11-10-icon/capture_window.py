"""Real-data capture: the GameDock window over a copy of the owner's library, with the current sidebar
mark and with the proposed one (the app icon drawn from its SVG, the change requested for ui/art.py).

  QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python \
      docs/design/2026-11-10-icon/capture_window.py --out <scratch dir>

Copies gamedock.db and the catalog with the sqlite backup API from a read-only source into <out>/state,
builds the real MainWindow offscreen, never clicks anything and never launches a game.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock")
parser.add_argument("--wait", type=float, default=6.0)
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
state = args.out / "state"
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    src_path, dst_path = args.source / rel, state / rel
    if dst_path.exists() or not src_path.exists():
        continue
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(dst_path) as dst:
        src.backup(dst)

from PySide6.QtCore import QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QPainter, QPixmap  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from gamedock import cli, desktop  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import art  # noqa: E402
from gamedock.ui import window as window_mod  # noqa: E402


def proposed_brand_mark(size: int) -> QPixmap:
    """The change requested for ui/art.py brand_mark: the app icon from its SVG, at 2x."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(desktop.app_icon_source(size))).render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


app = QApplication(["gamedock"])
app.setDesktopFileName("gamedock")
app.setWindowIcon(cli.window_icon())
shots = {}


def settle(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


for name in ("current", "proposed"):
    if name == "proposed":
        art.brand_mark = proposed_brand_mark
    window = window_mod.MainWindow(GameService(state))
    window.resize(1440, 900)
    window.show()
    settle(args.wait)
    full = window.grab()
    full.save(str(args.out / f"window-{name}.png"))
    full.copy(QRect(0, 0, 300, 140)).save(str(args.out / f"sidebar-{name}.png"))
    mark = window.findChild(QLabel, "brandMark")
    shots[name] = {
        "window": str(args.out / f"window-{name}.png"),
        "mark_px": [mark.pixmap().width(), mark.pixmap().height()] if mark else None,
        "mark_dpr": mark.pixmap().devicePixelRatio() if mark else None,
    }
    window.close()
    window.deleteLater()
    settle(0.5)
print(json.dumps(shots, indent=1))
