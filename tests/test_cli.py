"""CLI dispatch tests with isolated backend boundaries."""
from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

import pytest


class ServiceError(Exception):
    """A user-facing service error."""


@pytest.fixture
def service_boundary(monkeypatch):
    calls = []

    class FakeService:
        def __init__(self, data_dir=None):
            self.data_dir = Path(data_dir or "/isolated/gamedock")
            calls.append(("init", self.data_dir))

        def list_games(self):
            return [{"id": "test-id", "name": "Test game"}]

        def add_game(self, values):
            calls.append(("add", values))
            return {"id": "test-id", **values}

        def import_satisfactory(self, workspace):
            calls.append(("import", Path(workspace)))
            return {"id": "test-id", "name": "Satisfactory"}

        def prepare_game(self, game_id):
            calls.append(("prepare", game_id))
            return {"game_id": game_id, "status": "prepared", "message": "Preparado"}

        def launch_game(self, game_id):
            calls.append(("launch", game_id))
            return {"game_id": game_id, "status": "running", "pid": 1234}

        def game_status(self, game_id):
            return {"game_id": game_id, "status": "exited", "exit_code": 0}

        def diagnose_game(self, game_id):
            return {"game_id": game_id, "checks": [], "log_tail": ""}

        def create_desktop(self, game_id, desktop=True):
            calls.append(("desktop", game_id, desktop))
            return {"paths": ["/isolated/gamedock.desktop"], "trusted": True, "warnings": []}

        def run_game(self, game_id):
            calls.append(("run", game_id))
            return 42

    module = types.ModuleType("gamedock.service")
    module.GameService = FakeService
    module.GameDockError = ServiceError
    monkeypatch.setitem(sys.modules, "gamedock.service", module)
    return FakeService, calls


def cli():
    return importlib.import_module("gamedock.cli")


def test_list_returns_real_service_records(service_boundary, capsys):
    assert cli().main(["list"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": "test-id", "name": "Test game"}]


def test_add_dispatches_explicit_values(service_boundary, capsys, tmp_path):
    _, calls = service_boundary
    exe = tmp_path / "Game with spaces.exe"
    assert cli().main(["--data-dir", str(tmp_path), "add", "--name", "Local game", "--exe", str(exe)]) == 0
    assert calls[0] == ("init", tmp_path)
    result = json.loads(capsys.readouterr().out)
    assert result["name"] == "Local game"
    assert result["exe"] == str(exe)


def test_import_preserves_the_explicit_workspace(service_boundary, capsys, tmp_path):
    _, calls = service_boundary
    assert cli().main(["import-satisfactory", "--workspace", str(tmp_path)]) == 0
    assert ("import", tmp_path) in calls
    assert json.loads(capsys.readouterr().out)["name"] == "Satisfactory"


def test_prepare_is_prepared_not_gameplay_verified(service_boundary, capsys):
    assert cli().main(["prepare", "test-id"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "prepared"
    assert "verified" not in result


def test_launch_reports_process_start_not_compatibility(service_boundary, capsys):
    assert cli().main(["launch", "test-id"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "running"


def test_desktop_menu_only_is_explicit(service_boundary, capsys):
    _, calls = service_boundary
    assert cli().main(["desktop", "test-id", "--menu-only"]) == 0
    assert ("desktop", "test-id", False) in calls
    assert json.loads(capsys.readouterr().out)["trusted"] is True


@pytest.mark.parametrize("command", ["status", "diagnose"])
def test_read_commands_return_json(service_boundary, capsys, command):
    assert cli().main([command, "test-id"]) == 0
    assert json.loads(capsys.readouterr().out)["game_id"] == "test-id"


def test_worker_exit_code_is_not_replaced_with_success(service_boundary):
    assert cli().main(["_run", "test-id"]) == 42


def test_service_error_is_actionable_and_has_no_traceback(service_boundary, monkeypatch, capsys):
    service, _ = service_boundary

    def fail(self, game_id):
        raise ServiceError("No se encontró el ejecutable")

    monkeypatch.setattr(service, "prepare_game", fail)
    assert cli().main(["prepare", "missing"]) == 1
    captured = capsys.readouterr()
    assert "No se encontró el ejecutable" in captured.err
    assert "Traceback" not in captured.err


def test_failed_operation_returns_a_failing_exit(service_boundary, monkeypatch, capsys):
    service, _ = service_boundary
    monkeypatch.setattr(service, "prepare_game", lambda self, ident: {"status": "failed", "message": "Falta Proton"})
    assert cli().main(["prepare", "test-id"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_default_command_opens_the_real_gui_boundary(service_boundary, monkeypatch):
    module = cli()
    opened = []
    monkeypatch.setattr(module, "open_gui", lambda service: opened.append(service.data_dir) or 0)
    assert module.main([]) == 0
    assert opened == [Path("/isolated/gamedock")]
