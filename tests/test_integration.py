"""End-to-end desktop and native UI checks using real isolated game processes."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from gamedock.service import GameService
from gamedock.ui import create_window


def wait_for_receipt(receipt: Path, timeout: float = 12.0) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if receipt.is_file():
            return json.loads(receipt.read_text())
        time.sleep(0.05)
    raise AssertionError("The real launched fixture did not write its receipt")


def local_fixture(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    config = home / ".config"
    config.mkdir(parents=True)
    (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    data = home / "Library with % literal"
    service = GameService(data)
    receipt = tmp_path / "actual-argv.json"
    install = tmp_path / "install dir"
    install.mkdir()
    exe = install / "native % fixture.py"
    exe.write_text(
        f"#!{sys.executable}\n"
        "import json,sys,time\nfrom pathlib import Path\n"
        f"Path({str(receipt)!r}).write_text(json.dumps(sys.argv[1:]))\n"
        "time.sleep(0.15)\n"
    )
    exe.chmod(0o755)
    args = ["argument with spaces", "%f", 'quote"here', "$HOME", "ámbito"]
    game = service.add_game({"name": "Native fixture", "exe": str(exe), "platform": "linux", "args": args})
    return service, game, receipt, args


def test_generated_desktop_executes_the_registered_game_with_literal_arguments(tmp_path, monkeypatch):
    service, game, receipt, expected = local_fixture(tmp_path, monkeypatch)
    result = service.create_desktop(game["id"], desktop=True)
    assert len(result["paths"]) == 2
    desktop = next(Path(value) for value in result["paths"] if Path(value).parent.name == "Escritorio")
    assert desktop.stat().st_mode & 0o111
    subprocess.run(["desktop-file-validate", str(desktop)], check=True, capture_output=True)
    launched = subprocess.run(["gio", "launch", str(desktop)], capture_output=True, text=True, timeout=15, check=False)
    assert launched.returncode == 0, launched.stderr
    assert wait_for_receipt(receipt) == expected
    deadline = time.monotonic() + 8
    status = service.game_status(game["id"])
    while status["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        status = service.game_status(game["id"])
    assert status["status"] == "exited", status
    assert status["exit_code"] == 0
    assert len(service.list_games()) == 1


def test_actual_ui_play_button_uses_real_service_and_real_native_worker(qtbot, tmp_path, monkeypatch):
    service, game, receipt, expected = local_fixture(tmp_path, monkeypatch)
    window = create_window(service)
    qtbot.addWidget(window)
    window.show()
    button = window.findChild(QPushButton, "playButton")
    assert button is not None and button.isEnabled()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(receipt.is_file, timeout=12000)
    assert json.loads(receipt.read_text()) == expected
    qtbot.waitUntil(lambda: service.game_status(game["id"])["status"] == "exited", timeout=10000)
    assert service.get_game(game["id"])["status"] == "exited"
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
