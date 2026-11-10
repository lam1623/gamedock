"""Small shared widgets of the redesign: status dot, switch, one-line label, search field,
the full-bleed hero banner and the one-line notice."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from gamedock.ui import art, icons, images
from gamedock.ui import tokens as t


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class StatusDot(QWidget):
    """An 8 px state dot; colour only ever accompanies a word."""

    def __init__(self, parent: QWidget | None = None, size: int = 8) -> None:
        super().__init__(parent)
        self._color = QColor(t.TEXT_3)
        self._size = size
        self.setFixedSize(size + 4, size + 4)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.setProperty("dotColor", color)
        self.update()

    def color(self) -> str:
        return self._color.name()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(2, 2, self._size, self._size))


class Switch(QAbstractButton):
    """A neutral switch: grey track, white thumb when on, 2 px white focus ring."""

    W, H = 40, 22

    def __init__(self, name: str, accessible: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setAccessibleName(accessible)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(self.W + 6, self.H + 6)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self.W + 6, self.H + 6)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(3, 3, self.W, self.H)
        on = self.isChecked()
        enabled = self.isEnabled()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.TEXT_3 if on else t.RAISED))
        if not enabled:
            painter.setOpacity(0.5)
        painter.drawRoundedRect(track, self.H / 2, self.H / 2)
        thumb = self.H - 6
        x = track.right() - thumb - 3 if on else track.left() + 3
        painter.setBrush(QColor(t.FOCUS if on else t.TEXT_2))
        painter.drawEllipse(QRectF(x, track.top() + 3, thumb, thumb))
        if self.hasFocus():
            painter.setOpacity(1.0)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.FOCUS), 2))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), self.H / 2 + 2, self.H / 2 + 2)


class ElideLabel(QLabel):
    """One line, elided on screen; ``text()`` keeps the full text, shown as tooltip when cut."""

    def __init__(self, text: str = "", parent: QWidget | None = None, role: str = "") -> None:
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(False)
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(16, self.fontMetrics().height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 4,
                     self.fontMetrics().height() + 2)

    def is_elided(self) -> bool:
        return self.fontMetrics().horizontalAdvance(self.text()) > self.contentsRect().width()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        rect = self.contentsRect()
        metrics = self.fontMetrics()
        shown = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        painter.drawText(rect, int(self.alignment()) | Qt.AlignmentFlag.AlignVCenter, shown)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.setToolTip(text if self.is_elided() else "")
        self.updateGeometry()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.setToolTip(self.text() if self.is_elided() else "")


class SearchField(QLineEdit):
    """A search input with the magnifier drawn inside its left padding."""

    def __init__(self, name: str, placeholder: str, accessible: str,
                 parent: QWidget | None = None, height: int = t.CONTROL_H + 4) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setProperty("role", "search")
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(accessible)
        self.setClearButtonEnabled(True)
        self.setMinimumHeight(height)
        self._glyph = icons.pixmap("search", t.TEXT_3, 16)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        painter = QPainter(self)
        y = (self.height() - 16) // 2
        painter.drawPixmap(QRect(14, y, 16, 16), self._glyph)


def push(text: str, name: str, *, role: str = "", tip: str = "", icon_name: str = "",
         icon_color: str = t.TEXT, height: int = t.CONTROL_H, filled_icon: bool = False,
         accessible: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setAccessibleName(accessible or text)
    if tip:
        widget.setToolTip(tip)
        widget.setAccessibleDescription(tip)
    if role:
        widget.setProperty("role", role)
    if icon_name:
        widget.setIcon(icons.icon(icon_name, icon_color, filled=filled_icon))
        widget.setIconSize(icons.ICON_SIZE)
    widget.setMinimumHeight(height)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def icon_button(icon_name: str, name: str, accessible: str, *, role: str = "icon",
                size: int = t.CONTROL_H, color: str = t.TEXT_2) -> QPushButton:
    widget = push("", name, role=role, icon_name=icon_name, icon_color=color, height=size,
                  accessible=accessible, tip=accessible)
    widget.setFixedSize(size, size)
    return widget


class HeroBanner(QFrame):
    """Full-bleed key art: the hero cropped to fill from the centre-top, or a dark ground built
    from the cover's average colour; graphite scrims from the bottom and the left keep text
    readable. No blur, no glow. Children are laid out by the owner over the art."""

    art_changed = Signal()

    def __init__(self, cache: images.ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cache = cache
        self._hero = ""
        self._cover = ""
        self._title = ""
        self._pixmap: QPixmap | None = None
        self._edge = QColor(t.BG)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cache.loaded.connect(self._on_loaded)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._request)

    def set_edge(self, color: str) -> None:
        """The colour the scrims fade into (the page under the banner)."""
        self._edge = QColor(color)

    def set_art(self, hero_path: str, cover_path: str, title: str) -> None:
        if (hero_path, cover_path, title) == (self._hero, self._cover, self._title):
            return
        self._hero, self._cover, self._title = hero_path, cover_path, title
        self._pixmap = None
        self.setProperty("heroSource", "")
        self._request()
        self.update()
        self.art_changed.emit()

    def hero_source(self) -> str:
        return str(self.property("heroSource") or "")

    def has_hero(self) -> bool:
        return self._pixmap is not None

    def ground(self) -> QColor:
        color = self._cache.color(self._cover) if self._cover else None
        if color is None and self._title:
            color = art.title_colors(self._title)[1]
        return images.ground_color(color)

    def art_path(self) -> str:
        """The hero, or a landscape "cover" (a header or logo image) used as the hero."""
        if self._hero:
            return self._hero
        if self._cover and self._cache.is_landscape(self._cover):
            return self._cover
        return ""

    def _request(self) -> None:
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        dpr = self.devicePixelRatioF()
        if self._cover:
            self._cache.request(self._cover, 60, 90, images.FILL, 1.0)
        path = self.art_path()
        if path:
            pixmap = self._cache.request(path, width, height, images.TOP, dpr)
            if pixmap is not None:
                changed = self._pixmap is None
                self._pixmap = pixmap
                self.setProperty("heroSource", path)
                self.update()
                if changed:
                    self.art_changed.emit()

    def _on_loaded(self, key: str) -> None:
        if (self._hero and key.endswith(f"|{self._hero}")) or (
                self._cover and key.endswith(f"|{self._cover}")):
            self._request()
            self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._timer.start()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect()
        width, height = rect.width(), rect.height()
        painter.fillRect(rect, self._edge)
        if self._pixmap is not None:
            painter.drawPixmap(rect, self._pixmap)
        else:
            ground = self.ground()
            gradient = QLinearGradient(QPointF(width, 0), QPointF(width * 0.25, height))
            gradient.setColorAt(0.0, ground.lighter(135))
            gradient.setColorAt(0.55, ground)
            gradient.setColorAt(1.0, self._edge)
            painter.fillRect(rect, gradient)
        edge = QColor(self._edge)
        left = QLinearGradient(QPointF(0, 0), QPointF(width * 0.85, 0))
        for stop, alpha in ((0.0, 240), (0.5, 190), (0.75, 90), (1.0, 0)):
            edge.setAlpha(alpha)
            left.setColorAt(stop, edge)
        painter.fillRect(rect, left)
        bottom = QLinearGradient(QPointF(0, height), QPointF(0, height * 0.35))
        for stop, alpha in ((0.0, 255), (0.25, 200), (1.0, 0)):
            edge.setAlpha(alpha)
            bottom.setColorAt(stop, edge)
        painter.fillRect(rect, bottom)


class CoverLabel(QLabel):
    """A fixed-size 2:3 cover drawn from the cache (fill-crop) or the typographic fallback."""

    def __init__(self, cache: images.ImageCache, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self._cache = cache
        self._path = ""
        self._title = ""
        self.setProperty("coverSource", "")
        cache.loaded.connect(self._on_loaded)

    def set_cover(self, path: str, title: str) -> None:
        self._path, self._title = path, title
        self.setProperty("coverSource", "")
        self._refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._refresh()

    def _on_loaded(self, key: str) -> None:
        if self._path and key.endswith(f"|{self._path}"):
            self._refresh()

    def _refresh(self) -> None:
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        pixmap = (self._cache.request(self._path, width, height, images.FILL,
                                      self.devicePixelRatioF()) if self._path else None)
        if pixmap is not None and self._cache.is_landscape(self._path):
            pixmap = None  # a header or logo cropped to 2:3 says nothing: set the title instead
        if pixmap is None:
            pixmap = art.typographic_cover(self._title, width, height)
        else:
            self.setProperty("coverSource", self._path)
        rounded = QPixmap(pixmap.size())
        rounded.setDevicePixelRatio(pixmap.devicePixelRatio())
        rounded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, width, height), t.RADIUS_S, t.RADIUS_S)
        painter.setClipPath(path)
        painter.drawPixmap(QRect(0, 0, width, height), pixmap)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 31), 1))
        painter.drawPath(path)
        painter.end()
        self.setPixmap(rounded)


class Notice(QFrame):
    """A one-line notice floating over the bottom of its parent, with one optional action."""

    action = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("notice")
        self.setStyleSheet(
            f"QFrame#notice {{ background: {t.ELEVATED}; border: 1px solid {t.LINE_STRONG_RGBA};"
            f" border-radius: {t.RADIUS_M}px; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 8, 8)
        row.setSpacing(12)
        self.label = QLabel("")
        self.label.setObjectName("noticeLabel")
        self.button = push("", "noticeButton", role="link", height=28)
        self.button.clicked.connect(self._on_action)
        row.addWidget(self.label)
        row.addWidget(self.button)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        parent.installEventFilter(self)
        self.hide()

    def show_text(self, text: str, action: str = "", msecs: int = 6000) -> None:
        self.label.setText(text)
        self.button.setText(action)
        self.button.setAccessibleName(action)
        self.button.setVisible(bool(action))
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(msecs)

    def _on_action(self) -> None:
        self.hide()
        self.action.emit()

    def _place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        size = self.sizeHint()
        width = min(size.width(), parent.width() - 48)
        self.setGeometry((parent.width() - width) // 2, parent.height() - size.height() - 24,
                         width, size.height())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)


def text_width(widget: QWidget, text: str) -> int:
    return QFontMetrics(widget.font()).horizontalAdvance(text)
