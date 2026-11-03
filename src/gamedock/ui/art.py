"""Cover art: the game's own local image, or an original monogram with a controller mark."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QImageReader,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from gamedock.ui import styles


def initials(name: str) -> str:
    words = [word for word in name.replace("_", " ").replace("-", " ").split() if word[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


MAX_PIXELS = 16_000_000  # the backend's decoded-size cap; bigger files are refused


def fit_image(path: str, width: int, height: int, background: str = styles.RAISED
              ) -> QImage | None:
    """Contain-fit a local raster image in ``width`` x ``height``; safe on worker threads.

    The whole picture stays visible (wide logos keep both edges); the rest is the neutral
    raised surface. Oversized sources are decoded already scaled down.
    """
    if not path or not Path(path).is_file():
        return None
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        if size.width() * size.height() > MAX_PIXELS:
            return None
        if size.width() > width * 2 or size.height() > height * 2:
            reader.setScaledSize(size.scaled(width * 2, height * 2,
                                             Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    scaled = image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    canvas = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(QColor(background))
    painter = QPainter(canvas)
    painter.drawImage((width - scaled.width()) // 2, (height - scaled.height()) // 2, scaled)
    painter.end()
    return canvas


def load_cover(path: str, width: int, height: int) -> QPixmap | None:
    """Fit the whole local image in the cover slot without cropping wide game logos."""
    image = fit_image(path, width, height)
    return QPixmap.fromImage(image) if image is not None else None


def monogram(name: str, width: int, height: int) -> QPixmap:
    """Draw a flat placeholder: initials over a small controller outline, no gradients."""
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor(styles.RAISED))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(styles.LINE), 1))
    painter.drawRect(QRectF(0.5, 0.5, width - 1, height - 1))

    font = QFont()
    font.setPixelSize(max(12, int(min(width, height) * 0.34)))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor(styles.TEXT))
    text_rect = QRectF(0, height * 0.18, width, height * 0.42)
    painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, initials(name))

    _draw_controller(painter, width, height)
    painter.end()
    return pixmap


def controller_mark(width: int, height: int) -> QPixmap:
    """The controller outline alone, on a transparent background (empty library)."""
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    _draw_controller(painter, width, height, scale=0.92, top_ratio=0.04)
    painter.end()
    return pixmap


def _draw_controller(
    painter: QPainter, width: int, height: int, scale: float = 0.46, top_ratio: float = 0.66
) -> None:
    pad_w = width * scale
    pad_h = pad_w * 0.5
    left = (width - pad_w) / 2
    top = height * top_ratio
    body = QPainterPath()
    body.addRoundedRect(QRectF(left, top, pad_w, pad_h), pad_h * 0.45, pad_h * 0.45)
    stroke = max(1.5, width / 90)
    painter.setPen(QPen(QColor(styles.GOLD), stroke))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(body)
    # D-pad cross on the left, two buttons on the right.
    cx, cy = left + pad_w * 0.28, top + pad_h / 2
    arm = pad_h * 0.22
    painter.drawLine(int(cx - arm), int(cy), int(cx + arm), int(cy))
    painter.drawLine(int(cx), int(cy - arm), int(cx), int(cy + arm))
    radius = max(1.5, pad_h * 0.09)
    painter.setBrush(QColor(styles.GOLD))
    for dx, dy in ((0.70, -0.12), (0.80, 0.14)):
        painter.drawEllipse(
            QRectF(left + pad_w * dx - radius, cy + pad_h * dy - radius, radius * 2, radius * 2)
        )


def cover_pixmap(game: dict, width: int, height: int) -> tuple[QPixmap, str]:
    """Return the pixmap to show and the cover path actually used ('' for the monogram)."""
    cover = load_cover(game.get("cover_path", ""), width, height)
    if cover is not None:
        return cover, game["cover_path"]
    return monogram(game.get("name", ""), width, height), ""
