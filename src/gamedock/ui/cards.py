"""Art cards: a responsive QListWidget grid, its painting delegate and image fitting helpers.

The grid stays a real QListWidget (rows, current item, hidden rows, keyboard navigation and
accessible text work as before); only the painting changes. Item text keeps ``title\\nmeta`` so
existing callers and tests read it unchanged. Art lives in item data as an already-fitted
pixmap, so painting never decodes or scales an image file.
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QListView,
    QListWidget,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from gamedock.ui import art, styles
from gamedock.ui.art import fit_image

ART_ROLE = Qt.ItemDataRole.UserRole + 10  # QPixmap, already fitted 16:9 (cover or monogram)
SOURCE_ROLE = Qt.ItemDataRole.UserRole + 11  # path of the real image shown, '' for monogram
TONE_ROLE = Qt.ItemDataRole.UserRole + 12  # 'accent', 'error' or '' for the meta line

TITLE_PX = 16
META_PX = 14
ART_W, ART_H = 416, 234  # stored art size; cards draw it scaled down, never up from tiny


def art_pixmap(path: str, name: str, width: int = ART_W, height: int = ART_H
               ) -> tuple[QPixmap, str]:
    """GUI thread: the fitted image at ``path`` or an original monogram; returns the source."""
    image = fit_image(path, width, height)
    if image is not None:
        return QPixmap.fromImage(image), path
    return art.monogram(name, width, height), ""


def elide_lines(text: str, metrics: QFontMetrics, width: int, lines: int) -> str:
    """Return ``text`` when it wraps into ``lines`` lines, else the lines with the last elided."""
    if width <= 0 or metrics.horizontalAdvance(text) <= width:
        return text
    elide = Qt.TextElideMode.ElideRight
    if lines <= 1:
        return metrics.elidedText(text, elide, width)
    words = text.split()
    out: list[str] = []
    current = ""
    index = 0
    while index < len(words):
        candidate = f"{current} {words[index]}" if current else words[index]
        if metrics.horizontalAdvance(candidate) <= width:
            current = candidate
            index += 1
            continue
        if not current:  # one word wider than the line
            current = words[index]
            index += 1
        out.append(metrics.elidedText(current, elide, width))
        current = ""
        if len(out) == lines - 1 and index < len(words):
            out.append(metrics.elidedText(" ".join(words[index:]), elide, width))
            return "\n".join(out)
    return text


class ElidedLabel(QLabel):
    """A wrapping label capped at ``lines`` lines; the full text stays in tooltip and a11y."""

    def __init__(self, role: str = "", lines: int = 2, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self._lines = lines
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        if role:
            self.setProperty("role", role)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setAccessibleName(text)
        self._refit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refit()

    def _refit(self) -> None:
        width = self.contentsRect().width()
        shown = elide_lines(self._full, QFontMetrics(self.font()), width, self._lines)
        clipped = shown.replace("\n", " ") != self._full
        self.setToolTip(self._full if clipped else "")
        if self.text() != shown:
            self.setText(shown)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        metrics = QFontMetrics(self.font())
        return QSize(0, metrics.lineSpacing())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        metrics = QFontMetrics(self.font())
        count = max(1, min(self._lines, self.text().count("\n") + 1))
        width = self.contentsRect().width()
        if width > 0 and "\n" not in self.text():
            count = max(1, min(self._lines,
                               metrics.boundingRect(QRect(0, 0, width, 10_000),
                                                    Qt.TextFlag.TextWordWrap,
                                                    self.text()).height()
                               // max(1, metrics.lineSpacing())))
        return QSize(super().sizeHint().width(), metrics.lineSpacing() * count + 4)


class CardDelegate(QStyledItemDelegate):
    """Paints one card: fitted art on top, a two-line title and a meta line under it."""

    def __init__(self, grid: CardGrid) -> None:
        super().__init__(grid)
        self._grid = grid
        self._title = QFont()
        self._title.setPixelSize(TITLE_PX)
        self._title.setWeight(QFont.Weight.DemiBold)
        self._meta = QFont()
        self._meta.setPixelSize(META_PX)

    def sizeHint(self, _option: QStyleOptionViewItem,  # noqa: N802 - Qt override
                 _index: QModelIndex | QPersistentModelIndex) -> QSize:
        return self._grid.card_size()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,
              index: QModelIndex | QPersistentModelIndex) -> None:
        card = self._grid.card_size()
        rect = QRect(option.rect.topLeft(), card)
        rect.moveLeft(option.rect.left() + (option.rect.width() - card.width()) // 2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = selected and self._grid.hasFocus()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(rect).adjusted(1, 1, -1, -1)
        outline = QPainterPath()
        outline.addRoundedRect(frame, 10, 10)
        painter.fillPath(outline, QColor(styles.RAISED if selected else styles.SURFACE))

        art_rect = QRect(rect.left() + 1, rect.top() + 1, rect.width() - 2, self._grid.art_height())
        pixmap = index.data(ART_ROLE)
        painter.save()
        painter.setClipPath(outline)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            painter.drawPixmap(art_rect, pixmap)
        else:
            painter.fillRect(art_rect, QColor(styles.RAISED))
        painter.restore()

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        title, _, meta = text.partition("\n")
        pad = 12
        text_w = rect.width() - pad * 2
        y = art_rect.bottom() + 10
        painter.setFont(self._title)
        painter.setPen(QColor(styles.TEXT))
        metrics = QFontMetrics(self._title)
        shown = elide_lines(title, metrics, text_w, 2)
        title_rect = QRect(rect.left() + pad, y, text_w, metrics.lineSpacing() * 2)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
                         | Qt.TextFlag.TextWordWrap, shown)
        painter.setFont(self._meta)
        tone = index.data(TONE_ROLE) or ""
        painter.setPen(QColor({"accent": styles.GOLD, "error": styles.ERROR}.get(
            tone, styles.TEXT_DIM)))
        meta_metrics = QFontMetrics(self._meta)
        meta_rect = QRect(rect.left() + pad, title_rect.bottom() + 4, text_w,
                          meta_metrics.lineSpacing())
        painter.drawText(meta_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         meta_metrics.elidedText(meta, Qt.TextElideMode.ElideRight, text_w))

        if selected or hovered:
            width = 2 if selected else 1
            color = styles.GOLD if selected else styles.TEXT_DIM
            if selected and not focused:
                color = styles.GOLD_MUTED
            painter.setPen(QPen(QColor(color), width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(rect).adjusted(width / 2 + 0.5, width / 2 + 0.5,
                                                          -width / 2 - 0.5, -width / 2 - 0.5),
                                    10, 10)
        else:
            painter.setPen(QPen(QColor(styles.LINE), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(outline)
        painter.restore()


class CardGrid(QListWidget):
    """A wrapping grid of art cards whose width adapts to the viewport."""

    MIN_W = 196
    MAX_W = 268
    GAP = 14

    def __init__(self, name: str, accessible_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setAccessibleName(accessible_name)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._card = QSize(self.MIN_W, self._height_for(self.MIN_W))
        self.setItemDelegate(CardDelegate(self))
        self._relayout(force=True)

    # --- measured geometry --------------------------------------------------------------

    @staticmethod
    def _height_for(width: int) -> int:
        art_h = round(width * 9 / 16)
        title = QFontMetrics(_px_font(TITLE_PX, True)).lineSpacing() * 2
        meta = QFontMetrics(_px_font(META_PX)).lineSpacing()
        return art_h + 10 + title + 4 + meta + 12

    def card_size(self) -> QSize:
        return QSize(self._card)

    def art_height(self) -> int:
        return round(self._card.width() * 9 / 16)

    def cell_height(self) -> int:
        return self._card.height() + self.GAP

    def columns_for(self, width: int) -> int:
        usable = max(1, width - 2 * self.frameWidth() - 4)
        return max(1, (usable + self.GAP) // (self.MIN_W + self.GAP))

    def rows_needed(self, width: int) -> int:
        visible = sum(1 for row in range(self.count()) if not self.item(row).isHidden())
        if visible == 0:
            return 0
        return -(-visible // self.columns_for(width))

    def height_for_rows(self, rows: int) -> int:
        return rows * self.cell_height() + 2 * self.frameWidth() + 8

    def _relayout(self, force: bool = False) -> None:
        # IconMode wraps early by about a scroll bar's width; measured slack keeps the
        # computed column count equal to the one Qt actually lays out.
        slack = self.verticalScrollBar().sizeHint().width() + 10
        usable = max(self.MIN_W, self.viewport().width() - slack)
        columns = max(1, (usable + self.GAP) // (self.MIN_W + self.GAP))
        cell_w = usable // columns
        width = max(self.MIN_W - 20, min(self.MAX_W, cell_w - self.GAP))
        card = QSize(width, self._height_for(width))
        if force or card != self._card or self.gridSize().width() != cell_w:
            self._card = card
            self.setGridSize(QSize(cell_w, card.height() + self.GAP))
            self.doItemsLayout()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()


def _px_font(px: int, bold: bool = False) -> QFont:
    font = QFont()
    font.setPixelSize(px)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    return font
