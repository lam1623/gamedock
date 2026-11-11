"""The app icon (#10): bundled assets, the hicolor theme install and the Qt window icon.

Every install runs in a tmp data dir; the real ~/.local/share is never touched. The icon cache tool is a
fake on PATH, so no system tool runs either.
"""
from __future__ import annotations

import os
import struct
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from gamedock import desktop
from gamedock.errors import GameDockError

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src/gamedock/assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)
VIOLET = (0x95, 0x8B, 0xFF)


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", data[16:24])


def fake_cache_tool(tmp_path: Path, monkeypatch) -> Path:
    """A gtk-update-icon-cache stand-in that records its arguments and writes a fresh cache."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "cache-tool.log"
    tool = bin_dir / "gtk-update-icon-cache"
    tool.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{log}"\n'
        'for last; do :; done\n'
        'touch "$last/icon-theme.cache"\n',
        encoding="utf-8",
    )
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    return log


def test_bundled_icon_set_is_complete_and_sized():
    for svg in (ASSETS / "gamedock.svg", ASSETS / "app-icon/gamedock-small.svg",
                ASSETS / "app-icon/gamedock-16.svg"):
        root = ET.parse(svg).getroot()
        assert root.get("viewBox") == "0 0 256 256", svg
        text = svg.read_text(encoding="utf-8")
        assert "<text" not in text and "filter" not in text, "no text and no glow filters in the icon"
    for size in SIZES:
        assert png_size(ASSETS / f"app-icon/gamedock-{size}.png") == (size, size)


def test_icon_source_picks_the_tuned_marks_for_small_sizes():
    assert desktop.app_icon_source(16).name == "gamedock-16.svg"
    assert desktop.app_icon_source(24).name == "gamedock-small.svg"
    assert desktop.app_icon_source(32).name == "gamedock-small.svg"
    assert desktop.app_icon_source(48) == ASSETS / "gamedock.svg"
    assert desktop.app_icon_source(512) == ASSETS / "gamedock.svg"
    for size in SIZES:
        assert desktop.app_icon_png(size) == ASSETS / f"app-icon/gamedock-{size}.png"


def test_theme_files_cover_every_size_and_the_scalable_mark():
    files = desktop.app_icon_theme_files()
    assert desktop.APP_ICON_NAME == "gamedock"
    expected = {f"{s}x{s}/apps/gamedock.png" for s in SIZES} | {"scalable/apps/gamedock.svg"}
    assert set(files) == expected
    assert files["scalable/apps/gamedock.svg"] == ASSETS / "gamedock.svg"
    assert all(path.is_file() for path in files.values())


def test_install_writes_the_theme_icons_once(tmp_path, monkeypatch):
    log = fake_cache_tool(tmp_path, monkeypatch)
    data = tmp_path / "share"
    result = desktop.install_app_icon(data)
    theme = data / "icons/hicolor"
    assert result["theme"] == str(theme)
    assert len(result["written"]) == len(SIZES) + 1
    for rel, source in desktop.app_icon_theme_files().items():
        target = theme / rel
        assert target.read_bytes() == source.read_bytes()
        assert target.stat().st_mode & 0o777 == 0o644
    # No cache existed: GTK scans the folders, and none is created behind the user's back.
    assert result["cache"] == "absent"
    assert not (theme / "icon-theme.cache").exists()
    assert not log.exists()
    again = desktop.install_app_icon(data)
    assert again["written"] == [] and again["cache"] == "unchanged"


def test_install_refreshes_an_existing_icon_cache(tmp_path, monkeypatch):
    """GTK and GNOME Shell trust an icon-theme.cache that is not older than the theme folder, and
    adding files to 48x48/apps does not change hicolor's own mtime, so a stale cache would hide the icon."""
    log = fake_cache_tool(tmp_path, monkeypatch)
    theme = tmp_path / "share/icons/hicolor"
    theme.mkdir(parents=True)
    cache = theme / "icon-theme.cache"
    cache.write_bytes(b"stale")
    os.utime(cache, (1_000_000, 1_000_000))
    os.utime(theme, (1_000_000, 1_000_000))
    result = desktop.install_app_icon(tmp_path / "share")
    assert result["cache"] == "refreshed"
    args = log.read_text(encoding="utf-8").split()
    assert args[-1] == str(theme) and "-t" in args and "-f" in args
    assert cache.stat().st_mtime >= theme.stat().st_mtime > 1_000_000


