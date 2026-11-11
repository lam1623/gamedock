"""Installer checks avoid installing packages or modifying the real desktop."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest


def installer():
    path = Path(__file__).parents[1] / "scripts" / "install_app.py"
    spec = importlib.util.spec_from_file_location("gamedock_installer", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_desktop_exec_has_a_stable_module_target(tmp_path):
    module = installer()
    content = module.desktop_content(Path("/opt/shared python/bin/python"), Path("/opt/icons/game.svg"))
    path = tmp_path / "gamedock.desktop"
    path.write_text(content)
    assert "-m" in content and "gamedock" in content
    assert "worktrees" not in content
    assert "Terminal=false" in content
    completed = subprocess.run(["desktop-file-validate", str(path)], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_desktop_argument_literals_cannot_become_field_codes():
    module = installer()
    quoted = module.exec_argument('/opt/a %f "quoted" $value`literal`/python')
    assert "%%f" in quoted
    assert quoted.startswith('"') and quoted.endswith('"')
    assert "\\\\\"" in quoted


def test_desktop_arguments_reject_control_characters():
    module = installer()
    with pytest.raises(ValueError):
        module.exec_argument("/opt/python\nExec=not-python")


def test_xdg_desktop_location_is_respected(tmp_path):
    module = installer()
    config = tmp_path / ".config"
    config.mkdir()
    (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
    assert module.desktop_directory(tmp_path, config) == tmp_path / "Escritorio"


def test_missing_xdg_config_falls_back_without_shell_evaluation(tmp_path):
    module = installer()
    assert module.desktop_directory(tmp_path, tmp_path / ".config") == tmp_path / "Desktop"


def test_unrelated_existing_entry_is_preserved(tmp_path):
    module = installer()
    path = tmp_path / "gamedock.desktop"
    path.write_text("[Desktop Entry]\nName=Unrelated\n")
    with pytest.raises(FileExistsError):
        module.write_entry(path, "[Desktop Entry]\nName=GameDock\n")
    assert "Unrelated" in path.read_text()


def test_identical_entry_is_idempotent_and_executable(tmp_path):
    module = installer()
    path = tmp_path / "gamedock.desktop"
    text = "[Desktop Entry]\nName=GameDock\n"
    module.write_entry(path, text)
    module.write_entry(path, text)
    assert path.read_text() == text
    assert path.stat().st_mode & 0o111


def test_entry_names_the_theme_icon(tmp_path):
    module = installer()
    content = module.desktop_content(Path("/opt/python"), module.ICON_NAME)
    assert "\nIcon=gamedock\n" in content
    path = tmp_path / "gamedock.desktop"
    path.write_text(content)
    completed = subprocess.run(["desktop-file-validate", str(path)], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_own_entry_with_an_older_icon_is_replaced(tmp_path):
    module = installer()
    path = tmp_path / "gamedock.desktop"
    path.write_text(module.desktop_content(Path("/opt/python"), Path("/opt/old/gamedock.svg")))
    new = module.desktop_content(Path("/opt/python"), module.ICON_NAME)
    module.write_entry(path, new)
    assert path.read_text() == new
    assert path.stat().st_mode & 0o111
    assert [entry.name for entry in tmp_path.iterdir()] == ["gamedock.desktop"]  # no temporary left


def test_an_entry_that_differs_beyond_its_icon_is_kept(tmp_path):
    module = installer()
    path = tmp_path / "gamedock.desktop"
    other = module.desktop_content(Path("/opt/other python"), Path("/opt/old.svg"))
    path.write_text(other)
    with pytest.raises(FileExistsError):
        module.write_entry(path, module.desktop_content(Path("/opt/python"), module.ICON_NAME))
    assert path.read_text() == other


def test_install_writes_the_theme_icon_and_names_it(tmp_path, monkeypatch, capsys):
    module = installer()
    python = tmp_path / "python"
    python.write_text("")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))  # no uv, validator, gio or icon cache tool
    assert module.main(["--python", str(python), "--skip-deps", "--no-desktop"]) == 0
    entry = tmp_path / "data/applications/gamedock.desktop"
    assert "\nIcon=gamedock\n" in entry.read_text()
    assert (tmp_path / "data/icons/hicolor/48x48/apps/gamedock.png").is_file()
    assert (tmp_path / "data/icons/hicolor/scalable/apps/gamedock.svg").is_file()
    report = json.loads(capsys.readouterr().out)
    assert report["icon"] == "gamedock" and report["theme"]["cache"] == "absent"
