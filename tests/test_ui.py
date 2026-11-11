"""Offscreen Qt tests for the GameDock window, driven by an in-memory fake service.

The fake follows docs/contract.md shapes. Nothing here touches real games, the user's
library or any data directory outside pytest's tmp_path.
"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path

import pytest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from gamedock.ui import create_window
from gamedock.ui import strings as ui_strings


class FakeError(Exception):
    """Stands in for GameDockError: a human-readable message."""


def make_game(name: str, exe: str, **extra) -> dict:
    exe_path = Path(exe)
    game = {
        "id": str(uuid.uuid4()),
        "name": name,
        "exe": exe,
        "platform": "windows" if exe_path.suffix.lower() == ".exe" else "linux",
        "working_dir": str(exe_path.parent),
        "args": [],
        "engine": "generic",
        "fullscreen": False,
        "renderer": "auto",
        "runtime_id": "auto",
        "app_id": "",
        "prefix_path": "/data/prefixes/x",
        "userdata_path": "/data/userdata/x",
        "writable_game_dir": False,
        "cover_path": "",
        "status": "new",
        "last_error": "",
    }
    game.update(extra)
    return game


class FakeService:
    def __init__(self, data_dir: Path, games: list[dict] | None = None) -> None:
        self.data_dir = data_dir
        self.games: dict[str, dict] = {g["id"]: g for g in games or []}
        self.calls: list[tuple] = []
        self.prepare_gate: threading.Event | None = None
        self.prepare_error: str | None = None
        self.launch_error: str | None = None
        self.status_value: dict | None = None
        self.runtimes = [
            {
                "id": "proton-11",
                "name": "Proton 11.0",
                "backend": "flatpak",
                "proton_path": "/steam/Proton 11.0",
                "runtime_path": "/steam/SteamLinuxRuntime_4",
                "steam_root": "/steam",
                "available": True,
            },
            {
                "id": "proton-9",
                "name": "Proton 9.0",
                "backend": "native",
                "proton_path": "/steam/Proton 9.0",
                "runtime_path": "",
                "steam_root": "/steam",
                "available": False,
            },
        ]

    def list_games(self) -> list[dict]:
        self.calls.append(("list_games",))
        return [dict(g) for g in self.games.values()]

    def get_game(self, game_id: str) -> dict:
        self.calls.append(("get_game", game_id))
        return dict(self.games[game_id])

    def add_game(self, values: dict) -> dict:
        self.calls.append(("add_game", dict(values)))
        if not values.get("name"):
            raise FakeError("El nombre es obligatorio")
        game = make_game(values["name"], values["exe"])
        game.update({k: v for k, v in values.items() if k not in ("id", "status")})
        self.games[game["id"]] = game
        return dict(game)

    def update_game(self, game_id: str, values: dict) -> dict:
        self.calls.append(("update_game", game_id, dict(values)))
        self.games[game_id].update(values)
        return dict(self.games[game_id])

    def remove_game(self, game_id: str) -> None:
        self.calls.append(("remove_game", game_id))
        del self.games[game_id]

    def list_runtimes(self) -> list[dict]:
        self.calls.append(("list_runtimes",))
        return [dict(r) for r in self.runtimes]

    def prepare_game(self, game_id: str) -> dict:
        self.calls.append(("prepare_game", game_id, threading.current_thread().name))
        if self.prepare_gate is not None:
            self.prepare_gate.wait(5)
        if self.prepare_error:
            raise FakeError(self.prepare_error)
        self.games[game_id]["status"] = "prepared"
        return {
            "game_id": game_id,
            "status": "prepared",
            "message": "Prefijo listo",
            "checks": [{"name": "VC++ x64", "passed": True, "detail": "14.40"}],
            "log_path": "/data/logs/prepare.log",
        }

    def launch_game(self, game_id: str) -> dict:
        self.calls.append(("launch_game", game_id))
        if self.launch_error:
            raise FakeError(self.launch_error)
        self.games[game_id]["status"] = "running"
        return {
            "game_id": game_id,
            "status": "running",
            "pid": 4242,
            "log_path": "/data/logs/run.log",
            "message": "Proceso iniciado",
        }

    def game_status(self, game_id: str) -> dict:
        self.calls.append(("game_status", game_id))
        if self.status_value is not None:
            self.games[game_id]["status"] = self.status_value["status"]
            return dict(self.status_value)
        return {
            "game_id": game_id,
            "status": self.games[game_id]["status"],
            "pid": None,
            "exit_code": None,
            "log_path": "",
            "message": "",
        }

    def diagnose_game(self, game_id: str) -> dict:
        self.calls.append(("diagnose_game", game_id))
        return {
            "game_id": game_id,
            "checks": [
                {"name": "Ejecutable", "passed": True, "detail": "existe"},
                {"name": "Runtime", "passed": False, "detail": "falta 4183110"},
            ],
            "log_tail": "line one\nline two token=[REDACTED]",
            "log_path": "/data/logs/run.log",
        }

    def create_desktop(self, game_id: str, desktop: bool = True) -> dict:
        self.calls.append(("create_desktop", game_id, desktop))
        return {
            "paths": [
                "/home/u/.local/share/applications/gamedock-x.desktop",
                "/home/u/Escritorio/gamedock-x.desktop",
            ],
            "trusted": False,
            "warnings": ["gio no disponible: marca el acceso como confiable a mano"],
        }


@pytest.fixture
def service(tmp_path: Path) -> FakeService:
    return FakeService(
        tmp_path,
        [
            make_game("Satisfactory", "/games/Satisfactory/FactoryGameSteam.exe",
                      engine="unreal", fullscreen=True, renderer="dx12"),
            make_game("Hollow Tree", "/games/hollow/run.sh"),
        ],
    )


@pytest.fixture
def window(qtbot, service):
    win = create_window(service)
    qtbot.addWidget(win)
    win.show()
    qtbot.waitExposed(win)
    yield win
    service.prepare_gate = None
    win.close()


def child(win, cls, name):
    widget = win.findChild(cls, name)
    assert widget is not None, f"missing {cls.__name__} {name}"
    return widget


def open_game_dialog(qtbot, win) -> QDialog:
    qtbot.waitUntil(lambda: win.findChild(QDialog, "gameDialog") is not None
                    and win.findChild(QDialog, "gameDialog").isVisible())
    return win.findChild(QDialog, "gameDialog")


def select_game(win, name: str) -> None:
    game_list = child(win, QListWidget, "gameList")
    for row in range(game_list.count()):
        if game_list.item(row).text().startswith(name):
            game_list.setCurrentRow(row)
            return
    raise AssertionError(f"{name} not listed")


def game_items(game_list: QListWidget) -> list:
    """The cards that are games (the grid may add Añadir juego / Explorar catálogo cards)."""
    from gamedock.ui.covers import KIND_ROLE

    return [game_list.item(i) for i in range(game_list.count())
            if game_list.item(i).data(KIND_ROLE) == "game"]


def trigger(win, name: str) -> None:
    """Run one entry of the game's overflow menu (Acceso directo, Diagnóstico, Editar, Quitar)."""
    from PySide6.QtGui import QAction

    action = win.findChild(QAction, name)
    assert action is not None, f"missing action {name}"
    assert action.isEnabled() and action.text()
    action.trigger()


