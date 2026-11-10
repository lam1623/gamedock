"""Off-thread image decoding with a pixmap cache.

Every image is decoded with ``QImageReader`` on a private pool, scaled once to the exact target
size (``fill``: crop from the centre, ``top``: crop from the centre-top, ``contain``: whole
picture, transparent margins) and cached as a pixmap per (path, size, mode). Consumers ask with
:meth:`ImageCache.request`; when the picture is ready :attr:`ImageCache.loaded` fires with its key
and the consumer re-reads it, so a late answer for a view that moved on is simply unused.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QImage, QImageReader, QPixmap

FILL = "fill"
TOP = "top"
CONTAIN = "contain"
LOGO = "logo"  # transparent margins trimmed, then contain-fit
MAX_PIXELS = 16_000_000  # the backend's decoded-size cap
MAX_BYTES = 32 * 1024 * 1024


def decode(path: str, width: int, height: int, mode: str) -> QImage | None:
    """Worker-safe: the image at ``path`` fitted to ``width`` x ``height`` in ``mode``."""
    if not path or width <= 0 or height <= 0:
        return None
    file = Path(path)
    try:
        if not file.is_file() or file.stat().st_size > MAX_BYTES:
            return None
    except OSError:
        return None
    reader = QImageReader(str(file))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        if size.width() * size.height() > MAX_PIXELS:
            return None
        mode_aspect = (Qt.AspectRatioMode.KeepAspectRatio if mode in (CONTAIN, LOGO)
                       else Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        target = size.scaled(width, height, mode_aspect)
        if size.width() > target.width() * 2 and size.height() > target.height() * 2:
            reader.setScaledSize(target * 2)
    image = reader.read()
    if image.isNull():
        return None
    if mode == LOGO:
        image = trim_transparent(image)
        return image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    if mode == CONTAIN:
        return image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    scaled = image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    left = max(0, (scaled.width() - width) // 2)
    top = 0 if mode == TOP else max(0, (scaled.height() - height) // 2)
    return scaled.copy(left, top, width, height)


_CLEAR = bytes(range(256)).maketrans(bytes(range(9)), bytes(9))  # alpha <= 8 counts as empty


def trim_transparent(image: QImage) -> QImage:
    """The image cropped to the bounding box of its visible pixels (alpha above 8)."""
    if not image.hasAlphaChannel():
        return image
    alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
    width, height, stride = alpha.width(), alpha.height(), alpha.bytesPerLine()
    data = bytes(alpha.constBits())
    top = bottom = None
    left, right = width, -1
    for y in range(height):
        row = data[y * stride:y * stride + width].translate(_CLEAR)
        stripped = row.lstrip(b"\0")
        if not stripped:
            continue
        top = y if top is None else top
        bottom = y
        left = min(left, width - len(stripped))
        right = max(right, len(row.rstrip(b"\0")) - 1)
    if top is None or right < left:
        return image
    return image.copy(left, top, right - left + 1, bottom - top + 1)


def average_color(image: QImage) -> QColor:
    small = image.convertToFormat(QImage.Format.Format_RGB32).scaled(
        8, 8, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    r = g = b = 0
    count = small.width() * small.height() or 1
    for y in range(small.height()):
        for x in range(small.width()):
            color = small.pixelColor(x, y)
            r += color.red()
            g += color.green()
            b += color.blue()
    return QColor(r // count, g // count, b // count)


def ground_color(color: QColor | None) -> QColor:
    """A dark, desaturated ground derived from a cover's average colour."""
    if color is None or not color.isValid():
        return QColor("#24252b")
    hue, sat, _light, _ = color.getHsl()
    return QColor.fromHsl(max(0, hue), min(90, int(sat * 0.6)), 46)


LANDSCAPE = 1.15  # a "cover" wider than this is a header or logo, not a 2:3 cover


def source_aspect(path: str) -> float | None:
    """Worker-safe: width / height read from the file header."""
    size = QImageReader(path).size()
    return size.width() / size.height() if size.isValid() and size.height() > 0 else None


