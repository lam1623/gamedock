"""Offscreen preview of the integrated GameDock over copies of the owner's real data.

Copies gamedock.db and catalog.sqlite3 (sqlite backup API, read-only source) into a fresh state
directory, builds the real MainWindow with the real services, lets it fetch artwork the way the app
does (bounded, rate-limited), and saves captures. Never clicks Instalar, never launches anything.
Usage: QT_QPA_PLATFORM=offscreen PYTHONPATH=<tree>/src python realpreview.py --out DIR [--size WxH]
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
parser.add_argument("--size", default="1440x900")
parser.add_argument("--library-wait", type=float, default=25.0)
parser.add_argument("--catalog-wait", type=float, default=45.0)
parser.add_argument("--game", default="satisfactory")
parser.add_argument("--game-wait", type=float, default=25.0)
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
state = args.out / "state"
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    src_path, dst_path = args.source / rel, state / rel
    if dst_path.exists():
        continue
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(dst_path) as dst:
        src.backup(dst)

from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget  # noqa: E402

import gamedock  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402

app = QApplication([])
w, h = (int(v) for v in args.size.split("x"))
window = MainWindow(GameService(state))
window.resize(w, h)
window.show()
shots: dict[str, str] = {}


def settle(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def grab(name: str) -> None:
    path = args.out / f"{name}-{args.size}.png"
    window.grab().save(str(path))
    shots[name] = str(path)


def click_text(*labels: str) -> str | None:
    for button in window.findChildren(QAbstractButton):
        if button.isVisible() and button.text().replace("&", "").strip() in labels:
            button.click()
            return button.text()
    return None


t0 = time.monotonic()
settle(args.library_wait)
grab("library")
click_text("Catálogo", "Catalog")
settle(args.catalog_wait)
grab("catalog")
workspace = window.findChild(QWidget, "catalogWorkspace")
opened = False
if workspace is not None and hasattr(workspace, "show_game"):
    workspace.show_game(args.game)
    opened = True
    settle(args.game_wait)
    grab("catalog-game")
click_text("Descargas", "Downloads")
settle(1.5)
grab("downloads")
games = GameService(state).list_games()
print(json.dumps({
    "module": gamedock.__file__, "seconds": round(time.monotonic() - t0, 1), "game_page": opened,
    "shots": shots,
    "library": [{k: g.get(k) for k in ("name", "cover_path", "hero_path", "logo_path", "art_appid")} for g in games],
}, ensure_ascii=False, indent=1))
window.close()
settle(2.0)
