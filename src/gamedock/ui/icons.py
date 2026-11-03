"""Vector icons drawn for GameDock: 24-unit stroke outlines rendered in the theme's colours.

Provenance: every path below is original geometry written for GameDock in issue #4 (simple
rectangles, circles and polylines); no third-party icon set is copied. Icons are rendered with
QtSvg from these in-memory strings, so nothing is read from disk and no asset can execute.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from gamedock.ui import styles

_PATHS: dict[str, str] = {
    "library": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/>'
               '<rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/>'
               '<rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/>'
               '<rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
    "catalog": '<circle cx="12" cy="12" r="8.5"/><path d="M15.6 8.4l-2.1 5.1-5.1 2.1 2.1-5.1z"/>',
    "downloads": '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14"/>',
    "help": '<circle cx="12" cy="12" r="8.5"/>'
            '<path d="M9.7 9.6a2.4 2.4 0 1 1 3.3 2.2c-.7.3-1 .8-1 1.5v.5"/>'
            '<path d="M12 16.4v.4"/>',
    "settings": '<path d="M4 7h9.5M18.5 7H20M4 17h3.5M12.5 17H20"/>'
                '<circle cx="16" cy="7" r="2.3"/><circle cx="10" cy="17" r="2.3"/>',
    "play": '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/>',
    "prepare": '<path d="M14.6 6.4a4 4 0 0 0-5.3 5.1l-4.8 4.8a1.6 1.6 0 0 0 2.2 2.2l4.8-4.8'
               'a4 4 0 0 0 5.1-5.3l-2.4 2.4-2.1-.4-.4-2.1z"/>',
    "desktop": '<rect x="3.5" y="4.5" width="17" height="11.5" rx="1.6"/>'
               '<path d="M9 20h6M12 16v4"/>',
    "diagnostics": '<path d="M3.5 12h4l2-5 4 10 2-5h5"/>',
    "edit": '<path d="M5 19l1-4 9.5-9.5a2.1 2.1 0 0 1 3 3L9 18z"/><path d="M13.5 7.5l3 3"/>',
    "remove": '<path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12"/>',
    "add": '<path d="M12 5v14M5 12h14"/>',
    "scan": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4h-4"/>',
    "external": '<path d="M13.5 4.5h6v6M19.5 4.5l-8 8"/>'
                '<path d="M18 14v4.5a1 1 0 0 1-1 1H5.5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1H10"/>',
    "cancel": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "extract": '<rect x="3.5" y="4.5" width="17" height="4" rx="1"/>'
               '<path d="M5 8.5v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-10M10 12.5h4"/>',
    "register": '<rect x="4" y="4" width="16" height="16" rx="2.2"/>'
                '<path d="M12 8.5v7M8.5 12h7"/>',
    "retry": '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4.5 4.5v4h4"/>',
    "image": '<rect x="3.5" y="5" width="17" height="14" rx="1.8"/>'
             '<circle cx="9" cy="10" r="1.6"/><path d="M20.5 16l-5-5-8 8"/>',
}

NAMES = tuple(_PATHS)


def svg(name: str, color: str) -> bytes:
    body = _PATHS[name].replace("currentColor", color)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    ).encode()


@lru_cache(maxsize=256)
def pixmap(name: str, color: str, size: int) -> QPixmap:
    """Render one icon at ``size`` px (x2 for sharp HiDPI) in ``color``."""
    scale = 2
    canvas = QPixmap(size * scale, size * scale)
    canvas.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg(name, color)))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    canvas.setDevicePixelRatio(scale)
    return canvas


def icon(name: str, color: str = styles.TEXT, *, checked: str = "", size: int = 20) -> QIcon:
    """An icon with a dim disabled state and an optional colour when the button is checked."""
    result = QIcon()
    result.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, color, size), QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(pixmap(name, styles.TEXT_FAINT, size), QIcon.Mode.Disabled, QIcon.State.Off)
    on = checked or color
    result.addPixmap(pixmap(name, on, size), QIcon.Mode.Normal, QIcon.State.On)
    result.addPixmap(pixmap(name, on, size), QIcon.Mode.Active, QIcon.State.On)
    return result


ICON_SIZE = QSize(20, 20)