class _Signals(QObject):
    done = Signal(str, object, object, object)  # key, QImage | None, QColor | None, aspect


class _Decode(QRunnable):
    def __init__(self, key: str, path: str, size: QSize, mode: str, signals: _Signals) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._args = (key, path, size, mode)
        self._signals = signals

    def run(self) -> None:  # worker thread
        key, path, size, mode = self._args
        try:
            image = decode(path, size.width(), size.height(), mode)
            color = average_color(image) if image is not None else None
            aspect = source_aspect(path) if image is not None else None
        except Exception:  # noqa: BLE001 - a broken file draws the typographic fallback
            image, color, aspect = None, None, None
        try:
            self._signals.done.emit(key, image, color, aspect)
        except RuntimeError:  # the cache went away during shutdown
            pass


class ImageCache(QObject):
    """Bounded pixmap cache filled by a small decode pool."""

    loaded = Signal(str)
    idle = Signal()

    def __init__(self, parent: QObject | None = None, *, threads: int = 2,
                 capacity: int = 320) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(threads)
        self._signals = _Signals(self)
        self._signals.done.connect(self._on_done)
        self._cache: OrderedDict[str, QPixmap | None] = OrderedDict()
        self._colors: dict[str, QColor] = {}
        self._aspects: dict[str, float] = {}
        self._pending: set[str] = set()
        self._capacity = capacity
        self._closed = False

    @staticmethod
    def key(path: str, width: int, height: int, mode: str) -> str:
        return f"{mode}|{width}x{height}|{path}"

    @property
    def active_count(self) -> int:
        return len(self._pending)

    def cached(self, path: str, width: int, height: int, mode: str) -> QPixmap | None:
        return self._cache.get(self.key(path, width, height, mode))

    def failed(self, path: str, width: int, height: int, mode: str) -> bool:
        key = self.key(path, width, height, mode)
        return key in self._cache and self._cache[key] is None

    def color(self, path: str) -> QColor | None:
        return self._colors.get(path)

    def aspect(self, path: str) -> float | None:
        """The source's width / height once any size of it was decoded."""
        return self._aspects.get(path)

    def is_landscape(self, path: str) -> bool:
        aspect = self._aspects.get(path)
        return aspect is not None and aspect > LANDSCAPE

    def request(self, path: str, width: int, height: int, mode: str = FILL,
                dpr: float = 1.0) -> QPixmap | None:
        """The cached pixmap, or None after scheduling its decode (``loaded`` fires later)."""
        if not path or width <= 0 or height <= 0:
            return None
        key = self.key(path, width, height, mode)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if key not in self._pending and not self._closed:
            self._pending.add(key)
            scale = max(1.0, dpr)
            size = QSize(round(width * scale), round(height * scale))
            self._pool.start(_Decode(f"{key}|{scale}", path, size, mode, self._signals))
        return None

    @Slot(str, object, object, object)
    def _on_done(self, tagged: str, image: object, color: object, aspect: object) -> None:
        key, _, scale = tagged.rpartition("|")
        self._pending.discard(key)
        path = key.split("|", 2)[2]
        pixmap: QPixmap | None = None
        if isinstance(image, QImage) and not image.isNull():
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(float(scale))
        if isinstance(color, QColor):
            self._colors[path] = color
        if isinstance(aspect, float):
            self._aspects[path] = aspect
        self._cache[key] = pixmap
        while len(self._cache) > self._capacity:
            self._cache.popitem(last=False)
        if not self._closed:
            self.loaded.emit(key)
        if not self._pending:
            self.idle.emit()

    def forget(self, path: str) -> None:
        """Drop every cached size of ``path`` (the file was replaced)."""
        for key in [k for k in self._cache if k.endswith(f"|{path}")]:
            del self._cache[key]
        self._colors.pop(path, None)
        self._aspects.pop(path, None)

    def close(self) -> None:
        """Stop scheduling; queued decodes are dropped, running ones finish on their own."""
        self._closed = True
        self._pool.clear()
        self._pending.clear()

    def wait(self, msecs: int = -1) -> bool:
        return self._pool.waitForDone(msecs)
