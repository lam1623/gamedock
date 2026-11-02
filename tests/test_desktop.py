"""Desktop entry generation following the freedesktop Desktop Entry spec."""

import shutil
import subprocess
from pathlib import Path

import pytest

from gamedock import desktop
from gamedock.errors import GameDockError

VALIDATE = shutil.which("desktop-file-validate")


def test_quote_exec_arg_escapes_percent_and_quotes():
    assert desktop.quote_exec_arg("plain") == "plain"
    assert desktop.quote_exec_arg("a b") == '"a b"'
    assert desktop.quote_exec_arg("100%") == "100%%"
    assert desktop.quote_exec_arg('say "hi"') == '"say \\\\"hi\\\\""'
    assert desktop.quote_exec_arg("$HOME") == '"\\\\$HOME"'
    assert desktop.quote_exec_arg("back\\slash") == '"back\\\\\\\\slash"'


def test_rejects_newline_and_nul():
    for bad in ("a\nb", "a\x00b", "a\rb"):
        with pytest.raises(GameDockError):
            desktop.quote_exec_arg(bad)


def test_desktop_dir_reads_user_dirs(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
    assert desktop.desktop_dir(home=tmp_path, config_home=cfg) == tmp_path / "Escritorio"


def test_desktop_dir_none_without_user_dirs(tmp_path):
    assert desktop.desktop_dir(home=tmp_path, config_home=tmp_path / "none") is None


def build_content(tmp_path):
    return desktop.build_entry(
        name="Mi Juego 100%",
        game_id="abc-123",
        data_dir=tmp_path / "datos con espacio %ñ",
        python="/usr/bin/python3",
        icon=None,
    )


def test_entry_exec_uses_module_not_worktree(tmp_path):
    content = build_content(tmp_path)
    exec_line = next(x for x in content.splitlines() if x.startswith("Exec="))
    assert "-m gamedock --data-dir" in exec_line
    assert "launch abc-123" in exec_line
    assert "%%ñ" in exec_line and '"' in exec_line
    assert "feat-1-engine" not in content
    assert "X-GameDock-Id=abc-123" in content


@pytest.mark.skipif(VALIDATE is None, reason="desktop-file-validate missing")
def test_generated_file_passes_validator(tmp_path):
    f = tmp_path / "x.desktop"
    f.write_text(build_content(tmp_path), encoding="utf-8")
    f.chmod(0o755)
    res = subprocess.run([VALIDATE, str(f)], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


def test_write_entries_menu_and_desktop(tmp_path):
    apps = tmp_path / "apps"
    desk = tmp_path / "Desk"
    desk.mkdir()
    out = desktop.write_entries(
        game_id="abc-123",
        content="[Desktop Entry]\nX-GameDock-Id=abc-123\n",
        applications_dir=apps,
        desktop_dir=desk,
        trust=False,
    )
    assert len(out["paths"]) == 2
    for p in out["paths"]:
        assert Path(p).stat().st_mode & 0o777 == 0o755
    assert out["trusted"] is False
    assert any("gio" in w or "confianza" in w for w in out["warnings"])


def test_write_entries_refuses_foreign_file(tmp_path):
    apps = tmp_path / "apps"
    apps.mkdir()
    (apps / "gamedock-abc-123.desktop").write_text("[Desktop Entry]\nName=Other\n")
    with pytest.raises(GameDockError, match="otra aplicación"):
        desktop.write_entries(
            game_id="abc-123",
            content="[Desktop Entry]\nX-GameDock-Id=abc-123\n",
            applications_dir=apps,
            desktop_dir=None,
            trust=False,
        )


def test_write_entries_overwrites_own_file(tmp_path):
    apps = tmp_path / "apps"
    content = "[Desktop Entry]\nX-GameDock-Id=abc-123\nName=A\n"
    desktop.write_entries("abc-123", content, apps, None, trust=False)
    desktop.write_entries("abc-123", content.replace("Name=A", "Name=B"), apps, None, trust=False)
    assert "Name=B" in (apps / "gamedock-abc-123.desktop").read_text()


def test_trust_with_fake_gio_reads_back(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gio = bindir / "gio"
    gio.write_text(
        '#!/bin/sh\nif [ "$1" = set ]; then echo set >> "$0.log"; exit 0; fi\n'
        'echo "metadata::trusted: true"\n'
    )
    gio.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    desk = tmp_path / "Desk"
    desk.mkdir()
    out = desktop.write_entries(
        "abc-123", "[Desktop Entry]\nX-GameDock-Id=abc-123\n", tmp_path / "apps", desk, trust=True
    )
    assert out["trusted"] is True
    assert (bindir / "gio.log").exists()
