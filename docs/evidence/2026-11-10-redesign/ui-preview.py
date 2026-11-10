"""Offscreen captures of the redesigned GameDock, built with the contract fakes.

Never launches games or opens a window on screen: QT_QPA_PLATFORM must be offscreen. It builds
the real MainWindow over tests/fakes_redesign.py (FakeGameService, FakeCatalog, FakeInstalls),
drives each screen and state and saves PNGs at 1100x740, 1440x900 and 1920x1080.

Usage (from the worktree):
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests /home/lino/.venv/bin/python \
      docs/evidence/2026-11-10-redesign/ui-preview.py --milestone m1 [--only library,catalog]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.environ["QT_QPA_PLATFORM"] != "offscreen":
    raise SystemExit("ui-preview.py runs offscreen only")

from fakes_redesign import FakeCatalog, FakeGameService, FakeInstalls  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT = Path("/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui-shots")
SIZES = [(1100, 740), (1440, 900), (1920, 1080)]

parser = argparse.ArgumentParser()
parser.add_argument("--milestone", default="m1")
parser.add_argument("--only", default="")
parser.add_argument("--sizes", default="")
parser.add_argument("--real-art", action="store_true",
                    help="use the Steam art under .tmp/gamedock-redesign/real-art (never committed)")
args = parser.parse_args()
only = {name for name in args.only.split(",") if name}
sizes = [tuple(int(v) for v in s.split("x")) for s in args.sizes.split(",") if s] or SIZES
out = OUT / args.milestone
out.mkdir(parents=True, exist_ok=True)
scratch = Path(os.environ.get("TMPDIR") or "/home/lino/AI/personal/games/.tmp/gamedock-redesign/ui")
scratch.mkdir(parents=True, exist_ok=True)

app = QApplication([])
from gamedock.ui.window import MainWindow  # noqa: E402


def settle(seconds: float = 0.4) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_for(predicate, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


shots: dict[str, str] = {}


def save(window, name: str, size) -> None:
    settle(0.3)
    path = out / f"{name}-{size[0]}x{size[1]}.png"
    window.grab().save(str(path))
    shots[f"{name}-{size[0]}x{size[1]}"] = str(path)


def make(size, games: int = 3, scenario: str = "ok", language: str = "es",
         catalog_delay: float = 0.0):
    root = Path(tempfile.mkdtemp(prefix="ui-preview-", dir=scratch))
    service = FakeGameService(root / "lib", games=games)
    catalog = FakeCatalog(root / "cat", count=35, delay=catalog_delay)
    installs = FakeInstalls(service, catalog, scenario=scenario, step_delay=0.0)
    window = MainWindow(service, language)
    window.catalog_service_factory = lambda: catalog
    window.install_service_factory = lambda: installs
    window.resize(*size)
    window.show()
    settle(0.6)
    return window, service, catalog, installs


def close(window) -> None:
    window.close()
    wait_for(lambda: not window.isVisible(), 5)
    window.deleteLater()
    settle(0.1)


def want(name: str) -> bool:
    return not only or name in only


def shoot_library(size) -> None:
    window, service, *_ = make(size, games=3)
    save(window, "library-3", size)
    window.apply_update_report(service.update_report)
    settle(0.3)
    save(window, "library-3-updates", size)
    window.game_list.setCurrentRow(2)
    save(window, "library-3-failed", size)
    close(window)
    window, *_ = make(size, games=1)
    save(window, "library-1", size)
    close(window)
    window, service, *_ = make(size, games=1)
    game = service.list_games()[0]
    service.update_game(game["id"], {"hero_path": "", "logo_path": ""})
    window.reload()
    settle(0.4)
    save(window, "library-1-nohero", size)
    service.update_game(game["id"], {"cover_path": ""})
    window.reload()
    settle(0.4)
    save(window, "library-1-noart", size)
    close(window)
    window, *_ = make(size, games=0)
    save(window, "library-0", size)
    close(window)



def shoot_catalog(size) -> None:
    window, service, catalog, installs = make(size, games=3)
    window.apply_update_report(service.update_report)
    window.show_catalog()
    panel = window.catalog_panel
    wait_for(lambda: panel.grid.count() > 0, 5)
    settle(1.2)
    save(window, "catalog-grid", size)
    panel.grid.verticalScrollBar().setValue(panel.grid.verticalScrollBar().maximum())
    settle(0.8)
    save(window, "catalog-grid-scrolled", size)
    panel.grid.verticalScrollBar().setValue(0)
    panel.show_game("game0")
    settle(1.2)
    save(window, "catalog-game-installed", size)
    panel.show_game("game5")
    settle(1.2)
    save(window, "catalog-game", size)
    panel.show_game("game3")
    settle(1.2)
    save(window, "catalog-game-noart", size)
    close(window)



def shoot_downloads(size) -> None:
    window, service, catalog, installs = make(size, games=2)
    window.show_catalog()
    panel = window.catalog_panel
    wait_for(lambda: panel.grid.count() > 0, 5)
    # one of each: ready, failed with Reparar, waiting for a choice, steps waiting, running
    installs.scenario = "ok"
    panel.start_install("game1", "e1-0", title="Cinder Valley")
    wait_for(lambda: not panel.downloads.is_busy(), 5)
    installs.scenario = "fail"
    panel.start_install("game2", "e2-0", title="Orbital Freight Co.")
    wait_for(lambda: not panel.downloads.is_busy(), 5)
    installs.scenario = "choice"
    panel.start_install("game4", "e4-0", title="Glass Harbor")
    wait_for(lambda: not panel.downloads.is_busy(), 5)
    installs.scenario = "ok"
    service.update_settings({"auto_install": False})
    panel.start_install("game6", "e6-0", title="Hollow Crown")
    wait_for(lambda: not panel.downloads.is_busy(), 5)
    service.update_settings({"auto_install": True})
    # a running transfer, frozen mid-download for the capture
    gate = __import__("threading").Event()
    original = installs._emit

    def slow_emit(item, report, **changes):
        original(item, report, **changes)
        if changes.get("stage") == "downloading" and changes.get("progress", 0) >= 0.5:
            gate.wait(10)

    installs._emit = slow_emit
    panel.start_install("game7", "e7-0", title="Deep Signal")
    wait_for(lambda: any(r.property("stage") == "downloading" for r in panel.downloads.rows()), 5)
    window.show_downloads()
    settle(1.0)
    save(window, "downloads", size)
    gate.set()
    installs._emit = original
    wait_for(lambda: not panel.downloads.is_busy(), 5)
    close(window)



def save_dialog(dialog, name: str, size) -> None:
    settle(0.4)
    path = out / f"{name}-{size[0]}x{size[1]}.png"
    dialog.grab().save(str(path))
    shots[f"{name}-{size[0]}x{size[1]}"] = str(path)


def shoot_settings(size) -> None:
    from PySide6.QtWidgets import QPushButton, QWidget

    window, service, *_ = make(size, games=3)
    window.check_updates_on_start()
    wait_for(lambda: window.update_pill.isVisible(), 5)
    save(window, "update-pill", size)
    window.open_settings()
    dialog = window.findChild(QWidget, "settingsDialog")
    settle(0.6)
    for tab in ("general", "install", "updates", "system", "about"):
        button = dialog.findChild(QPushButton, f"settingsTab_{tab}")
        button.click()
        if tab == "about":
            dialog.findChild(QPushButton, "checkUpdatesButton").click()
            settle(0.6)
        save_dialog(dialog, f"settings-{tab}", size)
    dialog.reject()
    window.update_pill.click()
    wait_for(lambda: window.update_pill.text().startswith("Reiniciar"), 5)
    save(window, "update-pill-restart", size)
    close(window)


def shoot_dialogs(size) -> None:
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QWidget

    window, service, *_ = make(size, games=3)
    window.open_add()
    dialog = window.findChild(QWidget, "gameDialog")
    save_dialog(dialog, "dialog-add", size)
    dialog.exe_input.setText("/home/lino/Descargas/Moonlit Orchard v1.2.zip")
    save_dialog(dialog, "dialog-add-archive", size)
    dialog.reject()
    settle(0.2)
    window.findChild(QAction, "editAction").trigger()
    dialog = window.findChild(QWidget, "gameDialog")
    save_dialog(dialog, "dialog-edit", size)
    dialog.reject()
    settle(0.2)
    window.findChild(QAction, "diagnosticsAction").trigger()
    wait_for(lambda: window.findChild(QWidget, "diagnosticsDialog") is not None, 5)
    dialog = window.findChild(QWidget, "diagnosticsDialog")
    save_dialog(dialog, "dialog-diagnostics", size)
    dialog.reject()
    settle(0.2)
    original = service.prepare_game
    service.prepare_game = lambda gid: {
        "game_id": gid, "status": "failed", "message": "El sandbox de Flatpak no pudo iniciar",
        "checks": [{"name": "Proton", "passed": True, "detail": "Proton - Experimental"},
                   {"name": "portal", "passed": False, "detail": "ENOTCONN en /run/user/1000/doc",
                    "action": "repair_sandbox"}], "log_path": "/tmp/prepare.log"}
    window.game_list.setCurrentRow(0)
    window.prepare_selected()
    wait_for(lambda: window.findChild(QWidget, "prepareResultDialog") is not None, 5)
    dialog = window.findChild(QWidget, "prepareResultDialog")
    save_dialog(dialog, "dialog-prepare-failed", size)
    dialog.reject()
    service.prepare_game = original
    window.findChild(QAction, "removeAction").trigger()
    settle(0.3)
    save(window, "dialog-remove", size)
    window._remove_box.reject()
    close(window)


REAL_ART = Path("/home/lino/AI/personal/games/.tmp/gamedock-redesign/real-art")
REAL_GAMES = (("526870", "Satisfactory"), ("367520", "Hollow Knight"), ("413150", "Stardew Valley"))


def real_art(appid: str) -> dict:
    folder = REAL_ART / appid
    return {"cover_path": str(folder / "library_600x900.jpg"),
            "hero_path": str(folder / "library_hero.jpg"), "logo_path": str(folder / "logo.png")}


def shoot_real_art(size) -> None:
    """Library and catalog page with real Steam art (Stardew's bright sky tests the scrim)."""
    if not REAL_ART.is_dir():
        print("real-art fixtures missing:", REAL_ART)
        return
    window, service, catalog, _ = make(size, games=3)
    for game, (appid, name) in zip(service.list_games(), REAL_GAMES, strict=True):
        service.update_game(game["id"], {"name": name, **real_art(appid)})
    for index, (appid, name) in enumerate(REAL_GAMES):
        entry = catalog._games[f"game{index}"]
        art = real_art(appid)
        entry.update(title=name, cover_path=art["cover_path"], hero_path=art["hero_path"],
                     logo_path=art["logo_path"], art_state="cached")
    window._art_supported = False
    window.reload()
    settle(0.8)
    for row in range(window.game_list.count()):
        game = window._games.get(window.game_list.item(row).data(Qt.ItemDataRole.UserRole + 25))
        if game is None:
            continue
        window.game_list.setCurrentRow(row)
        settle(0.8)
        save(window, f"real-library-{game['name'].split()[0].lower()}", size)
    window.show_catalog()
    panel = window.catalog_panel
    wait_for(lambda: panel.grid.count() > 0 and panel._loaded > 0, 5)
    settle(0.8)
    save(window, "real-catalog-grid", size)
    panel.show_game("game2")
    settle(1.2)
    save(window, "real-catalog-game-stardew", size)
    close(window)


SCENES = {"library": shoot_library, "catalog": shoot_catalog, "downloads": shoot_downloads,
          "settings": shoot_settings, "dialogs": shoot_dialogs}
if args.real_art:
    SCENES = {"real": shoot_real_art}
for size in sizes:
    for name, scene in SCENES.items():
        if want(name):
            scene(size)

print(json.dumps({"out": str(out), "shots": shots}, indent=1))
