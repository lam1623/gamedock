"""A wrapping grid of 2:3 portrait cover cards (library and catalog).

The grid stays a real QListWidget, so the current item, hidden rows, arrow-key navigation and
accessible text keep working; only the painting is custom. Item text is ``title\\ncaption``.
Covers live in item data as pixmaps already decoded off-thread at the card's cover size; a card
without one paints the title's typographic cover, never a repeated placeholder glyph.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from gamedock.ui import art, fonts, icons
from gamedock.ui import tokens as t

ART_ROLE = Qt.ItemDataRole.UserRole + 20  # QPixmap | None: the cover at cover_size()
KIND_ROLE = Qt.ItemDataRole.UserRole + 21  # "game" or "action"
DOT_ROLE = Qt.ItemDataRole.UserRole + 22  # caption dot colour or ""
BADGE_ROLE = Qt.ItemDataRole.UserRole + 23  # "installed", "update" or ""
ICON_ROLE = Qt.ItemDataRole.UserRole + 24  # icon name of an action card
KEY_ROLE = Qt.ItemDataRole.UserRole + 25  # record id or catalog key
TITLE_ROLE = Qt.ItemDataRole.UserRole + 26  # the plain title (typographic cover, a11y)

RING = 4  # room around the cover for the 2 px white selection ring
TITLE_GAP = 10
CAPTION_GAP = 3


def badge_text(kind: str, language: str) -> str:
    table = {"installed": ("Instalado", "Installed"), "update": ("Actualización", "Update")}
    es, en = table.get(kind, ("", ""))
    return en if language == "en" else es


class CoverDelegate(QStyledItemDelegate):
    def __init__(self, grid: CoverGrid) -> None:
        super().__init__(grid)
        self._grid = grid
        self._title = fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold)
        self._caption = fonts.numeric_font(t.CAPTION_PX)
        self._badge = fonts.px_font(11, QFont.Weight.DemiBold)

    def sizeHint(self, _option: QStyleOptionViewItem,  # noqa: N802 - Qt override
                 _index: QModelIndex | QPersistentModelIndex) -> QSize:
        return self._grid.card_size()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,
              index: QModelIndex | QPersistentModelIndex) -> None:
        grid = self._grid
        cover = grid.cover_size()
        cell = option.rect
        left = cell.left() + RING
        cover_rect = QRect(left, cell.top() + RING, cover.width(), cover.height())
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        kind = index.data(KIND_ROLE) or "game"
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        title, _, caption = text.partition("\n")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(cover_rect), t.RADIUS_S, t.RADIUS_S)
        if kind == "skeleton":
            painter.fillPath(shape, QColor(t.PANEL))
            bar_y = cover_rect.bottom() + 1 + TITLE_GAP + 3
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.SURFACE))
            painter.drawRoundedRect(QRectF(cover_rect.left(), bar_y, cover_rect.width() * 0.7, 10), 4, 4)
            painter.drawRoundedRect(QRectF(cover_rect.left(), bar_y + 18, cover_rect.width() * 0.4, 8),
                                    4, 4)
            painter.restore()
            return
        if kind == "action":
            self._paint_action(painter, cover_rect, shape, title, index.data(ICON_ROLE) or "add",
                               hovered or selected)
        else:
            self._paint_cover(painter, cover_rect, shape, index)
            if hovered and not selected:
                painter.fillPath(shape, QColor(255, 255, 255, 14))
            painter.setPen(QPen(QColor(255, 255, 255, 31 if hovered else 18), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(shape)
            badge = index.data(BADGE_ROLE) or ""
            if badge:
                self._paint_badge(painter, cover_rect, badge)
            self._paint_text(painter, cover_rect, title, caption, index.data(DOT_ROLE) or "")
        if selected:
            ring = QRectF(cover_rect).adjusted(-3, -3, 3, 3)
            painter.setPen(QPen(QColor(t.FOCUS), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(ring, t.RADIUS_S + 3, t.RADIUS_S + 3)
        painter.restore()

    def _paint_cover(self, painter: QPainter, rect: QRect, shape: QPainterPath,
                     index: QModelIndex | QPersistentModelIndex) -> None:
        pixmap = index.data(ART_ROLE)
        painter.save()
        painter.setClipPath(shape)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            painter.drawPixmap(rect, pixmap)
        else:
            title = str(index.data(TITLE_ROLE) or "")
            painter.drawPixmap(rect.topLeft(),
                               art.typographic_cover(title, rect.width(), rect.height()))
        painter.restore()

    def _paint_action(self, painter: QPainter, rect: QRect, shape: QPainterPath, label: str,
                      icon_name: str, hot: bool) -> None:
        painter.fillPath(shape, QColor(t.PANEL if not hot else t.SURFACE))
        pen = QPen(QColor(255, 255, 255, 40 if hot else 26), 1, Qt.PenStyle.DashLine)
        pen.setDashPattern([4, 4])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), t.RADIUS_S, t.RADIUS_S)
        circle = 48
        center = rect.center()
        top = center.y() - circle // 2 - 16
        circle_rect = QRect(center.x() - circle // 2, top, circle, circle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.ELEVATED))
        painter.drawEllipse(circle_rect)
        glyph = icons.pixmap(icon_name, t.TEXT, 22)
        painter.drawPixmap(QRect(center.x() - 11, top + circle // 2 - 11, 22, 22), glyph)
        painter.setFont(self._title)
        painter.setPen(QColor(t.TEXT))
        label_rect = QRect(rect.left() + 8, circle_rect.bottom() + 12, rect.width() - 16, 40)
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                         | Qt.TextFlag.TextWordWrap, label)

    def _paint_badge(self, painter: QPainter, rect: QRect, badge: str) -> None:
        text = badge_text(badge, self._grid.language)
        metrics = QFontMetrics(self._badge)
        width = metrics.horizontalAdvance(text) + 16
        box = QRectF(rect.left() + 8, rect.top() + 8, width, 20)
        painter.setFont(self._badge)
        if badge == "update":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.ACCENT))
            painter.drawRoundedRect(box, 10, 10)
            painter.setPen(QColor(t.ON_ACCENT))
        else:
            painter.setBrush(QColor(26, 27, 31, 200))
            painter.setPen(QPen(QColor(255, 255, 255, 220), 1))
            painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
            painter.setPen(QColor(t.TEXT))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_text(self, painter: QPainter, rect: QRect, title: str, caption: str,
                    dot: str) -> None:
        width = rect.width()
        metrics = QFontMetrics(self._title)
        y = rect.bottom() + 1 + TITLE_GAP
        painter.setFont(self._title)
        painter.setPen(QColor(t.TEXT))
        painter.drawText(QRect(rect.left(), y, width, metrics.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, width))
        if not caption:
            return
        y += metrics.height() + CAPTION_GAP
        cap = QFontMetrics(self._caption)
        x = rect.left()
        if dot:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(dot))
            painter.drawEllipse(QRectF(x, y + cap.height() / 2 - 3, 6, 6))
            x += 12
        painter.setFont(self._caption)
        painter.setPen(QColor(t.TEXT_3 if not dot else t.TEXT_2))
        painter.drawText(QRect(x, y, width - (x - rect.left()), cap.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         cap.elidedText(caption, Qt.TextElideMode.ElideRight, width - (x - rect.left())))


class CoverGrid(QListWidget):
    """2:3 cover cards whose width adapts to the viewport; Enter activates the current card."""

    covers_resized = Signal()
    near_end = Signal()
    viewport_moved = Signal()

    def __init__(self, name: str, accessible_name: str, parent: QWidget | None = None, *,
                 language: str = "es", min_w: int = t.CARD_MIN_W, max_w: int = t.CARD_MAX_W,
                 gap: int = t.CARD_GAP) -> None:
        super().__init__(parent)
        self.language = language
        self.MIN_W, self.MAX_W, self.GAP = min_w, max_w, gap
        self.setObjectName(name)
        self.setAccessibleName(accessible_name)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(32)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._cover = QSize(self.MIN_W, round(self.MIN_W * t.COVER_RATIO))
        self.setItemDelegate(CoverDelegate(self))
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self._moved = QTimer(self)
        self._moved.setSingleShot(True)
        self._moved.setInterval(60)
        self._moved.timeout.connect(self.viewport_moved)
        self._relayout(force=True)

    # --- measured geometry --------------------------------------------------------------

    def text_height(self) -> int:
        title = QFontMetrics(fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold)).height()
        caption = QFontMetrics(fonts.numeric_font(t.CAPTION_PX)).height()
        return TITLE_GAP + title + CAPTION_GAP + caption + 6

    def cover_size(self) -> QSize:
        return QSize(self._cover)

    def card_size(self) -> QSize:
        return QSize(self._cover.width() + 2 * RING,
                     self._cover.height() + 2 * RING + self.text_height())

    def cell_height(self) -> int:
        return self.card_size().height() + t.CARD_ROW_GAP

    def columns_for(self, width: int) -> int:
        usable = max(1, width - 2 * self.frameWidth() - self._slack())
        return max(1, (usable + self.GAP) // (self.MIN_W + 2 * RING + self.GAP))

    def visible_count(self) -> int:
        return sum(1 for row in range(self.count()) if not self.item(row).isHidden())

    def rows_needed(self, width: int) -> int:
        visible = self.visible_count()
        return -(-visible // self.columns_for(width)) if visible else 0

    def height_for_rows(self, rows: int) -> int:
        return rows * self.cell_height() + 2 * self.frameWidth() + 4

    def visible_rows(self) -> list[int]:
        """Rows whose card intersects the viewport (art is requested for these only)."""
        viewport = self.viewport().rect()
        rows = []
        first = self.indexAt(QPoint(RING + 2, RING + 2))
        start = first.row() if first.isValid() else 0
        for row in range(start, self.count()):
            item = self.item(row)
            if item.isHidden():
                continue
            rect = self.visualItemRect(item)
            if rect.top() > viewport.bottom():
                break
            if rect.intersects(viewport):
                rows.append(row)
        return rows

    def _slack(self) -> int:
        return self.verticalScrollBar().sizeHint().width() + 6

    def _relayout(self, force: bool = False) -> None:
        usable = max(self.MIN_W, self.viewport().width() - self._slack())
        columns = max(1, (usable + self.GAP) // (self.MIN_W + 2 * RING + self.GAP))
        cell_w = usable // columns
        width = max(self.MIN_W - 24, min(self.MAX_W, cell_w - self.GAP - 2 * RING))
        cover = QSize(width, round(width * t.COVER_RATIO))
        changed = cover != self._cover
        if force or changed or self.gridSize().width() != cell_w:
            self._cover = cover
            self.setGridSize(QSize(cell_w, self.cell_height()))
            self.doItemsLayout()
        if changed:
            self.covers_resized.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()
        self._moved.start()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._moved.start()

    def _on_scroll(self, value: int) -> None:
        self._moved.start()
        bar = self.verticalScrollBar()
        if bar.maximum() > 0 and bar.maximum() - value < self.cell_height():
            self.near_end.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.currentItem()
            if item is not None and not item.isHidden():
                self.itemActivated.emit(item)
                return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().focusInEvent(event)
        if self.currentItem() is None:
            for row in range(self.count()):
                if not self.item(row).isHidden():
                    self.setCurrentRow(row)
                    break


def set_card(item: QListWidgetItem, *, title: str, caption: str, key: str, kind: str = "game",
             dot: str = "", badge: str = "", icon_name: str = "", language: str = "es") -> None:
    item.setText(f"{title}\n{caption}" if caption else title)
    item.setData(TITLE_ROLE, title)
    item.setData(KEY_ROLE, key)
    item.setData(KIND_ROLE, kind)
    item.setData(DOT_ROLE, dot)
    item.setData(BADGE_ROLE, badge)
    item.setData(ICON_ROLE, icon_name)
    accessible = f"{title}, {caption}" if caption else title
    if badge:
        accessible += f", {badge_text(badge, language)}"
    item.setData(Qt.ItemDataRole.AccessibleTextRole, accessible)
    item.setToolTip(title)
