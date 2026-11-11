"""Offscreen captures of the default runner (#13) over copies of the owner's real data.

A copy of realpreview.py (via the #13 software_preview.py) extended for «Proton por defecto»: copies
gamedock.db and catalog.sqlite3 with the sqlite backup API (read-only source) into a fresh state folder
with catalog refresh and update checks off, builds the real MainWindow and GameService, and saves
captures. Never prepares, launches or installs anything; Instalar is never clicked.

Modes:
  --mode real     his HOME (Steam folders read-only): Settings with the choice, Satisfactory's page,
                  the Software page.
  --mode fixture  a fixture HOME (made under --out) with Proton - Experimental and GE-Proton10-25 in the
                  Steam Flatpak and Proton 9.0 (Beta) in a native library: the switching flow
                  (Settings default, the page following it, a game made individual, back to Por defecto)
                  and a saved default that is gone.
Usage: QT_QPA_PLATFORM=offscreen PYTHONPATH=<tree>/src python default_preview.py --out DIR --mode real|fixture
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock")
parser.add_argument("--size", default="1440x900")
parser.add_argument("--language", default="es")
parser.add_argument("--mode", choices=("real", "fixture"), default="real")
parser.add_argument("--tests", type=Path, required=True, help="the worktree's tests folder (fixture builders)")
parser.add_argument("--wait", type=float, default=15.0)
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
base_settings = {"language": args.language, "auto_refresh_catalog": False, "check_app_updates": False,
                 "check_game_updates": False, "auto_apply_app_updates": False}
(state / "settings.json").write_text(json.dumps(base_settings))

if args.mode == "fixture":
    sys.path.insert(0, str(args.tests))
    from test_components import FLATPAK, VDF_LIB, VDF_LIBS, _proton, _runtime, _write  # noqa: E402

    home = args.out / "home"
    flat = home / FLATPAK
    apps = flat / "steamapps"
    if not home.exists():
        _write(apps / "libraryfolders.vdf", VDF_LIBS % (VDF_LIB % (0, flat)))
        _runtime(apps, "4183110", "SteamLinuxRuntime_4")
        _runtime(apps, "1628350", "SteamLinuxRuntime_sniper")
        _proton(apps / "common" / "Proton - Experimental", version="experimental-11.0-20261014-x86_64",
                wine="wine-11.0", dxvk="v3.1.1-97-ga78a467ca", vkd3d="vkd3d-1.1-5656-g0bb64c56c")
        _proton(flat / "compatibilitytools.d" / "GE-Proton10-25", version="GE-Proton10-25",
                wine="wine-10.0-GE", dxvk="v2.7-12-gabc", vkd3d="v2.14.1", require="1628350")
        native = home / ".local/share/Steam"
        second = home / "Games" / "SteamLibrary"
        _write(native / "steamapps" / "libraryfolders.vdf", VDF_LIBS % (VDF_LIB % (0, native) + VDF_LIB % (1, second)))
        _runtime(native / "steamapps", "1628350", "SteamLinuxRuntime_sniper")
        _proton(second / "steamapps" / "common" / "Proton 9.0 (Beta)", version="proton-9.0-4",
                wine="wine-9.0", dxvk="v2.4-1-gaaa1234", vkd3d="v2.13", require="1628350", lib="lib64")
        _write(second / "steamapps" / "libraryfolders.vdf", VDF_LIBS % "")
    os.environ["HOME"] = str(home)  # runner discovery reads only this tree

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QListWidget, QPushButton, QWidget  # noqa: E402

import gamedock  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import covers  # noqa: E402
from gamedock.ui.settings_dialog import SettingsDialog  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402

app = QApplication([])
w, h = (int(v) for v in args.size.split("x"))
service = GameService(state)
window = MainWindow(service, args.language)
window.resize(w, h)
window.show()
shots: dict[str, str] = {}
seen: dict[str, dict] = {}


def settle(seconds: float, until=None) -> float:
    start = time.monotonic()
    end = start + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            break
        time.sleep(0.02)
    for _ in range(20):
        app.processEvents()
    return round(time.monotonic() - start, 2)


def grab(name: str, widget=None) -> None:
    path = args.out / f"{name}-{args.size}.png"
    (widget or window).grab().save(str(path))
    shots[name] = str(path)


def page_state(name: str) -> None:
    section = window.game_page.software
    combo = section.runner_combo
    seen[name] = {"runtime_row": window.game_page.runtime_text(), "runner_choice": combo.currentText(),
                  "runner_choices": [combo.itemText(i) for i in range(combo.count())],
                  "line_below": section.layers_label.text(), "status": section.status.text(),
                  "facts": window.facts.text(),
                  "record_runtime_id": service.get_game(window.game_page.game_id())["runtime_id"]}


def open_satisfactory() -> dict:
    settle(args.wait, lambda: bool(window._games) and window._runtimes_loaded)
    grid = window.findChild(QListWidget, "gameList")
    rows = [r for r in range(grid.count()) if grid.item(r).data(covers.KEY_ROLE) in window._games]
    row = next((r for r in rows if "satisfactory" in window._games[grid.item(r).data(covers.KEY_ROLE)]["name"].lower()),
               rows[0])
    grid.setCurrentRow(row)
    settle(0.5)
    window.findChild(QPushButton, "detailsToggle").click()
    section = window.game_page.software
    settle(args.wait, lambda: section.info is not None and not section.tasks.is_busy("read"))
    settle(1.5)  # artwork
    return window._games[grid.item(row).data(covers.KEY_ROLE)]


def open_settings() -> SettingsDialog:
    window.open_settings()
    dialog = next(d for d in window.findChildren(SettingsDialog) if d.objectName() == "settingsDialog")
    dialog.tabs["system"].click()
    settle(args.wait, dialog._default_ready)
    settle(0.5)
    return dialog


def settings_state(name: str, dialog: SettingsDialog) -> None:
    combo = dialog.findChild(QComboBox, "setting_default_runtime_id")
    seen[name] = {"choice": combo.currentText(), "choices": [combo.itemText(i) for i in range(combo.count())],
                  "note": dialog.default_note.text() if not dialog.default_note.isHidden() else "",
                  "saved": service.settings()["default_runtime_id"]}


def choose(combo: QComboBox, value: str, until) -> float:
    index = combo.findData(value)
    combo.setCurrentIndex(index)
    combo.activated.emit(index)
    return settle(args.wait, until)


def software_state(name: str) -> None:
    window.show_software()
    page = window.software_page
    settle(args.wait, lambda: page.inventory is not None and not page.tasks.is_busy("inventory"))
    settle(0.5)
    rows = {}
    for runner in (page.inventory or {}).get("runners", []):
        box = page.findChild(QWidget, f"runnerRow:{runner['id']}")
        rows[runner["id"]] = {"default": runner.get("default"), "games": [g["name"] for g in runner.get("games", [])],
                              "labels": [lab.text() for lab in box.findChildren(QLabel)] if box else []}
    seen[name] = rows
    grab(name)


t0 = time.monotonic()
game = open_satisfactory()
page_state("page")
grab("page")
dialog = open_settings()
settings_state("settings", dialog)
grab("settings", dialog)

if args.mode == "fixture":
    combo = dialog.findChild(QComboBox, "setting_default_runtime_id")
    section = window.game_page.software
    choose(combo, "flatpak:GE-Proton10-25",
           lambda: window.game_page.runtime_text() == "GE-Proton10-25" and section.layers_label.text().startswith("GE"))
    settle(1.0, lambda: not section.tasks.is_busy("read"))
    settings_state("settings-ge", dialog)
    grab("settings-ge", dialog)
    dialog.accept()
    settle(0.5)
    page_state("page-default-ge")
    grab("page-default-ge")
    choose(section.runner_combo, "native:Proton 9.0 (Beta)",
           lambda: not section.tasks.is_busy("save") and not section.tasks.is_busy("read")
           and section.runner_combo.currentData() == "native:Proton 9.0 (Beta)")
    settle(1.0)
    page_state("page-own-beta")
    grab("page-own-beta")
    choose(section.runner_combo, "auto",
           lambda: not section.tasks.is_busy("save") and not section.tasks.is_busy("read")
           and section.runner_combo.currentData() == "auto" and section.layers_label.text().startswith("GE"))
    settle(1.0)
    page_state("page-back-default")
    grab("page-back-default")
    software_state("software-ge")
    # a saved default that Steam removed since: Settings says so in one line
    service.update_settings({"default_runtime_id": ""})
    (state / "settings.json").write_text(json.dumps({**service.settings(), "default_runtime_id": "flatpak:GE-Proton9-1"}))
    gone = open_settings()
    settings_state("settings-gone", gone)
    grab("settings-gone", gone)
    gone.accept()
else:
    dialog.accept()
    settle(0.5)
    software_state("software")

print(json.dumps({"module": gamedock.__file__, "home": str(Path.home()), "seconds": round(time.monotonic() - t0, 1),
                  "game": {k: game.get(k) for k in ("name", "runtime_id", "renderer", "engine")},
                  "seen": seen, "shots": shots}, ensure_ascii=False, indent=1))
window.close()
settle(1.0)
_ = Qt
