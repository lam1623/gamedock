"""Cover art: the game's own local image, or an original monogram with a controller mark."""

from __future__ import annotations

import zlib
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QLinearGradient,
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


def brand_mark(size: int) -> QPixmap:
    """The sidebar mark: the accent controller outline on a raised rounded tile."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QPainterPath()
    full = size * scale
    tile.addRoundedRect(QRectF(0, 0, full, full), full * 0.26, full * 0.26)
    painter.fillPath(tile, QColor(styles.RAISED))
    painter.translate(full * 0.14, full * 0.30)
    _draw_controller(painter, round(full * 0.72), round(full * 0.5), scale=1.0, top_ratio=0.0)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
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


# --- typographic covers (redesign): the title on a dark gradient derived from the title ----


def title_hue(title: str) -> int:
    return zlib.crc32(title.casefold().encode("utf-8")) % 360


def title_colors(title: str) -> tuple[QColor, QColor]:
    hue = title_hue(title)
    return QColor.fromHsl(hue, 70, 62), QColor.fromHsl((hue + 28) % 360, 56, 24)


def _wrap(title: str, metrics: QFontMetrics, width: int, lines: int) -> list[str]:
    words = title.split() or [title]
    out: list[str] = []
    current = ""
    for index, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        if metrics.horizontalAdvance(candidate) <= width or not current:
            current = candidate
            continue
        out.append(current)
        current = word
        if len(out) == lines - 1:
            rest = " ".join(words[index:])
            out.append(metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
            return out
    out.append(metrics.elidedText(current, Qt.TextElideMode.ElideRight, width))
    return out[:lines]


@lru_cache(maxsize=256)
def typographic_cover(title: str, width: int, height: int, radius: int = 0) -> QPixmap:
    """A designed fallback cover: the title set large on a gradient derived from the title.

    Every title gets its own colour, so a page of games without artwork never shows one
    repeated placeholder glyph.
    """
    from gamedock.ui import fonts  # lazy: fonts needs a QGuiApplication

    pixmap = QPixmap(max(1, width), max(1, height))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    top, bottom = title_colors(title)
    gradient = QLinearGradient(0, 0, width * 0.6, height)
    gradient.setColorAt(0.0, top)
    gradient.setColorAt(1.0, bottom)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    painter.fillPath(shape, gradient)
    shade = QLinearGradient(0, height * 0.35, 0, height)
    shade.setColorAt(0.0, QColor(0, 0, 0, 0))
    shade.setColorAt(1.0, QColor(0, 0, 0, 110))
    painter.fillPath(shape, shade)
    pad = max(8, round(width * 0.09))
    size = max(11, round(width * (0.15 if height >= width else 0.08)))
    longest = max((title or "?").split() or ["?"], key=len)
    while True:  # the longest word fits on one line: no word is ever cut
        font = fonts.px_font(size, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 98)
        metrics = QFontMetrics(font)
        if size <= 11 or metrics.horizontalAdvance(longest) <= width - pad * 2:
            break
        size -= 1
    lines = _wrap(title or "?", metrics, width - pad * 2, 4)
    painter.setFont(font)
    painter.setPen(QColor(255, 255, 255, 235))
    line_h = metrics.lineSpacing()
    y = height - pad - line_h * len(lines)
    for line in lines:
        painter.drawText(QRectF(pad, y, width - pad * 2, line_h),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
        y += line_h
    painter.setPen(QPen(QColor(255, 255, 255, 46), 2))
    painter.drawLine(pad, pad + 1, pad + max(16, width // 6), pad + 1)
    painter.end()
    return pixmap
