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

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import styles
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.dialogs import button, label

SOURCE_URL = "https://repack-games.com/"
SOURCE_HOST = urlparse(SOURCE_URL).hostname or SOURCE_URL
PAGE_SIZE = 80
SEARCH_DELAY_MS = 250
ROW_ROLE = Qt.ItemDataRole.UserRole
INSTALLER_NAME = re.compile(r"(setup|install)", re.IGNORECASE)

Work = Callable[[Callable[[dict], None], threading.Event], Any]


def _extractable(job: dict | None) -> bool:
    """Downloaded, or a cancelled/failed extraction whose archive was kept (backend still checks)."""
    job = job or {}
    status = job.get("status")
    return status == "downloaded" or (status in ("cancelled", "failed") and bool(job.get("archive_path")))


CATALOG_STYLE = f"""
QListWidget#catalogResultList, QListWidget#downloadJobList {{
    background: {styles.SURFACE}; border: 1px solid {styles.LINE}; border-radius: 10px;
    padding: 4px; outline: none;
}}
QListWidget#catalogResultList::item, QListWidget#downloadJobList::item {{
    border-radius: 6px; padding: 6px 8px; margin: 1px 0; color: {styles.TEXT};
}}
QListWidget#catalogResultList::item:hover, QListWidget#downloadJobList::item:hover {{
    background: {styles.RAISED};
}}
QListWidget#catalogResultList::item:selected, QListWidget#downloadJobList::item:selected {{
    background: {styles.RAISED}; color: {styles.TEXT}; border-left: 3px solid {styles.GOLD};
}}
QListWidget#catalogResultList:focus, QListWidget#downloadJobList:focus {{
    border: 2px solid {styles.GOLD};
}}
QProgressBar#catalogProgressBar {{
    background: {styles.RAISED}; border: none; border-radius: 3px;
}}
QProgressBar#catalogProgressBar::chunk {{ background: {styles.GOLD}; border-radius: 3px; }}
"""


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
        tr = self.tr_
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.status_label = label("", "secondary", wrap=False)
        self.status_label.setObjectName("catalogStatusLabel")
        self.scan_button = button(tr("catalog.scan"), "catalogScanButton", tip=tr("tip.scan"))
        self.scan_button.clicked.connect(self._on_scan_clicked)
        head.addWidget(self.status_label, 1)
        head.addWidget(self.scan_button)
        column.addLayout(head)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("catalogProgressBar")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.hide()
        column.addWidget(self.progress_bar)

        self.message = label("", "message", selectable=True)
        self.message.setObjectName("catalogMessage")
        self.message.hide()
        column.addWidget(self.message)

        body = QHBoxLayout()
        body.setSpacing(16)
        column.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("catalogSearchInput")
        self.search_input.setPlaceholderText(tr("catalog.search"))
        self.search_input.setAccessibleName(tr("catalog.search.name"))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumHeight(styles.CONTROL_H)
        self.search_input.textChanged.connect(self._on_query_changed)
        self.result_list = QListWidget()
        self.result_list.setObjectName("catalogResultList")
        self.result_list.setAccessibleName(tr("catalog.list.name"))
        self.result_list.setWordWrap(True)
        self.result_list.setMinimumWidth(320)
        self.result_list.currentItemChanged.connect(self._on_result_changed)
        self.empty_label = label("", "secondary")
        self.empty_label.setObjectName("catalogEmptyLabel")
        self.empty_label.hide()
        self.more_button = button(tr("catalog.more"), "catalogMoreButton", role="quiet")
        self.more_button.clicked.connect(lambda: self._run_search(append=True))
        self.more_button.hide()
        left.addWidget(self.search_input)
        left.addWidget(self.empty_label)
        left.addWidget(self.result_list, 1)
        left.addWidget(self.more_button)
        body.addLayout(left, 2)

        right = QVBoxLayout()
        right.setSpacing(16)
        body.addLayout(right, 3)
        right.addWidget(self._build_detail())
        right.addWidget(self._build_downloads(), 1)

    def _build_detail(self) -> QFrame:
        tr = self.tr_
        panel = QFrame()
        panel.setObjectName("catalogDetail")
        panel.setProperty("role", "panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        self.title_label = label("", "title")
        self.title_label.setObjectName("catalogTitleLabel")
        self.source_label = label("", "secondary", selectable=True)
        self.source_label.setObjectName("catalogSourceLabel")
        self.detail_state = label("", "secondary")
        self.detail_state.setObjectName("catalogDetailState")
        self.mirror_combo = QComboBox()
        self.mirror_combo.setObjectName("catalogMirrorCombo")
        self.mirror_combo.setAccessibleName(tr("catalog.mirror.name"))
        self.mirror_combo.setMinimumHeight(styles.CONTROL_H)
        self.mirror_combo.currentIndexChanged.connect(self._sync_detail_actions)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.download_button = button(tr("catalog.download"), "catalogDownloadButton",
                                      role="primary", tip=tr("tip.download"))
        self.download_button.clicked.connect(self.download_selected)
        self.open_link_button = button(tr("catalog.open_link"), "catalogOpenLinkButton",
                                       tip=tr("tip.open_link"), height=styles.PRIMARY_H)
        self.open_link_button.clicked.connect(self.open_selected_link)
        self.retry_button = button(tr("catalog.retry"), "catalogRetryButton", role="quiet")
        self.retry_button.clicked.connect(self._load_details)
        self.retry_button.hide()
        actions.addWidget(self.download_button)
        actions.addWidget(self.open_link_button)
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        for widget in (self.title_label, self.source_label, self.detail_state,
                       self.mirror_combo):
            box.addWidget(widget)
        box.addLayout(actions)
        return panel

    def _build_downloads(self) -> QFrame:
        tr = self.tr_
        panel = QFrame()
        panel.setObjectName("downloadsPanel")
        panel.setProperty("role", "panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        box.addWidget(label(tr("downloads.title"), "section", wrap=False))
        self.job_list = QListWidget()
        self.job_list.setObjectName("downloadJobList")
        self.job_list.setAccessibleName(tr("downloads.list.name"))
        self.job_list.setWordWrap(True)
        self.job_list.currentItemChanged.connect(self._sync_job_actions)
        self.jobs_empty = label(tr("downloads.empty"), "secondary")
        self.jobs_empty.setObjectName("downloadEmptyLabel")
        self.exe_combo = QComboBox()
        self.exe_combo.setObjectName("downloadExeCombo")
        self.exe_combo.setAccessibleName(tr("downloads.exe.name"))
        self.exe_combo.setMinimumHeight(styles.CONTROL_H)
        self.exe_combo.currentIndexChanged.connect(self._sync_job_actions)
        self.installer_notice = label(tr("downloads.installer"), "secondary")
        self.installer_notice.setObjectName("downloadInstallerNotice")
        self.installer_notice.setToolTip(tr("tip.installer"))
        self.installer_notice.hide()
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.cancel_button = button(tr("downloads.cancel"), "downloadCancelButton",
                                    tip=tr("tip.cancel"))
        self.cancel_button.clicked.connect(self.cancel_selected_job)
        self.extract_button = button(tr("downloads.extract"), "downloadExtractButton",
                                     tip=tr("tip.extract"))
        self.extract_button.clicked.connect(self.extract_selected_job)
        self.register_button = button(tr("downloads.register"), "downloadRegisterButton",
                                      role="primary", tip=tr("tip.register"))
        self.register_button.clicked.connect(self.register_selected_job)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.extract_button)
        actions.addStretch(1)
        actions.addWidget(self.register_button)
        box.addWidget(self.jobs_empty)
        box.addWidget(self.job_list, 1)
        box.addWidget(self.exe_combo)
        box.addWidget(self.installer_notice)
        box.addLayout(actions)
        return panel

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
            self._show_message(self.tr_("catalog.error", message=str(exc)), error=True)
        self._sync_all()

    @Slot(int, str)
    def _on_failed(self, token: int, message: str) -> None:
        op = self._ops.get(token)
        if op is None:
            return
        op.settled = True
        op.on_error(message)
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

    def _make_result(self, entry: dict) -> QListWidgetItem:
        item = QListWidgetItem(self._entry_text(entry))
        item.setData(ROW_ROLE, dict(entry))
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

    def _store_entry(self, entry: dict) -> None:
        for row in range(self.result_list.count()):
            item = self.result_list.item(row)
            if item.data(ROW_ROLE).get("id") == entry.get("id"):
                fresh = self._make_result(entry)
                item.setText(fresh.text())
                item.setToolTip(fresh.toolTip())
                item.setData(ROW_ROLE, dict(entry))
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
                self._selected = entry
                self._show_entry(entry)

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
        self.mirror_combo.blockSignals(True)
        self.mirror_combo.clear()
        if entry is None:
            self.title_label.setText(tr("catalog.pick"))
            self.source_label.setText("")
            self.detail_state.setText("")
        else:
            self.title_label.setText(entry.get("title") or entry.get("url", ""))
            self.source_label.setText(entry.get("url", ""))
            verified = entry.get("title_verified")
            self.title_label.setToolTip("" if verified else tr("tip.unverified"))
            links = list(entry.get("links") or [])
            for link in links:
                key = "catalog.mirror.auto" if link.get("automatic") else "catalog.mirror.manual"
                self.mirror_combo.addItem(
                    tr(key, label=link.get("label") or link.get("host", ""),
                       host=link.get("host", "")), dict(link))
            if entry.get("details_loaded"):
                state = tr("catalog.verified") if links else tr("catalog.no_links")
            else:
                state = tr("catalog.unverified")
            self.detail_state.setText(state)
        self.mirror_combo.blockSignals(False)
        self.mirror_combo.setEnabled(self.mirror_combo.count() > 0)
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
            item = QListWidgetItem(text)
            item.setData(ROW_ROLE, row["key"])
            item.setToolTip(tip)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, text.replace("\n", ", "))
            listing.addItem(item)
            if row["key"] == key:
                target = item
        if target is not None:
            listing.setCurrentItem(target)
        listing.blockSignals(False)
        self.jobs_empty.setVisible(listing.count() == 0)
        self._sync_job_actions()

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