def test_install_without_the_cache_tool_still_outdates_the_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    theme = tmp_path / "share/icons/hicolor"
    theme.mkdir(parents=True)
    cache = theme / "icon-theme.cache"
    cache.write_bytes(b"stale")
    os.utime(cache, (1_000_000, 1_000_000))
    os.utime(theme, (1_000_000, 1_000_000))
    result = desktop.install_app_icon(tmp_path / "share")
    assert result["cache"] == "outdated"
    # A cache older than its folder is ignored, so lookups scan the folders and find the new icon.
    assert theme.stat().st_mtime > cache.stat().st_mtime


def test_install_honours_xdg_data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    result = desktop.install_app_icon()
    assert result["theme"] == str(tmp_path / "xdg/icons/hicolor")
    assert (tmp_path / "xdg/icons/hicolor/scalable/apps/gamedock.svg").is_file()


def test_install_replaces_an_outdated_icon(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    target = tmp_path / "share/icons/hicolor/48x48/apps/gamedock.png"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old icon")
    result = desktop.install_app_icon(tmp_path / "share")
    assert str(target) in result["written"]
    assert target.read_bytes() == desktop.app_icon_png(48).read_bytes()


def test_install_refuses_a_symlinked_target(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    elsewhere = tmp_path / "elsewhere.png"
    elsewhere.write_bytes(b"not ours")
    link = tmp_path / "share/icons/hicolor/32x32/apps/gamedock.png"
    link.parent.mkdir(parents=True)
    link.symlink_to(elsewhere)
    with pytest.raises(GameDockError):
        desktop.install_app_icon(tmp_path / "share")
    assert elsewhere.read_bytes() == b"not ours"
    assert link.is_symlink()


def test_package_data_ships_the_icon_folder():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = data["tool"]["setuptools"]["package-data"]["gamedock"]
    assert "assets/*.svg" in patterns and "assets/app-icon/*" in patterns


def test_window_icon_carries_every_size(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from gamedock import cli

    # A QApplication, not a QGuiApplication: later widget tests in this process reuse the instance.
    QApplication.instance() or QApplication(["gamedock-test"])
    icon = cli.window_icon()
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    assert {(s, s) for s in SIZES} <= sizes
    # The 16 px pixmap is the tuned mark: its violet cell is whole (no play cut in the middle).
    image = icon.pixmap(16, 16).toImage()
    centre = image.pixelColor(11, 11)
    assert abs(centre.red() - VIOLET[0]) < 24 and abs(centre.blue() - VIOLET[2]) < 24


def test_the_window_mark_is_the_app_icon(monkeypatch):
    """The sidebar (28 px) and empty-library (72 px) mark is the app icon drawn from its SVG, at 2x."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication

    from gamedock.ui import art

    QApplication.instance() or QApplication(["gamedock-test"])
    for size in (28, 72):
        mark = art.brand_mark(size)
        assert mark.devicePixelRatio() == 2
        expected = QImage(size * 2, size * 2, QImage.Format.Format_ARGB32_Premultiplied)
        expected.fill(Qt.GlobalColor.transparent)
        painter = QPainter(expected)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(str(desktop.app_icon_source(size))).render(painter, QRectF(0, 0, size * 2, size * 2))
        painter.end()
        got = mark.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        got.setDevicePixelRatio(1)
        assert got == expected, f"{size} px mark is not the app icon"
