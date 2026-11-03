"""The Catálogo workspace: search the indexed source, pick a mirror, download, extract, add.

Every CatalogService call runs in an owned :class:`_Operation` QThread. Worker threads only
emit Qt signals; the panel (GUI thread) receives them queued and is the only code touching
widgets. Each operation has a token and a ``threading.Event`` for cancellation, and stays
registered until its thread has really finished, so :meth:`CatalogPanel.is_busy` never lies
and no running QThread is destroyed. Nothing downloaded is ever executed here.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any
from urllib.parse import urlparse

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import art, cards, icons, styles
from gamedock.ui.art import fit_image
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.dialogs import button, label

SOURCE_URL = "https://repack-games.com/"
SOURCE_HOST = urlparse(SOURCE_URL).hostname or SOURCE_URL
PAGE_SIZE = 80
SEARCH_DELAY_MS = 250
ROW_ROLE = Qt.ItemDataRole.UserRole
JOB_STATE_ROLE = Qt.ItemDataRole.UserRole + 20  # status key of the row ('downloading', ...)
JOB_FRACTION_ROLE = Qt.ItemDataRole.UserRole + 21  # 0..1 real progress, or None when unknown
INSTALLER_NAME = re.compile(r"(setup|install)", re.IGNORECASE)
ART_BATCH = 8  # at most this many visible entries waiting or loading art at a time
ART_PARALLEL = 2  # at most this many artwork operations in flight
ART_DELAY_MS = 150  # settle time after scrolling before the visible batch is chosen
ART_KINDS = ("art", "gallery")
MEDIA_KEYS = ("cover_path", "screenshot_paths", "image_urls", "description")
HERO_COVER = QSize(480, 270)  # decoded size of the selected cover; labels scale it down
SHOT_SIZE = QSize(240, 135)
SHOTS = 3
JOB_TONES = {"failed": "error", "downloading": "accent", "extracting": "accent",
             "ready": "accent", "cancelling": "", "starting": "accent"}

Work = Callable[[Callable[[dict], None], threading.Event], Any]


def _extractable(job: dict | None) -> bool:
    """Downloaded, or a cancelled/failed extraction whose archive was kept (backend still checks)."""
    job = job or {}
    status = job.get("status")
    return status == "downloaded" or (status in ("cancelled", "failed") and bool(job.get("archive_path")))


CATALOG_STYLE = f"""
QListWidget#downloadJobList {{
    background: transparent; border: none; padding: 0; outline: none;
}}
QListWidget#downloadJobList:focus {{ border: none; }}
QProgressBar#catalogProgressBar {{
    background: {styles.RAISED}; border: none; border-radius: 3px;
}}
QProgressBar#catalogProgressBar::chunk {{ background: {styles.GOLD}; border-radius: 3px; }}
"""


class JobDelegate(QStyledItemDelegate):
    """One download row: title, state with real bytes, and a thin bar only for known totals."""

    ROW_H = 78

    def __init__(self, parent: QListWidget) -> None:
        super().__init__(parent)
        self._list = parent
        self._title = QFont()
        self._title.setPixelSize(16)
        self._title.setWeight(QFont.Weight.DemiBold)
        self._meta = QFont()
        self._meta.setPixelSize(14)

    def sizeHint(self, option: QStyleOptionViewItem,  # noqa: N802 - Qt override
                 _index: QModelIndex | QPersistentModelIndex) -> QSize:
        return QSize(max(200, option.rect.width()), self.ROW_H)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem,
              index: QModelIndex | QPersistentModelIndex) -> None:
        rect = QRect(option.rect).adjusted(0, 3, 0, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        painter.fillPath(shape, QColor(styles.RAISED if selected else styles.SURFACE))
        edge = styles.GOLD if selected and self._list.hasFocus() else (
            styles.TEXT_DIM if hovered else styles.LINE)
        painter.setPen(QPen(QColor(edge), 2 if selected and self._list.hasFocus() else 1))
        painter.drawPath(shape)
        if selected:
            painter.fillRect(QRect(rect.left() + 1, rect.top() + 12, 3, rect.height() - 24),
                             QColor(styles.GOLD))
        title, _, meta = str(index.data(Qt.ItemDataRole.DisplayRole) or "").partition("\n")
        pad = 16
        width = rect.width() - pad * 2
        title_metrics = QFontMetrics(self._title)
        painter.setFont(self._title)
        painter.setPen(QColor(styles.TEXT))
        painter.drawText(QRect(rect.left() + pad, rect.top() + 10, width,
                               title_metrics.lineSpacing()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         title_metrics.elidedText(title, Qt.TextElideMode.ElideRight, width))
        meta_metrics = QFontMetrics(self._meta)
        painter.setFont(self._meta)
        state = str(index.data(JOB_STATE_ROLE) or "")
        tone = JOB_TONES.get(state, "")
        painter.setPen(QColor({"accent": styles.GOLD, "error": styles.ERROR}.get(
            tone, styles.TEXT_DIM)))
        meta_top = rect.top() + 12 + title_metrics.lineSpacing()
        painter.drawText(QRect(rect.left() + pad, meta_top, width, meta_metrics.lineSpacing()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         meta_metrics.elidedText(meta, Qt.TextElideMode.ElideRight, width))
        fraction = index.data(JOB_FRACTION_ROLE)
        if isinstance(fraction, float):
            track = QRectF(rect.left() + pad, rect.bottom() - 12, width, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(styles.LINE))
            painter.drawRoundedRect(track, 2, 2)
            filled = QRectF(track)
            filled.setWidth(max(0.0, min(1.0, fraction)) * track.width())
            painter.setBrush(QColor(styles.GOLD if state != "failed" else styles.ERROR))
            if filled.width() > 0:
                painter.drawRoundedRect(filled, 2, 2)
        painter.restore()


class _Operation(QThread):
    """One CatalogService call off the GUI thread; reports only through signals."""

    progressed = Signal(int, object)
    succeeded = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, token: int, work: Work, parent: QWidget) -> None:
        super().__init__(parent)
        self.token = token
        self.cancel = threading.Event()
        self._work = work

    def report(self, payload: dict) -> None:  # worker thread: emit, never touch widgets
        self.progressed.emit(self.token, dict(payload or {}))

    def run(self) -> None:  # worker thread
        try:
            result = self._work(self.report, self.cancel)
        except Exception as exc:  # noqa: BLE001 - every service failure becomes visible
            self.failed.emit(self.token, str(exc) or type(exc).__name__)
        else:
            self.succeeded.emit(self.token, result)


@dataclass
class _Op:
    kind: str
    thread: _Operation
    on_done: Callable[[Any], None]
    on_error: Callable[[str], None]
    on_progress: Callable[[dict], None] | None = None
    meta: dict = field(default_factory=dict)
    progress: dict | None = None
    cancelling: bool = False
    settled: bool = False


class CatalogPanel(QWidget):
    """Searchable source index, selected page with mirrors, and the persistent download queue."""

    game_added = Signal(str)
    idle = Signal()
    page_changed = Signal(str)  # 'browse' or 'downloads'
    activity_changed = Signal(int)  # transfers, extractions and registrations in flight

    def __init__(
        self,
        catalog_service: Any,
        library_service: Any,
        language: str = "es",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.catalog = catalog_service
        self.library = library_service
        self.tr_ = CatalogText(language)
        self._ops: dict[int, _Op] = {}
        self._token = 0
        self._halted = False
        self._stats: dict | None = None
        self._search_seq = 0
        self._searching = False
        self._matched: int | None = None
        self._next_offset: int | None = None
        self._query = ""
        self._selected: dict | None = None
        self._details_seq = 0
        self._details_failed = False
        self._scan_token: int | None = None
        self._jobs: list[dict] = []
        self._select_key: str | None = None
        self._exe_fill: tuple | None = None
        # Artwork: only for visible cards, in bounded batches, never at application start.
        self._art_capable = callable(getattr(catalog_service, "artwork", None))
        self._art_gen = 0
        self._art_queue: list[str] = []
        self._art_tried: set[str] = set()
        self.art_peak = 0  # most entries ever waiting or loading at once (measured by tests)
        self._gallery_seq = 0
        self._gallery_wanted: str | None = None
        self._hero_id: str | None = None
        self._hero_cover: QImage | None = None
        self._hero_source = ""
        self._hero_shots: list[QImage] = []
        self._placeholders: dict[str, QPixmap] = {}
        self._activity = 0
        self._art_timer = QTimer(self)
        self._art_timer.setSingleShot(True)
        self._art_timer.setInterval(ART_DELAY_MS)
        self._art_timer.timeout.connect(self._schedule_art)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self._run_search)

        self.setObjectName("catalogPanel")
        self.setStyleSheet(CATALOG_STYLE)
        self._build()
        self._show_entry(None)
        self._sync_job_actions()
        self._load_stats()
        self._run_search()
        self._load_jobs()

    # --- layout ------------------------------------------------------------------------

    def _build(self) -> None:
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        self.message = label("", "message", selectable=True)
        self.message.setObjectName("catalogMessage")
        self.message.hide()
        column.addWidget(self.message)
        self.catalog_views = QStackedWidget()
        self.catalog_views.setObjectName("catalogViews")
        self.browse_page = self._build_browse()
        self.downloads_page = self._build_downloads()
        self.catalog_views.addWidget(self.browse_page)
        self.catalog_views.addWidget(self.downloads_page)
        column.addWidget(self.catalog_views, 1)

    def _build_browse(self) -> QWidget:
        tr = self.tr_
        page = QWidget()
        page.setObjectName("catalogBrowsePage")
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("catalogSearchInput")
        self.search_input.setPlaceholderText(tr("catalog.search"))
        self.search_input.setAccessibleName(tr("catalog.search.name"))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumSize(240, styles.CONTROL_H)
        self.search_input.setMaximumWidth(380)
        self.search_input.textChanged.connect(self._on_query_changed)
        self.status_label = label("", "secondary", wrap=False)
        self.status_label.setObjectName("catalogStatusLabel")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)
        self.scan_button = button(tr("catalog.scan"), "catalogScanButton", tip=tr("tip.scan"))
        self.scan_button.setIcon(icons.icon("scan"))
        self.scan_button.setIconSize(icons.ICON_SIZE)
        self.scan_button.clicked.connect(self._on_scan_clicked)
        head.addWidget(self.search_input, 1)
        head.addWidget(self.status_label, 1)
        head.addWidget(self.scan_button)
        column.addLayout(head)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("catalogProgressBar")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.hide()
        column.addWidget(self.progress_bar)
        column.addWidget(self._build_detail())

        self.empty_label = label("", "secondary")
        self.empty_label.setObjectName("catalogEmptyLabel")
        self.empty_label.hide()
        self.result_list = cards.CardGrid("catalogResultList", tr("catalog.list.name"))
        self.result_list.currentItemChanged.connect(self._on_result_changed)
        self.result_list.verticalScrollBar().valueChanged.connect(
            lambda _value: self._art_timer.start())
        self.result_list.viewport().installEventFilter(self)
        self.more_button = button(tr("catalog.more"), "catalogMoreButton", role="quiet")
        self.more_button.clicked.connect(lambda: self._run_search(append=True))
        self.more_button.hide()
        column.addWidget(self.empty_label)
        column.addWidget(self.result_list, 1)
        column.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(self._build_downloads_bar())
        return page

    def _build_detail(self) -> QFrame:
        tr = self.tr_
        panel = QFrame()
        panel.setObjectName("catalogDetail")
        row = QHBoxLayout(panel)
        row.setContentsMargins(16, 16, 16, 16)
        row.setSpacing(22)

        media = QVBoxLayout()
        media.setSpacing(8)
        self.cover_label = QLabel()
        self.cover_label.setObjectName("catalogCover")
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setProperty("coverSource", "")
        self.cover_label.setFixedSize(320, 180)
        media.addWidget(self.cover_label)
        self.gallery = QWidget()
        self.gallery.setObjectName("catalogGallery")
        shots = QHBoxLayout(self.gallery)
        shots.setContentsMargins(0, 0, 0, 0)
        shots.setSpacing(8)
        self.shot_labels: list[QLabel] = []
        for number in range(SHOTS):
            shot = QLabel()
            shot.setObjectName(f"catalogShot{number}")
            shot.setProperty("role", "shot")
            shot.setProperty("imageSource", "")
            shot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            shot.hide()
            shots.addWidget(shot)
            self.shot_labels.append(shot)
        shots.addStretch(1)
        media.addWidget(self.gallery)
        media.addStretch(1)
        row.addLayout(media)

        info = QVBoxLayout()
        info.setSpacing(8)
        self.title_label = cards.ElidedLabel("title", lines=2)
        self.title_label.setObjectName("catalogTitleLabel")
        meta = QHBoxLayout()
        meta.setSpacing(12)
        self.source_label = label("", "secondary", wrap=False, selectable=True)
        self.source_label.setObjectName("catalogSourceLabel")
        self.source_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)
        self.detail_state = label("", "chip", wrap=False)
        self.detail_state.setObjectName("catalogDetailState")
        meta.addWidget(self.detail_state)
        meta.addWidget(self.source_label, 1)
        self.description = cards.ElidedLabel(lines=3)
        self.description.setObjectName("catalogDescription")
        self.mirror_combo = QComboBox()
        self.mirror_combo.setObjectName("catalogMirrorCombo")
        self.mirror_combo.setAccessibleName(tr("catalog.mirror.name"))
        self.mirror_combo.setMinimumHeight(styles.CONTROL_H)
        self.mirror_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mirror_combo.setMinimumContentsLength(18)
        self.mirror_combo.setMaximumWidth(560)
        self.mirror_combo.currentIndexChanged.connect(self._sync_detail_actions)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.download_button = button(tr("catalog.download"), "catalogDownloadButton",
                                      role="primary", tip=tr("tip.download"))
        self.download_button.setIcon(icons.icon("downloads", styles.ON_GOLD))
        self.download_button.setMinimumWidth(150)
        self.download_button.clicked.connect(self.download_selected)
        self.open_link_button = button(tr("catalog.open_link"), "catalogOpenLinkButton",
                                       tip=tr("tip.open_link"), height=styles.PRIMARY_H)
        self.open_link_button.setIcon(icons.icon("external"))
        self.open_link_button.clicked.connect(self.open_selected_link)
        self.retry_button = button(tr("catalog.retry"), "catalogRetryButton", role="quiet",
                                   height=styles.PRIMARY_H)
        self.retry_button.setIcon(icons.icon("retry"))
        self.retry_button.clicked.connect(self._load_details)
        self.retry_button.hide()
        for widget in (self.download_button, self.open_link_button, self.retry_button):
            widget.setIconSize(icons.ICON_SIZE)
        actions.addWidget(self.download_button)
        actions.addWidget(self.open_link_button)
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        info.addWidget(self.title_label)
        info.addLayout(meta)
        info.addWidget(self.description)
        info.addSpacing(4)
        info.addWidget(self.mirror_combo)
        info.addLayout(actions)
        info.addStretch(1)  # mirrors and Descargar stay under the title on wide windows
        row.addLayout(info, 1)
        self.detail_panel = panel
        panel.installEventFilter(self)
        return panel

    def _build_downloads_bar(self) -> QFrame:
        tr = self.tr_
        bar = QFrame()
        bar.setObjectName("downloadsBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 8, 10, 8)
        row.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(icons.pixmap("downloads", styles.GOLD, 20))
        self.bar_label = label("", wrap=False)
        self.bar_label.setObjectName("downloadsBarLabel")
        self.bar_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bar_progress = QProgressBar()
        self.bar_progress.setObjectName("downloadsBarProgress")
        self.bar_progress.setProperty("role", "thin")
        self.bar_progress.setTextVisible(False)
        self.bar_progress.setFixedSize(160, 4)
        self.show_downloads_button = button(tr("downloads.view"), "catalogShowDownloadsButton",
                                            role="quiet")
        self.show_downloads_button.clicked.connect(self.show_downloads)
        row.addWidget(mark)
        row.addWidget(self.bar_label, 1)
        row.addWidget(self.bar_progress)
        row.addWidget(self.show_downloads_button)
        bar.hide()
        self.downloads_bar = bar
        return bar

    def _build_downloads(self) -> QWidget:
        tr = self.tr_
        page = QWidget()
        page.setObjectName("downloadsPanel")
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.jobs_count = label("", "secondary", wrap=False)
        self.jobs_count.setObjectName("downloadCountLabel")
        head.addWidget(self.jobs_count)
        head.addStretch(1)
        self.job_list = QListWidget()
        self.job_list.setObjectName("downloadJobList")
        self.job_list.setAccessibleName(tr("downloads.list.name"))
        self.job_list.setWordWrap(True)
        self.job_list.setUniformItemSizes(True)
        self.job_list.setMouseTracking(True)
        self.job_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.job_list.setItemDelegate(JobDelegate(self.job_list))
        self.job_list.currentItemChanged.connect(self._sync_job_actions)
        self.jobs_empty = label(tr("downloads.empty"), "secondary")
        self.jobs_empty.setObjectName("downloadEmptyLabel")
        left.addLayout(head)
        left.addWidget(self.jobs_empty)
        left.addWidget(self.job_list, 1)
        row.addLayout(left, 1)

        side = QFrame()
        side.setObjectName("downloadActions")
        side.setFixedWidth(320)
        box = QVBoxLayout(side)
        box.setContentsMargins(18, 18, 18, 18)
        box.setSpacing(10)
        self.job_title = cards.ElidedLabel("title", lines=3)
        self.job_title.setObjectName("downloadSelectedTitle")
        self.job_state = label("", "secondary")
        self.job_state.setObjectName("downloadSelectedState")
        self.exe_combo = QComboBox()
        self.exe_combo.setObjectName("downloadExeCombo")
        self.exe_combo.setAccessibleName(tr("downloads.exe.name"))
        self.exe_combo.setMinimumHeight(styles.CONTROL_H)
        self.exe_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.exe_combo.setMinimumContentsLength(12)
        self.exe_combo.currentIndexChanged.connect(self._sync_job_actions)
        self.installer_notice = label(tr("downloads.installer"), "secondary")
        self.installer_notice.setObjectName("downloadInstallerNotice")
        self.installer_notice.setToolTip(tr("tip.installer"))
        self.installer_notice.hide()
        self.extract_button = button(tr("downloads.extract"), "downloadExtractButton",
                                     tip=tr("tip.extract"))
        self.extract_button.setIcon(icons.icon("extract"))
        self.extract_button.clicked.connect(self.extract_selected_job)
        self.register_button = button(tr("downloads.register"), "downloadRegisterButton",
                                      role="primary", tip=tr("tip.register"))
        self.register_button.setIcon(icons.icon("register", styles.ON_GOLD))
        self.register_button.clicked.connect(self.register_selected_job)
        self.cancel_button = button(tr("downloads.cancel"), "downloadCancelButton",
                                    tip=tr("tip.cancel"))
        self.cancel_button.setIcon(icons.icon("cancel"))
        self.cancel_button.clicked.connect(self.cancel_selected_job)
        for widget in (self.extract_button, self.register_button, self.cancel_button):
            widget.setIconSize(icons.ICON_SIZE)
        box.addWidget(self.job_title)
        box.addWidget(self.job_state)
        box.addSpacing(6)
        box.addWidget(self.exe_combo)
        box.addWidget(self.installer_notice)
        box.addSpacing(6)
        box.addWidget(self.register_button)
        box.addWidget(self.extract_button)
        box.addWidget(self.cancel_button)
        box.addStretch(1)  # the actions stay next to the selected download's title
        row.addWidget(side, 0, Qt.AlignmentFlag.AlignTop)
        return page

    # --- pages ---------------------------------------------------------------------------

    def show_downloads(self) -> None:
        """Show the Descargas page; the same panel keeps every operation running."""
        self._set_page(self.downloads_page, "downloads")

    def show_browse(self) -> None:
        self._set_page(self.browse_page, "browse")

    def downloads_shown(self) -> bool:
        return self.catalog_views.currentWidget() is self.downloads_page

    def _set_page(self, page: QWidget, key: str) -> None:
        if self.catalog_views.currentWidget() is page:
            return
        self.catalog_views.setCurrentWidget(page)
        if key == "browse":
            self._art_timer.start()
        self.page_changed.emit(key)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Resize:
            if watched is self.detail_panel:
                QTimer.singleShot(0, self, self._fit_hero)
            elif watched is self.result_list.viewport():
                self._art_timer.start()
        return super().eventFilter(watched, event)

    # --- operations --------------------------------------------------------------------

    def is_busy(self) -> bool:
        """True while any owned worker thread has not finished."""
        return bool(self._ops)

    def cancel_all(self) -> None:
        """Signal every owned operation to stop and start no new ones (shutdown path)."""
        self._halted = True
        self._search_timer.stop()
        for op in self._ops.values():
            op.cancelling = True
            op.thread.cancel.set()
        if self._ops:
            self._show_message(self.tr_("op.closing"))
        self._sync_all()

    def _start(
        self,
        kind: str,
        work: Work,
        on_done: Callable[[Any], None],
        on_error: Callable[[str], None],
        *,
        on_progress: Callable[[dict], None] | None = None,
        meta: dict | None = None,
    ) -> int | None:
        if self._halted:
            return None
        self._token += 1
        token = self._token
        thread = _Operation(token, work, self)
        thread.progressed.connect(self._on_progress)
        thread.succeeded.connect(self._on_succeeded)
        thread.failed.connect(self._on_failed)
        thread.finished.connect(self._on_thread_finished)
        self._ops[token] = _Op(kind, thread, on_done, on_error, on_progress, dict(meta or {}))
        thread.start()
        return token

    def _active(self, kind: str | None = None) -> list[tuple[int, _Op]]:
        return [(token, op) for token, op in self._ops.items()
                if not op.settled and (kind is None or op.kind == kind)]

    @Slot(int, object)
    def _on_progress(self, token: int, payload: object) -> None:
        op = self._ops.get(token)
        if op is None or op.settled:
            return
        op.progress = payload if isinstance(payload, dict) else {}
        if op.on_progress is not None:
            op.on_progress(op.progress)
        if op.kind == "scan":
            self._sync_status()
        self._sync_progress()

    @Slot(int, object)
    def _on_succeeded(self, token: int, result: object) -> None:
        op = self._ops.get(token)
        if op is None:
            return
        op.settled = True
        try:
            op.on_done(result)
        except Exception as exc:  # noqa: BLE001 - a malformed answer stays visible
            if op.kind not in ART_KINDS:  # a broken image never becomes an error banner
                self._show_message(self.tr_("catalog.error", message=str(exc)), error=True)
        if op.kind not in ART_KINDS:
            self._sync_all()

    @Slot(int, str)
    def _on_failed(self, token: int, message: str) -> None:
        op = self._ops.get(token)
        if op is None:
            return
        op.settled = True
        op.on_error(message)
        if op.kind not in ART_KINDS:
            self._sync_all()

    @Slot()
    def _on_thread_finished(self) -> None:
        thread = self.sender()
        if not isinstance(thread, _Operation):
            return
        op = self._ops.pop(thread.token, None)
        thread.wait(1000)  # already returned from run(); this only joins the native thread
        thread.deleteLater()
        if op is not None and not op.settled:  # defensive: a thread that emitted nothing
            op.settled = True
        if op is not None and op.kind in ART_KINDS:
            self._pump_art()
        else:
            self._sync_all()
        if not self._ops:
            self.idle.emit()

    def _sync_all(self) -> None:
        self._sync_status()
        self._sync_scan_button()
        self._sync_detail_actions()
        self._refresh_jobs_view()
        self._sync_progress()

    # --- status line and scan ----------------------------------------------------------

    def _load_stats(self) -> None:
        def done(result: dict) -> None:
            self._stats = dict(result or {})
            self._sync_status()

        def failed(message: str) -> None:
            self._show_message(self.tr_("catalog.error", message=message), error=True)

        self._start("stats", lambda _p, _c: self.catalog.stats(), done, failed)

    def _scan_op(self) -> _Op | None:
        if self._scan_token is None:
            return None
        op = self._ops.get(self._scan_token)
        return op if op is not None and not op.settled else None

    def _sync_status(self) -> None:
        tr = self.tr_
        parts = [SOURCE_HOST]
        stats = self._stats
        if stats is None:
            parts.append(tr("catalog.loading"))
        else:
            indexed = int(stats.get("indexed") or 0)
            if self._query and self._matched is not None:
                parts.append(tr("catalog.matched", matched=tr.number(self._matched),
                                indexed=tr.number(indexed)))
            else:
                parts.append(tr("catalog.count", indexed=tr.number(indexed)))
        scan = self._scan_op()
        if scan is not None:
            progress = scan.progress or {}
            if progress.get("total"):
                parts.append(tr("catalog.scanning", done=tr.number(progress.get("done") or 0),
                                total=tr.number(progress["total"])))
            else:
                parts.append(tr("catalog.scanning.start"))
        elif stats is not None:
            if not stats.get("indexed") and not stats.get("last_sync"):
                parts.append(tr("catalog.none"))
            else:
                parts.append(tr("catalog.complete" if stats.get("complete")
                                else "catalog.partial"))
        self.status_label.setText(" · ".join(parts))
        self.status_label.setToolTip(SOURCE_URL)

    def _sync_scan_button(self) -> None:
        scan = self._scan_op()
        if scan is None:
            self.scan_button.setText(self.tr_("catalog.scan"))
            self.scan_button.setEnabled(not self._halted)
        elif scan.cancelling:
            self.scan_button.setText(self.tr_("catalog.stopping"))
            self.scan_button.setEnabled(False)
        else:
            self.scan_button.setText(self.tr_("catalog.stop"))
            self.scan_button.setEnabled(True)
        self.scan_button.setAccessibleName(self.scan_button.text())

    def _on_scan_clicked(self) -> None:
        scan = self._scan_op()
        if scan is not None:
            scan.cancelling = True
            scan.thread.cancel.set()
            self._sync_all()
            return
        tr = self.tr_

        def work(progress: Callable[[dict], None], cancel: threading.Event) -> dict:
            return self.catalog.sync_index(progress=progress, cancel=cancel)

        def done(result: dict) -> None:
            result = dict(result or {})
            errors = list(result.get("errors") or [])
            if errors:
                self._show_message(tr("catalog.scan.errors", count=len(errors),
                                      first=errors[0]), error=True)
            else:
                self._show_message(tr("catalog.scan.done",
                                      done=result.get("sitemaps_done", 0),
                                      total=result.get("sitemaps_total", 0)))
            self._load_stats()
            self._run_search()

        def failed(message: str) -> None:
            self._show_message(tr("catalog.error", message=message), error=True)
            self._load_stats()

        self.message.hide()
        self._scan_token = self._start("scan", work, done, failed)
        self._sync_all()

    def _sync_progress(self) -> None:
        source: _Op | None = self._scan_op()
        if source is None:
            row = self._current_row()
            if row is not None and row.get("op") is not None:
                op = self._ops.get(row["op"])
                source = op if op is not None and not op.settled else None
        bar = self.progress_bar
        if source is None:
            bar.hide()
            return
        progress = source.progress or {}
        total = progress.get("total")
        if total:
            bar.setRange(0, 1000 if total > 1000 else int(total))
            done = int(progress.get("done") or 0)
            bar.setValue(int(done * 1000 / total) if total > 1000 else done)
        else:
            bar.setRange(0, 0)  # real work without a known total
        bar.show()

    # --- search ------------------------------------------------------------------------

    def _on_query_changed(self, _text: str) -> None:
        self._search_timer.start()

    def _run_search(self, append: bool = False) -> None:
        self._search_timer.stop()
        query = self.search_input.text().strip()
        offset = (self._next_offset or 0) if append else 0
        if append and self._next_offset is None:
            return
        self._search_seq += 1
        seq = self._search_seq
        self._searching = True
        self.more_button.setEnabled(False)

        def done(result: dict) -> None:
            if seq != self._search_seq:
                return  # a newer query owns the list
            self._searching = False
            self._query = query
            self._matched = int(result.get("matched") or 0)
            if self._stats is not None and "indexed" in result:
                self._stats["indexed"] = result["indexed"]
            self._next_offset = result.get("next_offset")
            self._fill_results(list(result.get("items") or []), append)

        def failed(message: str) -> None:
            if seq != self._search_seq:
                return
            self._searching = False
            self.more_button.setEnabled(True)
            self._show_message(self.tr_("catalog.error", message=message), error=True)

        if self._start("search", lambda _p, _c: self.catalog.search(query, PAGE_SIZE, offset),
                       done, failed) is None:
            self._searching = False

    def _entry_text(self, entry: dict) -> str:
        state = self.tr_("catalog.verified" if entry.get("title_verified")
                         else "catalog.unverified")
        date = str(entry.get("lastmod") or "")[:10]
        return f"{entry.get('title') or entry.get('url', '')}\n{state}" + (
            f" · {date}" if date else "")

    def _placeholder(self, title: str) -> QPixmap:
        key = art.initials(title)
        if key not in self._placeholders:
            self._placeholders[key] = art.monogram(title, cards.ART_W, cards.ART_H)
        return self._placeholders[key]

    def _make_result(self, entry: dict) -> QListWidgetItem:
        item = QListWidgetItem(self._entry_text(entry))
        item.setData(ROW_ROLE, dict(entry))
        item.setData(cards.ART_ROLE, self._placeholder(entry.get("title") or entry.get("id", "")))
        item.setData(cards.SOURCE_ROLE, "")
        item.setToolTip(entry.get("url", "") if entry.get("title_verified")
                        else f"{entry.get('url', '')}\n{self.tr_('tip.unverified')}")
        item.setData(Qt.ItemDataRole.AccessibleTextRole,
                     self._entry_text(entry).replace("\n", ", "))
        return item

    def _fill_results(self, items: list[dict], append: bool) -> None:
        listing = self.result_list
        selected_id = (self._selected or {}).get("id")
        listing.blockSignals(True)
        if not append:
            listing.clear()
            self._reset_art()
        for entry in items:
            listing.addItem(self._make_result(entry))
        for row in range(listing.count()):
            if listing.item(row).data(ROW_ROLE).get("id") == selected_id:
                listing.setCurrentRow(row)
                break
        listing.blockSignals(False)
        indexed = int((self._stats or {}).get("indexed") or 0)
        empty = listing.count() == 0
        self.empty_label.setText(self.tr_("catalog.empty.match" if self._query or indexed
                                          else "catalog.empty.index"))
        self.empty_label.setVisible(empty)
        self.more_button.setVisible(self._next_offset is not None)
        self.more_button.setEnabled(True)
        self._sync_status()
        self._art_timer.start()

    def _store_entry(self, entry: dict) -> None:
        for row in range(self.result_list.count()):
            item = self.result_list.item(row)
            if item.data(ROW_ROLE).get("id") == entry.get("id"):
                fresh = self._make_result(entry)
                item.setText(fresh.text())
                item.setToolTip(fresh.toolTip())
                known = item.data(ROW_ROLE) or {}
                merged = dict(entry)
                for key in MEDIA_KEYS:  # details never erase art already found
                    if known.get(key) and not merged.get(key):
                        merged[key] = known[key]
                item.setData(ROW_ROLE, merged)
                item.setData(Qt.ItemDataRole.AccessibleTextRole,
                             fresh.data(Qt.ItemDataRole.AccessibleTextRole))

    # --- details -----------------------------------------------------------------------

    def _on_result_changed(self, current: QListWidgetItem | None, *_args: object) -> None:
        if current is None:
            return
        entry = current.data(ROW_ROLE)
        if self._selected is not None and entry.get("id") == self._selected.get("id"):
            return
        self._selected = dict(entry)
        self.message.hide()
        self._show_entry(self._selected)
        if not entry.get("details_loaded"):
            self._load_details()
        else:
            self._request_gallery()

    def _load_details(self) -> None:
        if self._selected is None:
            return
        entry_id = self._selected["id"]
        self._details_seq += 1
        seq = self._details_seq
        self._details_failed = False
        self.retry_button.hide()
        self.detail_state.setText(self.tr_("catalog.details.loading"))
        self.mirror_combo.clear()
        self._sync_detail_actions()

        def current() -> bool:
            return seq == self._details_seq and (self._selected or {}).get("id") == entry_id

        def done(entry: dict) -> None:
            entry = dict(entry or {})
            self._store_entry(entry)
            if current():
                stored = self._result_item(entry_id)
                if stored is not None:
                    entry = dict(stored.data(ROW_ROLE))
                self._selected = entry
                self._show_entry(entry)
                self._request_gallery()

        def failed(message: str) -> None:
            if not current():
                return
            self._details_failed = True
            self.detail_state.setText("")
            self.retry_button.show()
            self._show_message(self.tr_("catalog.details.error", message=message), error=True)

        self._start("details", lambda _p, cancel: self.catalog.details(entry_id, cancel=cancel), done, failed,
                    meta={"entry_id": entry_id})

    def _show_entry(self, entry: dict | None) -> None:
        tr = self.tr_
        selected_url = (self._selected_link() or {}).get("url")
        self.mirror_combo.blockSignals(True)
        self.mirror_combo.clear()
        if entry is None:
            self.title_label.set_full_text(tr("catalog.pick"))
            self.source_label.setText("")
            self.detail_state.setText("")
            self.detail_state.hide()
            self.description.set_full_text("")
        else:
            self.title_label.set_full_text(entry.get("title") or entry.get("url", ""))
            self.source_label.setText(entry.get("url", ""))
            verified = entry.get("title_verified")
            self.source_label.setToolTip(entry.get("url", "") if verified
                                         else tr("tip.unverified"))
            self.description.set_full_text(str(entry.get("description") or ""))
            self.detail_state.show()
            links = list(entry.get("links") or [])
            for link in links:
                key = "catalog.mirror.auto" if link.get("automatic") else "catalog.mirror.manual"
                self.mirror_combo.addItem(
                    tr(key, label=link.get("label") or link.get("host", ""),
                       host=link.get("host", "")), dict(link))
            preferred = next((index for index, link in enumerate(links)
                              if link.get("url") == selected_url), None)
            if preferred is None:
                preferred = next((index for index, link in enumerate(links)
                                  if link.get("automatic")), 0)
            self.mirror_combo.setCurrentIndex(preferred)
            if entry.get("details_loaded"):
                state = tr("catalog.verified") if links else tr("catalog.no_links")
            else:
                state = tr("catalog.unverified")
            self.detail_state.setText(state)
        self.mirror_combo.blockSignals(False)
        self.mirror_combo.setEnabled(self.mirror_combo.count() > 0)
        self._sync_hero_art(entry)
        self._sync_detail_actions()

    def _selected_link(self) -> dict | None:
        data = self.mirror_combo.currentData()
        return data if isinstance(data, dict) and data.get("url") else None

    def _download_running(self, entry_id: str, url: str) -> bool:
        return any(op.meta.get("entry_id") == entry_id and op.meta.get("link_url") == url
                   for _token, op in self._active("download"))

    def _sync_detail_actions(self, *_args: object) -> None:
        link = self._selected_link()
        entry_id = (self._selected or {}).get("id", "")
        automatic = bool(link and link.get("automatic"))
        self.download_button.setEnabled(
            automatic and not self._halted
            and not self._download_running(entry_id, (link or {}).get("url", "")))
        self.open_link_button.setEnabled(bool(link) and not automatic)
        self.retry_button.setEnabled(not self._halted)

    def open_selected_link(self) -> None:
        """Open a manual mirror in the user's browser, only on this explicit click."""
        link = self._selected_link()
        if link is None or link.get("automatic"):
            return
        url = QUrl(link["url"])
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    # --- artwork ------------------------------------------------------------------------

    def _result_item(self, entry_id: str) -> QListWidgetItem | None:
        for row in range(self.result_list.count()):
            item = self.result_list.item(row)
            if (item.data(ROW_ROLE) or {}).get("id") == entry_id:
                return item
        return None

    def _reset_art(self) -> None:
        """A new listing: forget the old batch and stop its now-obsolete image work."""
        self._art_gen += 1
        self._art_queue.clear()
        self._art_tried.clear()
        for _token, op in self._active("art"):
            op.cancelling = True
            op.thread.cancel.set()

    def _art_running(self) -> int:
        # Counts threads until they have really finished, cancelled ones included.
        return sum(1 for op in self._ops.values() if op.kind in ART_KINDS)

    def _visible_items(self) -> list[QListWidgetItem]:
        listing = self.result_list
        if not listing.isVisible():
            return []
        view = listing.viewport().rect()
        return [listing.item(row) for row in range(listing.count())
                if not listing.item(row).isHidden()
                and listing.visualItemRect(listing.item(row)).intersects(view)]

    def _schedule_art(self) -> None:
        """Queue art for the cards on screen now: one bounded batch, never the whole index."""
        if self._halted:
            return
        loading = {op.meta.get("entry_id") for _token, op in self._active("art")}
        wanted: list[str] = []
        for item in self._visible_items():
            entry = item.data(ROW_ROLE) or {}
            entry_id = entry.get("id")
            if (not entry_id or entry_id in self._art_tried or entry_id in loading
                    or item.data(cards.SOURCE_ROLE)):
                continue
            if self._art_capable or entry.get("cover_path"):
                wanted.append(entry_id)
        self._art_queue = wanted[:max(0, ART_BATCH - len(loading))]
        self.art_peak = max(self.art_peak, len(self._art_queue) + len(loading))
        self._pump_art()

    def _pump_art(self) -> None:
        if self._halted:
            return
        while self._art_running() < ART_PARALLEL:
            if self._gallery_wanted is not None:
                if not self._start_gallery():
                    return
                continue
            if not self._art_queue:
                if self._art_running() == 0 and self._visible_items():
                    self._art_timer.start()  # cards still on screen without art: next batch
                return
            entry_id = self._art_queue.pop(0)
            if self._result_item(entry_id) is None:
                continue
            self._art_tried.add(entry_id)
            if not self._start_card_art(entry_id):
                return

    def _start_card_art(self, entry_id: str) -> bool:
        item = self._result_item(entry_id)
        entry = dict(item.data(ROW_ROLE) or {}) if item is not None else {}
        generation = self._art_gen
        fetch = self._art_capable and not entry.get("cover_path")

        def work(_progress: Callable[[dict], None], cancel: threading.Event) -> tuple:
            found = dict(self.catalog.artwork(entry_id, cancel=cancel) or {}) if fetch else entry
            if cancel.is_set():
                return found, None
            return found, fit_image(str(found.get("cover_path") or ""), cards.ART_W, cards.ART_H)

        def done(result: tuple) -> None:
            found, image = result
            if generation != self._art_gen:
                return  # the listing changed while this image was loading
            target = self._result_item(entry_id)
            if target is None:
                return
            stored = dict(target.data(ROW_ROLE) or {})
            stored.update({key: found[key] for key in MEDIA_KEYS if found.get(key)})
            target.setData(ROW_ROLE, stored)
            if image is not None:
                target.setData(cards.ART_ROLE, QPixmap.fromImage(image))
                target.setData(cards.SOURCE_ROLE, str(found.get("cover_path") or ""))
            if (self._selected or {}).get("id") == entry_id:
                for key in MEDIA_KEYS:
                    if stored.get(key) and not self._selected.get(key):
                        self._selected[key] = stored[key]
                if image is not None and not self._hero_source:
                    self._hero_cover = image
                    self._hero_source = str(found.get("cover_path") or "")
                    self._render_hero()

        return self._start("art", work, done, lambda _message: None,
                           meta={"entry_id": entry_id}) is not None

    def _request_gallery(self) -> None:
        """The selected entry's cover and screenshots, on demand; older requests go stale."""
        entry = self._selected
        self._gallery_seq += 1
        for _token, op in self._active("gallery"):
            op.cancelling = True
            op.thread.cancel.set()
        self._gallery_wanted = None
        if entry is None or self._halted:
            return
        if not (self._art_capable or entry.get("cover_path") or entry.get("screenshot_paths")):
            return
        self._gallery_wanted = entry.get("id")
        self._pump_art()

    def _start_gallery(self) -> bool:
        entry_id = self._gallery_wanted
        self._gallery_wanted = None
        entry = dict(self._selected or {})
        if not entry_id or entry.get("id") != entry_id:
            return True
        seq = self._gallery_seq
        fetch = self._art_capable and not (entry.get("cover_path")
                                           and entry.get("screenshot_paths"))
        cover_size, shot_size = HERO_COVER, SHOT_SIZE

        def work(_progress: Callable[[dict], None], cancel: threading.Event) -> tuple:
            found = (dict(self.catalog.artwork(entry_id, screenshots=True, cancel=cancel) or {})
                     if fetch else entry)
            if cancel.is_set():
                return found, None, []
            cover = fit_image(str(found.get("cover_path") or ""), cover_size.width(),
                              cover_size.height())
            shots = []
            for path in list(found.get("screenshot_paths") or [])[:SHOTS]:
                image = fit_image(str(path), shot_size.width(), shot_size.height())
                if image is not None:
                    shots.append((str(path), image))
            return found, cover, shots

        def current() -> bool:
            return seq == self._gallery_seq and (self._selected or {}).get("id") == entry_id

        def done(result: tuple) -> None:
            found, cover, shots = result
            if not current():
                return  # another entry is selected now; never show this one's pictures
            media = {key: found[key] for key in MEDIA_KEYS if found.get(key)}
            self._selected.update(media)
            target = self._result_item(entry_id)
            if target is not None:
                stored = dict(target.data(ROW_ROLE) or {})
                stored.update(media)
                target.setData(ROW_ROLE, stored)
                if cover is not None and not target.data(cards.SOURCE_ROLE):
                    target.setData(cards.ART_ROLE, QPixmap.fromImage(cover).scaled(
                        cards.ART_W, cards.ART_H, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation))
                    target.setData(cards.SOURCE_ROLE, str(found.get("cover_path") or ""))
            if cover is not None:
                self._hero_cover = cover
                self._hero_source = str(found.get("cover_path") or "")
            self._hero_shots = shots
            if media.get("description"):
                self.description.set_full_text(str(media["description"]))
            self._render_hero()

        return self._start("gallery", work, done, lambda _message: None,
                           meta={"entry_id": entry_id}) is not None

    def _sync_hero_art(self, entry: dict | None) -> None:
        """A new selection starts from its card's art (or a monogram), never the previous one."""
        entry_id = (entry or {}).get("id")
        if entry_id == self._hero_id and entry is not None:
            return
        self._hero_id = entry_id
        self._hero_cover = None
        self._hero_source = ""
        self._hero_shots = []
        item = self._result_item(entry_id) if entry_id else None
        if item is not None and item.data(cards.SOURCE_ROLE):
            pixmap = item.data(cards.ART_ROLE)
            if isinstance(pixmap, QPixmap) and not pixmap.isNull():
                self._hero_cover = pixmap.toImage()
                self._hero_source = str(item.data(cards.SOURCE_ROLE))
        self._render_hero()

    def _fit_hero(self) -> None:
        width = self.detail_panel.width()
        if width <= 0:
            return
        cover_w = max(280, min(480, round(width * 0.34)))
        size = QSize(cover_w, round(cover_w * 9 / 16))
        shot_w = (cover_w - 8 * (SHOTS - 1)) // SHOTS
        shot = QSize(shot_w, round(shot_w * 9 / 16))
        changed = self.cover_label.size() != size
        if changed:
            self.cover_label.setFixedSize(size)
            for label_ in self.shot_labels:
                label_.setFixedSize(shot)
            self._render_hero()

    def _render_hero(self) -> None:
        tr = self.tr_
        entry = self._selected or {}
        title = entry.get("title") or entry.get("url") or ""
        size = self.cover_label.size()
        if self._hero_cover is not None:
            pixmap = QPixmap.fromImage(self._hero_cover).scaled(
                size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            self.cover_label.setAccessibleName(tr("catalog.cover.name", title=title))
        else:
            pixmap = art.monogram(title or "?", size.width(), size.height())
            self.cover_label.setAccessibleName(tr("catalog.cover.none"))
        self.cover_label.setPixmap(pixmap)
        self.cover_label.setProperty("coverSource", self._hero_source)
        for number, shot_label in enumerate(self.shot_labels):
            if number < len(self._hero_shots):
                path, image = self._hero_shots[number]
                shot_label.setPixmap(QPixmap.fromImage(image).scaled(
                    shot_label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
                shot_label.setProperty("imageSource", path)
                shot_label.setAccessibleName(tr("catalog.shot.name", number=number + 1,
                                                title=title))
                shot_label.show()
            else:
                shot_label.clear()
                shot_label.setProperty("imageSource", "")
                shot_label.hide()

    # --- downloads ---------------------------------------------------------------------

    def download_selected(self) -> None:
        entry, link = self._selected, self._selected_link()
        if entry is None or link is None or not link.get("automatic"):
            return
        entry_id, url = entry["id"], link["url"]
        if self._download_running(entry_id, url):
            return
        tr = self.tr_

        def work(progress: Callable[[dict], None], cancel: threading.Event) -> dict:
            return self.catalog.download(entry_id, url, progress=progress, cancel=cancel)

        def done(job: dict) -> None:
            job = dict(job or {})
            if job.get("status") == "failed":
                self._show_message(tr("catalog.error", message=job.get("error", "")),
                                   error=True)
            if job.get("id"):
                self._select_key = f"job:{job['id']}"
                self._merge_job(job)
            self._load_jobs()

        def failed(message: str) -> None:
            self._show_message(tr("catalog.error", message=message), error=True)
            self._load_jobs()

        token = self._start("download", work, done, failed,
                            on_progress=lambda _p: self._refresh_jobs_view(),
                            meta={"entry_id": entry_id, "link_url": url,
                                  "title": entry.get("title", "")})
        if token is not None:
            self._select_key = f"op:{token}"
        self._sync_all()

    def _load_jobs(self) -> None:
        def done(jobs: list) -> None:
            self._jobs = [dict(job) for job in jobs or []]
            self._refresh_jobs_view()

        def failed(message: str) -> None:
            self._show_message(self.tr_("catalog.error", message=message), error=True)

        self._start("jobs", lambda _p, _c: self.catalog.list_jobs(), done, failed)

    def _merge_job(self, job: dict) -> None:
        for index, known in enumerate(self._jobs):
            if known.get("id") == job.get("id"):
                self._jobs[index] = job
                break
        else:
            self._jobs.insert(0, job)
        self._refresh_jobs_view()

    def _job_op(self, job_id: str) -> int | None:
        for token, op in self._ops.items():
            if (not op.settled and op.kind in ("extract", "register")
                    and op.meta.get("job_id") == job_id):
                return token
        return None

    def _job_rows(self) -> list[dict]:
        rows: list[dict] = []
        downloads = self._active("download")
        for token, _op in downloads:
            rows.append({"key": f"op:{token}", "op": token, "job": None})
        for job in self._jobs:
            if job.get("status") == "downloading" and any(
                    op.meta.get("entry_id") == job.get("entry_id")
                    and op.meta.get("link_url") == job.get("mirror_url")
                    for _token, op in downloads):
                continue  # the live row above already shows this transfer
            rows.append({"key": f"job:{job.get('id')}", "op": self._job_op(job.get("id", "")),
                         "job": job})
        return rows

    def _bytes_text(self, done: int | None, total: int | None) -> str:
        if total:
            return self.tr_("downloads.bytes", done=self.tr_.size(done or 0),
                            total=self.tr_.size(total))
        return self.tr_.size(done or 0)

    def _row_text(self, row: dict) -> tuple[str, str]:
        tr = self.tr_
        op = self._ops.get(row["op"]) if row["op"] is not None else None
        job = row["job"]
        if job is None:
            assert op is not None
            title = op.meta.get("title", "")
            progress = op.progress
            if op.cancelling:
                state = tr("job.cancelling")
            elif progress:
                state = (f"{tr('job.downloading')} · "
                         f"{self._bytes_text(progress.get('done'), progress.get('total'))}")
            else:
                state = tr("job.starting")
            return f"{title}\n{state}", op.meta.get("link_url", "")
        title = job.get("title") or job.get("source_url", "")
        status = job.get("status", "")
        if op is not None and op.kind == "extract":
            state = tr("job.cancelling") if op.cancelling else tr("job.extracting")
            progress = op.progress or {}
            if progress.get("total"):
                state += f" · {progress.get('done', 0)}/{progress['total']}"
        elif status in ("downloading", "downloaded", "extracting", "ready", "registered",
                        "failed", "cancelled"):
            state = tr(f"job.{status}")
        else:
            state = status
        if status in ("downloaded", "ready", "registered", "cancelled", "downloading"):
            state += f" · {self._bytes_text(job.get('bytes_done'), job.get('bytes_total'))}"
        error = str(job.get("error") or "")
        if status == "failed" and error:
            state += f" · {error[:70]}"
        tip = "\n".join(part for part in (job.get("mirror_url", ""), error,
                                          f"SHA256 {job['sha256']}" if job.get("sha256") else "")
                        if part)
        return f"{title}\n{state}", tip

    def _row_meta(self, row: dict) -> tuple[str, float | None]:
        """The row's state key and its real progress fraction (None when no total is known)."""
        op = self._ops.get(row["op"]) if row["op"] is not None else None
        job = row["job"]

        def fraction(done: object, total: object) -> float | None:
            if isinstance(total, (int, float)) and total > 0:
                return max(0.0, min(1.0, float(done or 0) / float(total)))
            return None

        if job is None:
            assert op is not None
            progress = op.progress or {}
            state = "cancelling" if op.cancelling else (
                "downloading" if progress else "starting")
            return state, fraction(progress.get("done"), progress.get("total"))
        if op is not None and op.kind == "extract":
            progress = op.progress or {}
            return ("cancelling" if op.cancelling else "extracting",
                    fraction(progress.get("done"), progress.get("total")))
        status = str(job.get("status") or "")
        if status == "failed":
            return status, None
        return status, fraction(job.get("bytes_done"), job.get("bytes_total"))

    def _sync_activity(self) -> None:
        busy = [(token, op) for token, op in self._ops.items()
                if not op.settled and op.kind in ("download", "extract", "register")]
        count = len(busy)
        if count != self._activity:
            self._activity = count
            self.activity_changed.emit(count)
        transfers = [(token, op) for token, op in busy if op.kind in ("download", "extract")]
        if not transfers:
            self.downloads_bar.hide()
            return
        rows = {row["op"]: row for row in self._job_rows() if row["op"] is not None}
        token, op = transfers[0]
        row = rows.get(token)
        text = self._row_text(row)[0].replace("\n", " · ") if row else op.meta.get("title", "")
        if len(transfers) > 1:
            text = self.tr_("downloads.bar.more", title=text, more=len(transfers) - 1)
        self.bar_label.setText(text)
        self.bar_label.setAccessibleName(text)
        fraction = self._row_meta(row)[1] if row else None
        if fraction is None:
            self.bar_progress.setRange(0, 0)
        else:
            self.bar_progress.setRange(0, 1000)
            self.bar_progress.setValue(round(fraction * 1000))
        self.downloads_bar.show()

    def _refresh_jobs_view(self) -> None:
        listing = self.job_list
        current = listing.currentItem()
        key = self._select_key or (current.data(ROW_ROLE) if current is not None else None)
        self._select_key = None
        listing.blockSignals(True)
        listing.clear()
        target = None
        for row in self._job_rows():
            text, tip = self._row_text(row)
            state, fraction = self._row_meta(row)
            item = QListWidgetItem(text)
            item.setData(ROW_ROLE, row["key"])
            item.setData(JOB_STATE_ROLE, state)
            item.setData(JOB_FRACTION_ROLE, fraction)
            item.setToolTip(tip)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, text.replace("\n", ", "))
            listing.addItem(item)
            if row["key"] == key:
                target = item
        if target is not None:
            listing.setCurrentItem(target)
        listing.blockSignals(False)
        self.jobs_empty.setVisible(listing.count() == 0)
        count = listing.count()
        self.jobs_count.setText(self.tr_("downloads.count.one" if count == 1
                                         else "downloads.count.many", count=count))
        self._sync_job_actions()
        self._sync_activity()

    def _current_row(self) -> dict | None:
        item = self.job_list.currentItem()
        if item is None:
            return None
        key = item.data(ROW_ROLE)
        return next((row for row in self._job_rows() if row["key"] == key), None)

    def _fill_exes(self, job: dict | None) -> None:
        exes = list(job.get("executables") or []) if job else []
        usable = bool(job) and job.get("status") in ("ready", "registered") and bool(exes)
        signature = (job.get("id"), tuple(exes)) if usable and job else None
        if signature == self._exe_fill:
            return
        self._exe_fill = signature
        self.exe_combo.blockSignals(True)
        self.exe_combo.clear()
        if usable and job:
            base = job.get("extracted_dir") or ""
            for exe in exes:
                try:
                    shown = str(PurePath(exe).relative_to(base)) if base else exe
                except ValueError:
                    shown = exe
                self.exe_combo.addItem(shown, exe)
                self.exe_combo.setItemData(self.exe_combo.count() - 1, exe,
                                           Qt.ItemDataRole.ToolTipRole)
        self.exe_combo.blockSignals(False)

    def _sync_job_actions(self, *_args: object) -> None:
        row = self._current_row()
        job = row["job"] if row else None
        op = self._ops.get(row["op"]) if row and row["op"] is not None else None
        if row is None:
            self.job_title.set_full_text(self.tr_("downloads.pick"))
            self.job_state.setText("")
        else:
            title, _, state = self._row_text(row)[0].partition("\n")
            self.job_title.set_full_text(title)
            self.job_state.setText(state)
        self._fill_exes(job)
        cancellable = (op is not None and not op.settled and not op.cancelling
                       and op.kind in ("download", "extract"))
        self.cancel_button.setEnabled(cancellable)
        free = op is None and not self._halted
        status = (job or {}).get("status")
        self.extract_button.setEnabled(free and _extractable(job))
        has_exes = self.exe_combo.count() > 0
        self.exe_combo.setVisible(has_exes)
        self.exe_combo.setEnabled(has_exes and free)
        exe = self.exe_combo.currentData() if has_exes else None
        self.installer_notice.setVisible(
            bool(exe) and bool(INSTALLER_NAME.search(PurePath(str(exe)).name)))
        self.register_button.setEnabled(
            free and status in ("ready", "registered") and bool(exe))
        self._sync_progress()

    def cancel_selected_job(self) -> None:
        row = self._current_row()
        if row is None or row["op"] is None:
            return
        op = self._ops.get(row["op"])
        if op is None or op.settled:
            return
        op.cancelling = True
        op.thread.cancel.set()
        self._refresh_jobs_view()

    def extract_selected_job(self) -> None:
        row = self._current_row()
        job = row["job"] if row else None
        if not _extractable(job) or row["op"] is not None:
            return
        job_id = job["id"]

        def work(progress: Callable[[dict], None], cancel: threading.Event) -> dict:
            return self.catalog.extract(job_id, progress=progress, cancel=cancel)

        def done(result: dict) -> None:
            result = dict(result or {})
            if result.get("status") == "failed":
                self._show_message(self.tr_("catalog.error", message=result.get("error", "")),
                                   error=True)
            self._select_key = f"job:{job_id}"
            self._merge_job(result)

        def failed(message: str) -> None:
            self._show_message(self.tr_("catalog.error", message=message), error=True)
            self._select_key = f"job:{job_id}"
            self._load_jobs()

        self._start("extract", work, done, failed,
                    on_progress=lambda _p: self._refresh_jobs_view(), meta={"job_id": job_id})
        self._refresh_jobs_view()

    def register_selected_job(self) -> None:
        row = self._current_row()
        job = row["job"] if row else None
        exe = self.exe_combo.currentData()
        if job is None or not exe or row["op"] is not None:
            return
        job_id = job["id"]

        def done(game: dict) -> None:
            game = dict(game or {})
            self._show_message(self.tr_("downloads.added", name=game.get("name", "")))
            self._select_key = f"job:{job_id}"
            self._load_jobs()
            if game.get("id"):
                self.game_added.emit(str(game["id"]))

        def failed(message: str) -> None:
            self._show_message(self.tr_("catalog.error", message=message), error=True)

        self._start("register",
                    lambda _p, _c: self.catalog.register(job_id, exe, self.library),
                    done, failed, meta={"job_id": job_id})
        self._refresh_jobs_view()

    # --- messages ----------------------------------------------------------------------

    def _show_message(self, text: str, *, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("tone", "error" if error else "")
        self.message.setAccessibleName(text)
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.show()