# --- strings ---------------------------------------------------------------------------


def test_string_tables_are_complete_and_free_of_em_dashes():
    es, en = ui_strings.STRINGS["es"], ui_strings.STRINGS["en"]
    assert set(es) == set(en)
    for table in (es, en):
        for value in table.values():
            assert "—" not in value and "–" not in value


# --- library ---------------------------------------------------------------------------


def test_create_window_returns_main_window_with_library(window, service):
    assert isinstance(window, QMainWindow)
    assert window.objectName() == "mainWindow"
    assert window.width() >= 1100 and window.height() >= 700
    assert len(game_items(child(window, QListWidget, "gameList"))) == 2
    assert "2" in child(window, QLabel, "libraryCount").text()
    for name in ("addGameButton", "playButton", "prepareButton", "moreButton",
                 "settingsButton"):
        button = child(window, QPushButton, name)
        assert button.accessibleName()
        assert button.minimumHeight() >= 36
    from PySide6.QtGui import QAction

    for name in ("desktopAction", "diagnosticsAction", "editAction", "removeAction"):
        assert window.findChild(QAction, name).text()
    assert child(window, QPushButton, "playButton").minimumHeight() >= 40
    assert child(window, QPushButton, "playButton").text() == "Jugar"


def test_selection_shows_details(window):
    select_game(window, "Satisfactory")
    facts = child(window, QLabel, "detailFacts").text()
    assert "Pantalla completa" in facts and "DirectX 12" in facts and "Windows" in facts
    # paths and the profile live on the game's own page (#12): Detalles opens it
    child(window, QPushButton, "detailsToggle").click()
    assert window.game_page_shown()
    assert child(window, QLabel, "detail_exe").isVisible()
    assert "FactoryGameSteam.exe" in child(window, QLabel, "detail_exe").text()
    assert "Unreal" in child(window, QLabel, "detail_profile").text()
    window.show_library()
    assert child(window, QLabel, "detailName").text() == "Satisfactory"
    assert child(window, QLabel, "detailStatus").text() == "Necesita preparación"


