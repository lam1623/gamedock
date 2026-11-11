"""SVG icons: the Lucide stroke set bundled in ``gamedock/assets/icons`` (ISC, see PROVENANCE).

Icons are read once from the package, recoloured by replacing ``currentColor`` and rendered with
QtSvg at twice their size for sharp HiDPI. GameDock names map to Lucide file names below.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from gamedock.ui import tokens

ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"

FILES: dict[str, str] = {
    "library": "library-big",
    "catalog": "compass",
    "downloads": "arrow-down-to-line",
    "software": "package-open",
    "help": "circle-help",
    "settings": "settings",
    "play": "play",
    "prepare": "wrench",
    "repair": "hammer",
    "desktop": "monitor",
    "diagnostics": "activity",
    "edit": "pencil",
    "remove": "trash-2",
    "add": "plus",
    "search": "search",
    "scan": "refresh-cw",
    "refresh": "refresh-cw",
    "external": "external-link",
    "cancel": "x",
    "close": "x",
    "back": "chevron-left",
    "next": "chevron-right",
    "chevron": "chevron-down",
    "more": "ellipsis",
    "info": "info",
    "folder": "folder-open",
    "check": "check",
    "retry": "rotate-ccw",
    "image": "image",
    "update": "circle-arrow-up",
    "extract": "package-open",
    "register": "square-plus",
    "sort": "arrow-up-down",
    "alert": "circle-alert",
    "gamepad": "gamepad-2",
    "language": "languages",
    "download": "cloud-download",
    "like": "thumbs-up",  # #14 Me gusta
    "love": "heart",  # #14 Me encanta
}

NAMES = tuple(FILES)


@lru_cache(maxsize=64)
def _source(name: str) -> str:
    return (ICON_DIR / f"{FILES[name]}.svg").read_text(encoding="utf-8")


def svg(name: str, color: str, *, filled: bool = False) -> bytes:
    text = _source(name).replace("currentColor", color)
    if filled:
        text = text.replace('fill="none"', f'fill="{color}"', 1)
    return text.encode()


@lru_cache(maxsize=512)
def pixmap(name: str, color: str, size: int, filled: bool = False) -> QPixmap:
    """Render one icon at ``size`` px (x2 for sharp HiDPI) in ``color``."""
    scale = 2
    canvas = QPixmap(size * scale, size * scale)
    canvas.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg(name, color, filled=filled)))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    canvas.setDevicePixelRatio(scale)
    return canvas


def icon(name: str, color: str = tokens.TEXT, *, checked: str = "", size: int = 20,
         filled: bool = False) -> QIcon:
    """An icon with a dim disabled state and an optional colour when the button is checked."""
    result = QIcon()
    normal = pixmap(name, color, size, filled)
    result.addPixmap(normal, QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(normal, QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(pixmap(name, tokens.TEXT_3, size, filled), QIcon.Mode.Disabled,
                     QIcon.State.Off)
    on = pixmap(name, checked or color, size, filled)
    result.addPixmap(on, QIcon.Mode.Normal, QIcon.State.On)
    result.addPixmap(on, QIcon.Mode.Active, QIcon.State.On)
    return result


ICON_SIZE = QSize(18, 18)