def test_search_filters_rows_and_shows_no_match(window, qtbot):
    search = child(window, QLineEdit, "searchInput")
    game_list = child(window, QListWidget, "gameList")
    qtbot.keyClicks(search, "hollow")
    visible = [i for i in game_items(game_list) if not i.isHidden()]
    assert [i.text().split("\n")[0] for i in visible] == ["Hollow Tree"]
    search.clear()
    qtbot.keyClicks(search, "zzz")
    assert all(game_list.item(i).isHidden() for i in range(game_list.count()))
    assert child(window, QLabel, "noMatchLabel").isVisible()


def test_filter_chips(window, service):
    game_list = child(window, QListWidget, "gameList")
    hollow = next(g for g in service.games.values() if g["name"] == "Hollow Tree")
    hollow["status"] = "prepared"
    window.reload()
    child(window, QPushButton, "filterChip_installed").click()
    visible = [i.text().split("\n")[0] for i in game_items(game_list) if not i.isHidden()]
    assert visible == ["Hollow Tree"]
    child(window, QPushButton, "filterChip_updates").click()
    assert all(i.isHidden() for i in game_items(game_list))
    child(window, QPushButton, "filterChip_all").click()
    assert len([i for i in game_items(game_list) if not i.isHidden()]) == 2


def test_empty_state_explains_first_step(qtbot, tmp_path):
    win = create_window(FakeService(tmp_path, []))
    qtbot.addWidget(win)
    win.show()
    empty = child(win, QLabel, "emptyStateLabel")
    assert empty.isVisible()
    assert "Añadir juego" in empty.text()
    assert "0" in child(win, QLabel, "libraryCount").text()


def test_english_language(qtbot, service):
    win = create_window(service, language="en")
    qtbot.addWidget(win)
    assert child(win, QPushButton, "playButton").text() == "Play"
    assert child(win, QPushButton, "addGameButton").text() == "Add game"


# --- add / edit ------------------------------------------------------------------------


def test_add_game_with_file_picker_and_inference(window, qtbot, service, monkeypatch, tmp_path):
    exe = tmp_path / "My Game" / "Binaries" / "Win64" / "MyGame-Win64-Shipping.exe"
    monkeypatch.setattr(
        "PySide6.QtWidgets.QFileDialog.getOpenFileName",
        lambda *a, **k: (str(exe), ""),
    )
    qtbot.mouseClick(child(window, QPushButton, "addGameButton"), _left())
    dialog = open_game_dialog(qtbot, window)
    qtbot.mouseClick(child(dialog, QPushButton, "exePickButton"), _left())
    assert child(dialog, QLineEdit, "exeInput").text() == str(exe)
    assert child(dialog, QLineEdit, "nameInput").text() == "MyGame"
    assert child(dialog, QComboBox, "platformInput").currentData() == "windows"
    assert child(dialog, QComboBox, "engineInput").currentData() == "unreal"
    assert child(dialog, QCheckBox, "fullscreenInput").isEnabled()
    runtime = child(dialog, QComboBox, "runtimeInput")
    qtbot.waitUntil(lambda: runtime.findData("proton-11") >= 0, timeout=3000)
    unavailable = runtime.model().item(runtime.findData("proton-9"))
    assert not unavailable.isEnabled()
    child(dialog, QLineEdit, "nameInput").setText("Mi juego")
    child(dialog, QLineEdit, "argsInput").setText('-log "-dx 12"')
    qtbot.mouseClick(child(dialog, QPushButton, "saveGameButton"), _left())
    qtbot.waitUntil(lambda: not dialog.isVisible())
    added = [c for c in service.calls if c[0] == "add_game"][-1][1]
    assert added["name"] == "Mi juego"
    assert added["exe"] == str(exe)
    assert added["args"] == ["-log", "-dx 12"]
    assert added["engine"] == "unreal"
    assert "id" not in added and "status" not in added
    assert len(game_items(child(window, QListWidget, "gameList"))) == 3
    assert child(window, QLabel, "detailName").text() == "Mi juego"


def test_generic_profile_disables_unreal_options(window, qtbot):
    qtbot.mouseClick(child(window, QPushButton, "addGameButton"), _left())
    dialog = open_game_dialog(qtbot, window)
    engine = child(dialog, QComboBox, "engineInput")
    engine.setCurrentIndex(engine.findData("generic"))
    assert not child(dialog, QCheckBox, "fullscreenInput").isEnabled()
    assert not child(dialog, QComboBox, "rendererInput").isEnabled()
    dialog.reject()


def test_invalid_arguments_block_save(window, qtbot, service):
    qtbot.mouseClick(child(window, QPushButton, "addGameButton"), _left())
    dialog = open_game_dialog(qtbot, window)
    child(dialog, QLineEdit, "nameInput").setText("X")
    child(dialog, QLineEdit, "exeInput").setText("/games/x/x.exe")
    child(dialog, QLineEdit, "argsInput").setText('-a "unterminated')
    error = child(dialog, QLabel, "argsError")
    assert error.isVisible() and error.text()
    qtbot.mouseClick(child(dialog, QPushButton, "saveGameButton"), _left())
    assert dialog.isVisible()
    assert not [c for c in service.calls if c[0] == "add_game"]
    dialog.reject()


def test_service_error_on_save_is_visible(window, qtbot, service):
    qtbot.mouseClick(child(window, QPushButton, "addGameButton"), _left())
    dialog = open_game_dialog(qtbot, window)
    child(dialog, QLineEdit, "exeInput").setText("/games/x/x.exe")
    child(dialog, QLineEdit, "nameInput").setText("")
    qtbot.mouseClick(child(dialog, QPushButton, "saveGameButton"), _left())
    # Empty name is caught before calling the service.
    assert child(dialog, QLabel, "formError").text()
    assert dialog.isVisible()
    dialog.reject()


def test_edit_game_sends_only_configuration(window, qtbot, service):
    select_game(window, "Satisfactory")
    trigger(window, "editAction")
    dialog = open_game_dialog(qtbot, window)
    assert child(dialog, QLineEdit, "nameInput").text() == "Satisfactory"
    assert child(dialog, QComboBox, "engineInput").currentData() == "unreal"
    child(dialog, QLineEdit, "nameInput").setText("Satisfactory 1.1")
    renderer = child(dialog, QComboBox, "rendererInput")
    renderer.setCurrentIndex(renderer.findData("vulkan"))
    qtbot.mouseClick(child(dialog, QPushButton, "saveGameButton"), _left())
    qtbot.waitUntil(lambda: not dialog.isVisible())
    call = [c for c in service.calls if c[0] == "update_game"][-1]
    values = call[2]
    assert values["name"] == "Satisfactory 1.1"
    assert values["renderer"] == "vulkan"
    assert not {"id", "status", "pid"} & set(values)
    assert child(window, QLabel, "detailName").text() == "Satisfactory 1.1"


# --- async operations ------------------------------------------------------------------


def test_prepare_runs_off_gui_thread_and_blocks_duplicates(window, qtbot, service):
    service.prepare_gate = threading.Event()
    select_game(window, "Satisfactory")
    prepare = child(window, QPushButton, "prepareButton")
    play = child(window, QPushButton, "playButton")
    qtbot.mouseClick(prepare, _left())
    assert not prepare.isEnabled() and not play.isEnabled()
    qtbot.mouseClick(prepare, _left())
    service.prepare_gate.set()
    qtbot.waitUntil(lambda: prepare.isEnabled(), timeout=3000)
    prepare_calls = [c for c in service.calls if c[0] == "prepare_game"]
    assert len(prepare_calls) == 1
    assert prepare_calls[0][2] != threading.main_thread().name
    assert child(window, QLabel, "detailStatus").text() == "Listo para jugar"
    assert play.isEnabled()
    assert not prepare.isVisible()  # Preparar shows only while a game needs it


def test_prepare_error_recovers_controls(window, qtbot, service):
    service.prepare_error = "Falta Proton 11"
    select_game(window, "Satisfactory")
    prepare = child(window, QPushButton, "prepareButton")
    qtbot.mouseClick(prepare, _left())
    qtbot.waitUntil(lambda: prepare.isEnabled(), timeout=3000)
    message = child(window, QLabel, "operationMessage")
    assert "Falta Proton 11" in message.text()
    assert message.isVisible()


def test_play_reports_started_process_not_verified_and_polls(window, qtbot, service):
    select_game(window, "Hollow Tree")
    qtbot.mouseClick(child(window, QPushButton, "playButton"), _left())
    qtbot.waitUntil(lambda: child(window, QLabel, "detailStatus").text() == "Jugando",
                    timeout=3000)
    text = child(window, QLabel, "operationMessage").text().lower()
    assert "4242" in text
    assert "verific" not in text and "compatible" not in text
    service.status_value = {"game_id": "", "status": "exited", "pid": None,
                            "exit_code": 0, "log_path": "", "message": ""}
    window.poll_status_now()
    qtbot.waitUntil(lambda: child(window, QLabel, "detailStatus").text() == "Listo para jugar",
                    timeout=3000)
    assert "código 0" in child(window, QLabel, "operationMessage").text()
    assert any(c[0] == "game_status" for c in service.calls)


def test_play_error_is_visible(window, qtbot, service):
    service.launch_error = "No se pudo iniciar"
    select_game(window, "Hollow Tree")
    play = child(window, QPushButton, "playButton")
    qtbot.mouseClick(play, _left())
    qtbot.waitUntil(lambda: "No se pudo iniciar" in
                    child(window, QLabel, "operationMessage").text(), timeout=3000)
    assert play.isEnabled()


def test_close_waits_for_running_work_and_never_stops_games(qtbot, service):
    win = create_window(service)
    qtbot.addWidget(win)
    win.show()
    service.prepare_gate = threading.Event()
    select_game(win, "Satisfactory")
    qtbot.mouseClick(child(win, QPushButton, "prepareButton"), _left())
    win.close()
    assert win.isVisible()  # deferred until the worker returns
    service.prepare_gate.set()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=3000)
    assert not [c for c in service.calls if c[0] not in (
        "list_games", "list_runtimes", "prepare_game", "get_game", "game_status")]


# --- result dialogs --------------------------------------------------------------------


def test_desktop_result_lists_paths_and_warnings(window, qtbot, service):
    select_game(window, "Satisfactory")
    trigger(window, "desktopAction")
    qtbot.waitUntil(lambda: window.findChild(QDialog, "desktopResultDialog") is not None,
                    timeout=3000)
    dialog = window.findChild(QDialog, "desktopResultDialog")
    text = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "/home/u/.local/share/applications/gamedock-x.desktop" in text
    assert "/home/u/Escritorio/gamedock-x.desktop" in text
    assert "gio no disponible" in text
    assert "No confiable" in text or "sin confirmar" in text.lower()
    assert [c for c in service.calls if c[0] == "create_desktop"][0][2] is True
    dialog.reject()


def test_diagnostics_dialog_shows_checks_and_log_with_copy(window, qtbot, service):
    select_game(window, "Satisfactory")
    trigger(window, "diagnosticsAction")
    qtbot.waitUntil(lambda: window.findChild(QDialog, "diagnosticsDialog") is not None,
                    timeout=3000)
    dialog = window.findChild(QDialog, "diagnosticsDialog")
    text = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "Ejecutable" in text and "Runtime" in text and "falta 4183110" in text
    log = child(dialog, QPlainTextEdit, "logView")
    assert "line two" in log.toPlainText()
    assert log.lineWrapMode() != QPlainTextEdit.LineWrapMode.NoWrap
    qtbot.mouseClick(child(dialog, QPushButton, "copyLogButton"), _left())
    assert "line one" in QApplication.clipboard().text()
    qtbot.mouseClick(child(dialog, QPushButton, "wrapLogButton"), _left())
    assert log.lineWrapMode() == QPlainTextEdit.LineWrapMode.NoWrap
    dialog.reject()


def test_remove_requires_confirmation_and_preserves_data(window, qtbot, service):
    select_game(window, "Hollow Tree")
    trigger(window, "removeAction")
    box = window.findChild(QMessageBox, "removeConfirm")
    assert box is not None and box.isVisible()
    assert "no se borra" in (box.text() + box.informativeText()).lower()
    box.button(QMessageBox.StandardButton.Cancel).click()
    assert not [c for c in service.calls if c[0] == "remove_game"]
    trigger(window, "removeAction")
    box = window.findChild(QMessageBox, "removeConfirm")
    box.button(QMessageBox.StandardButton.Yes).click()
    assert [c for c in service.calls if c[0] == "remove_game"]
    assert len(game_items(child(window, QListWidget, "gameList"))) == 1


def test_settings_lists_detected_runtimes(window, qtbot, service):
    qtbot.mouseClick(child(window, QPushButton, "settingsButton"), _left())
    qtbot.waitUntil(lambda: window.findChild(QDialog, "settingsDialog") is not None)
    dialog = window.findChild(QDialog, "settingsDialog")
    qtbot.waitUntil(lambda: "Proton 11.0" in " ".join(
        lbl.text() for lbl in dialog.findChildren(QLabel)), timeout=3000)
    text = " ".join(lbl.text() for lbl in dialog.findChildren(QLabel))
    assert "Proton 9.0" in text and "No disponible" in text
    assert str(service.data_dir) in text
    dialog.reject()


def test_help_button_opens_help(window, qtbot):
    qtbot.mouseClick(child(window, QPushButton, "helpButton"), _left())
    qtbot.waitUntil(lambda: window.findChild(QDialog, "helpDialog") is not None)
    dialog = window.findChild(QDialog, "helpDialog")
    assert "Proton" in " ".join(lbl.text() for lbl in dialog.findChildren(QLabel))
    dialog.reject()


def test_cover_path_is_used_when_present(qtbot, tmp_path):
    from PySide6.QtGui import QColor, QImage

    cover = tmp_path / "cover.png"
    image = QImage(60, 90, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    image.save(str(cover))
    svc = FakeService(tmp_path, [make_game("Arte", "/g/a.exe", cover_path=str(cover))])
    win = create_window(svc)
    qtbot.addWidget(win)
    win.show()
    art = child(win, QLabel, "detailCover")
    # covers decode off the GUI thread, then the label shows the record's own image
    qtbot.waitUntil(lambda: art.property("coverSource") == str(cover), timeout=3000)
    assert art.accessibleName()


def _left():
    from PySide6.QtCore import Qt

    return Qt.MouseButton.LeftButton
