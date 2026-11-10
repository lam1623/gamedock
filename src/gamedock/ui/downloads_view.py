"""Descargas: installs from the pipeline, running and waiting on top, history below.

Each row shows a small cover, the title and release, the stage in words with sizes, speed and time
left, a thin progress bar with the gradient fill and the one action that fits: Cancelar while it
runs, "Continuar: <stage>" in steps mode, Elegir ejecutable for an ambiguous executable, a hint
while an installer window waits for the user, Reintentar (plus the record's own action such as
Reparar) after a failure, Jugar when ready. Every pipeline call runs on a private pool with a
cancel event per install; snapshots arrive through a queued signal.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import fonts, images
from gamedock.ui import tokens as t
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.widgets import CoverLabel, ElideLabel, StatusDot, icon_button, push
from gamedock.ui.workers import UNSUPPORTED, TaskRunner, guarded, supports

ENDED = ("ready", "failed", "cancelled")
READY_WORDS = ("resolving", "downloading", "extracting", "installing", "detecting", "registering",
               "preparing", "shortcut")
TRANSFER = ("downloading",)


class _Bridge(QObject):
    snapshot = Signal(str, object)  # token, Install dict


class ChoiceDialog(QDialog):
    """Lists the candidate executables with their reasons; ``chosen`` is the picked path."""

    def __init__(self, text: CatalogText, candidates: list[dict], parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setObjectName("choiceDialog")
        self.setWindowTitle(text("choice.title"))
        self.setAccessibleName(text("choice.title"))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(520)
        self.chosen = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 22, 24, 20)
        box.setSpacing(10)
        title = QLabel(text("choice.title"))
        title.setProperty("role", "title")
        box.addWidget(title)
        note = QLabel(text("choice.text"))
        note.setProperty("role", "secondary")
        box.addWidget(note)
        box.addSpacing(4)
        self._group = QButtonGroup(self)
        self.options: list[QRadioButton] = []
        for index, candidate in enumerate(candidates):
            card = QFrame()
            card.setProperty("role", "row")
            row = QVBoxLayout(card)
            row.setContentsMargins(14, 10, 14, 10)
            row.setSpacing(2)
            option = QRadioButton(str(candidate.get("path", "")))
            option.setObjectName(f"choiceOption{index}")
            option.setProperty("path", str(candidate.get("path", "")))
            option.setStyleSheet("background: transparent;")
            reason = QLabel(str(candidate.get("reason", "")))
            reason.setProperty("role", "muted")
            reason.setContentsMargins(26, 0, 0, 0)
            row.addWidget(option)
            row.addWidget(reason)
            self._group.addButton(option, index)
            self.options.append(option)
            box.addWidget(card)
        if self.options:
            self.options[0].setChecked(True)
        box.addSpacing(6)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = push(text("choice.cancel"), "choiceCancelButton")
        cancel.clicked.connect(self.reject)
        ok = push(text("choice.ok"), "choiceOkButton", role="primary", height=t.CONTROL_H + 4)
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        box.addLayout(buttons)
        self.finished.connect(lambda _r: self.setObjectName(""))

    def _accept(self) -> None:
        checked = self._group.checkedButton()
        self.chosen = str(checked.property("path")) if checked is not None else ""
        self.accept()


class InstallRow(QFrame):
    """One install: cover, title and release, the stage in words, progress, its action."""

    def __init__(self, view: DownloadsView, item: dict) -> None:
        super().__init__()
        self.view = view
        text = view.text
        self.install_id = item.get("id", "")
        self.setObjectName("installRow")
        self.setProperty("role", "row")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(16)
        self.cover = CoverLabel(view.images, "installCover")
        self.cover.setFixedSize(44, 66)
        row.addWidget(self.cover)
        middle = QVBoxLayout()
        middle.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = ElideLabel("")
        self.title.setObjectName("installTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.title.setFont(fonts.px_font(t.BODY_L_PX, QFont.Weight.DemiBold))
        self.label = QLabel("")
        self.label.setObjectName("installLabel")
        self.label.setProperty("role", "muted")
        top.addWidget(self.title, 0)
        top.addWidget(self.label, 0)
        top.addStretch(1)
        middle.addLayout(top)
        stage_row = QHBoxLayout()
        stage_row.setSpacing(6)
        self.dot = StatusDot()
        self.stage = ElideLabel("")
        self.stage.setObjectName("installStage")
        self.stage.setFont(fonts.numeric_font(t.SECONDARY_PX))
        stage_row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        stage_row.addWidget(self.stage, 1)
        middle.addLayout(stage_row)
        self.progress = QProgressBar()
        self.progress.setObjectName("installProgress")
        self.progress.setProperty("role", "thin")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(4)
        middle.addWidget(self.progress)
        row.addLayout(middle, 1)

        self.buttons: dict[str, QPushButton] = {}
        actions = QHBoxLayout()
        actions.setSpacing(8)
        specs = (
            ("cancel", "dl.cancel", "cancel", lambda: view.cancel(self.install_id)),
            ("continue", "dl.continue", "next", lambda: view.resume(self.install_id)),
            ("choose", "dl.choose", "", lambda: view.choose(self.install_id)),
            ("retry", "dl.retry", "retry", lambda: view.resume(self.install_id)),
            ("repair", "dl.repair", "repair", lambda: view.repair(self.install_id)),
            ("play", "dl.play", "play", lambda: view.play(self.install_id)),
        )
        for key, text_key, icon_name, slot in specs:
            name = f"install{key.capitalize()}Button"
            widget = push(text(text_key, stage="") if key == "continue" else text(text_key), name,
                          icon_name=icon_name, icon_color=t.TEXT_2 if key != "play" else t.TEXT,
                          height=t.CONTROL_H, filled_icon=key == "play")
            widget.clicked.connect(slot)
            widget.hide()
            self.buttons[key] = widget
            actions.addWidget(widget)
        self.dismiss = icon_button("close", "installDismissButton", text("dl.dismiss"))
        self.dismiss.clicked.connect(lambda: view.dismiss(self.install_id))
        self.dismiss.hide()
        actions.addWidget(self.dismiss)
        row.addLayout(actions)
        self.update_item(item)

    def update_item(self, item: dict) -> None:
        view, text = self.view, self.view.text
        self.install_id = item.get("id", self.install_id)
        self.setProperty("installId", self.install_id)
        self.setProperty("stage", item.get("stage", ""))
        title = item.get("title") or text("dl.local")
        self.title.setText(title)
        self.label.setText(item.get("label", ""))
        self.cover.set_cover(item.get("cover_path", ""), title)
        stage = item.get("stage", "queued")
        waiting = item.get("waiting_for", "")
        line, color = view.stage_line(item)
        self.stage.setText(line)
        self.stage.setStyleSheet(f"color: {t.FAIL};" if stage == "failed" else "")
        self.dot.set_color(color)
        progress = float(item.get("progress") or 0.0)
        ended = stage in ENDED
        self.progress.setVisible(not ended and stage not in ("waiting", "queued"))
        self.progress.setValue(int(max(0.0, min(1.0, progress)) * 1000))
        busy = view.is_running(self.install_id)
        show = {
            "cancel": busy or waiting == "installer_window" or (not ended and stage != "waiting"),
            "continue": (stage == "waiting" and waiting == "next_stage" and not busy
                         and waiting != "installer_window"),
            "choose": stage == "waiting" and waiting == "choice" and not busy,
            "retry": stage in ("failed", "cancelled") and not busy,
            "repair": stage == "failed" and item.get("action") == "repair_sandbox" and not busy,
            "play": stage == "ready" and bool(item.get("game_id")),
        }
        if show["continue"]:
            next_text = text(f"next.{item.get('next_stage', '')}") if item.get("next_stage") in (
                "resolving", "downloading", "extracting", "installing", "detecting",
                "registering", "preparing", "shortcut") else item.get("next_stage", "")
            label = text("dl.continue", stage=next_text)
            self.buttons["continue"].setText(label)
            self.buttons["continue"].setAccessibleName(label)
        for key, widget in self.buttons.items():
            widget.setVisible(show[key])
        self.buttons["repair"].setEnabled(not view.repairing)
        self.dismiss.setVisible(ended and not busy)
        self.setAccessibleName(f"{title}, {line}")


class DownloadsView(QWidget):
    """The Descargas page. ``installs`` is a callable returning the InstallService or None."""

    activity_changed = Signal(int)
    library_changed = Signal(str)
    play_requested = Signal(str)
    browse_requested = Signal()
    idle = Signal()

    def __init__(self, installs: Callable[[], Any], service: Any, cache: images.ImageCache,
                 language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("downloadsView")
        self.text = CatalogText(language)
        self.images = cache
        self.service = service
        self._installs_factory = installs
        self._items: dict[str, dict] = {}
        self._rows: dict[str, InstallRow] = {}
        self._events: dict[str, threading.Event] = {}  # token -> cancel event
        self._token_id: dict[str, str] = {}
        self._running: set[str] = set()  # install ids with a pipeline call in flight
        self._download_only: set[str] = set()
        self._dismissed: set[str] = set()
        self._pending = 0
        self._loaded = False
        self._closing = False
        self.repairing = False
        self._runner = TaskRunner(self, max_threads=6)
        self._runner.idle.connect(self.idle)
        self._bridge = _Bridge(self)
        self._bridge.snapshot.connect(self._on_snapshot)
        self._build()

    # --- building --------------------------------------------------------------------

    def _build(self) -> None:
        text = self.text
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("downloadsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setAccessibleName(text("dl.list.name"))
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.job_list = self.scroll
        body = QWidget()
        body.setProperty("role", "clear")
        column = QVBoxLayout(body)
        column.setContentsMargins(40, 4, 40, 24)
        column.setSpacing(10)
        self.notice = ElideLabel("")
        self.notice.setObjectName("downloadsNotice")
        self.notice.setProperty("role", "secondary")
        self.notice.hide()
        column.addWidget(self.notice)
        self.active_title = QLabel(text("dl.active"))
        self.active_title.setObjectName("downloadsActiveTitle")
        self.active_title.setProperty("role", "section")
        column.addWidget(self.active_title)
        self.active_box = QVBoxLayout()
        self.active_box.setSpacing(8)
        column.addLayout(self.active_box)
        column.addSpacing(14)
        self.history_title = QLabel(text("dl.history"))
        self.history_title.setObjectName("downloadsHistoryTitle")
        self.history_title.setProperty("role", "section")
        column.addWidget(self.history_title)
        self.history_box = QVBoxLayout()
        self.history_box.setSpacing(8)
        column.addLayout(self.history_box)

        self.empty = QWidget()
        self.empty.setObjectName("downloadsEmpty")
        empty_box = QVBoxLayout(self.empty)
        empty_box.setContentsMargins(0, 80, 0, 0)
        empty_box.setSpacing(8)
        empty_title = QLabel(text("dl.empty"))
        empty_title.setProperty("role", "title")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label = QLabel(text("dl.empty.hint"))
        self.empty_label.setObjectName("downloadsEmptyLabel")
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        browse = push(text("dl.browse"), "downloadsBrowseButton", icon_name="catalog",
                      icon_color=t.TEXT_2)
        browse.clicked.connect(self.browse_requested)
        empty_box.addWidget(empty_title)
        empty_box.addWidget(self.empty_label)
        empty_box.addSpacing(8)
        empty_box.addWidget(browse, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(self.empty)
        column.addStretch(1)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll)
        self._sync_sections()

    # --- service access --------------------------------------------------------------

    def installs(self) -> Any:
        try:
            svc = self._installs_factory()
        except Exception:  # noqa: BLE001 - installs stay hidden
            return None
        return svc if svc is not None and supports(svc, "start") else None

    def available(self) -> bool:
        return self.installs() is not None

    def load(self) -> None:
        """Read the persisted installs once (off the GUI thread)."""
        if self._loaded or self._closing:
            return
        svc = self.installs()
        self._loaded = True
        if svc is None or not supports(svc, "list"):
            return

        def done(items: object) -> None:
            if isinstance(items, list):
                for item in reversed(items):
                    if (isinstance(item, dict) and item.get("id") and item["id"] not in self._items
                            and item["id"] not in self._dismissed):
                        self._apply(item)

        self._runner.start("installs:list", guarded(svc.list), done, lambda _m: None)

    # --- actions ---------------------------------------------------------------------

    def start(self, key: str, entry_id: str, *, title: str = "", label: str = "",
              cover_path: str = "", link_url: str | None = None,
              update_game_id: str | None = None, download_only: bool = False,
              local_path: str = "", name: str | None = None) -> bool:
        svc = self.installs()
        if svc is None or self._closing:
            self.say(self.text("dl.unavailable"))
            return False
        self._pending += 1
        token = f"pending:{self._pending}"
        event = threading.Event()
        self._events[token] = event
        fallback = Path(local_path).stem if local_path else ""
        placeholder = {"id": token, "key": key, "entry_id": entry_id,
                       "title": title or name or fallback,
                       "label": label, "cover_path": cover_path, "mode": "auto", "stage": "queued",
                       "waiting_for": "", "next_stage": "", "progress": 0.0, "bytes_done": 0,
                       "bytes_total": None, "speed": 0.0, "eta_seconds": None, "message": "",
                       "error": "", "action": "", "candidates": [], "game_id": ""}
        self._running.add(token)
        self._apply(placeholder)
        bridge = self._bridge

        def progress(item: dict, tok: str = token) -> None:
            try:
                bridge.snapshot.emit(tok, dict(item))
            except RuntimeError:
                pass

        if local_path:
            def work() -> object:
                return svc.start_local(local_path, name=name, progress=progress, cancel=event)
        else:
            def work() -> object:
                return svc.start(key, entry_id, link_url=link_url, update_game_id=update_game_id,
                                 mode="steps" if download_only else None, progress=progress,
                                 cancel=event)

        if download_only:
            self._download_only.add(token)
        self._runner.start(f"install:{token}", guarded(work),
                           lambda result, tok=token: self._finished(tok, result),
                           lambda message, tok=token: self._failed(tok, message))
        self._emit_activity()
        return True

    def resume(self, install_id: str, choice: str | None = None) -> None:
        svc = self.installs()
        if svc is None or install_id in self._running or self._closing:
            return
        token = f"resume:{install_id}:{self._pending}"
        self._pending += 1
        event = threading.Event()
        self._events[token] = event
        self._token_id[token] = install_id
        self._running.add(install_id)
        bridge = self._bridge

        def progress(item: dict, tok: str = token) -> None:
            try:
                bridge.snapshot.emit(tok, dict(item))
            except RuntimeError:
                pass

        def work() -> object:
            return svc.resume(install_id, choice=choice, progress=progress, cancel=event)

        self._runner.start(f"install:{token}", guarded(work),
                           lambda result, tok=token: self._finished(tok, result),
                           lambda message, tok=token: self._failed(tok, message))
        if install_id in self._items:
            self._apply(self._items[install_id])
        self._emit_activity()

    def cancel(self, install_id: str) -> None:
        for token, event in self._events.items():
            if token == install_id or self._token_id.get(token) == install_id:
                event.set()

    def choose(self, install_id: str) -> None:
        item = self._items.get(install_id)
        if item is None:
            return
        dialog = ChoiceDialog(self.text, item.get("candidates") or [], self)

        def answered(result: int) -> None:
            if result == QDialog.DialogCode.Accepted and dialog.chosen:
                self.resume(install_id, choice=dialog.chosen)
            dialog.deleteLater()

        dialog.finished.connect(answered)
        dialog.open()

    def repair(self, install_id: str) -> None:
        if self.repairing or not supports(self.service, "repair_sandbox"):
            return
        self.repairing = True
        self._refresh_row(install_id)

        def done(result: object) -> None:
            self.repairing = False
            data = result if isinstance(result, dict) else {}
            if result is UNSUPPORTED:
                self.say(self.text("dl.unavailable"))
            elif data.get("ok"):
                self.say(self.text("dl.repaired"))
            else:
                self.say(self.text("dl.repair_failed", message=data.get("message", "")))
            self._refresh_row(install_id)

        def failed(message: str) -> None:
            self.repairing = False
            self.say(self.text("dl.repair_failed", message=message))
            self._refresh_row(install_id)

        self._runner.start("sandbox:repair", guarded(self.service.repair_sandbox), done, failed)

    def play(self, install_id: str) -> None:
        item = self._items.get(install_id) or {}
        if item.get("game_id"):
            self.play_requested.emit(item["game_id"])

    def dismiss(self, install_id: str) -> None:
        svc = self.installs()
        if svc is None or install_id in self._running:
            return

        self._dismissed.add(install_id)

        def done(_result: object) -> None:
            self._items.pop(install_id, None)
            row = self._rows.pop(install_id, None)
            if row is not None:
                row.setParent(None)
                row.deleteLater()
            self._sync_sections()

        self._runner.start(f"dismiss:{install_id}", guarded(lambda: svc.dismiss(install_id)),
                           done, lambda message: self.say(self.text("dl.error", message=message)))

    # --- snapshots -------------------------------------------------------------------

    def _on_snapshot(self, token: str, item: object) -> None:
        if not isinstance(item, dict) or not item.get("id"):
            return
        real = item["id"]
        if token.startswith("pending:") and token not in self._token_id:
            self._token_id[token] = real
            self._rekey(token, real)
            if token in self._download_only:
                self._download_only.add(real)
        self._running.add(real)
        self._apply(item)

    def _rekey(self, token: str, real: str) -> None:
        self._running.discard(token)
        self._running.add(real)
        row = self._rows.pop(token, None)
        placeholder = self._items.pop(token, None) or {}
        if real in self._rows:  # the record already had a row (resumed or listed)
            if row is not None:
                row.setParent(None)
                row.deleteLater()
        elif row is not None:
            self._rows[real] = row
        if real not in self._items:
            self._items[real] = placeholder

    def _finished(self, token: str, result: object) -> None:
        install_id = self._token_id.get(token, token)
        self._events.pop(token, None)
        self._running.discard(install_id)
        self._running.discard(token)
        if result is UNSUPPORTED:
            self._drop(token)
            self.say(self.text("dl.unavailable"))
        elif isinstance(result, dict) and result.get("id"):
            if token.startswith("pending:") and token not in self._token_id:
                self._token_id[token] = result["id"]
                self._rekey(token, result["id"])
            install_id = result["id"]
            self._running.discard(install_id)
            self._apply(result)
            if result.get("stage") == "ready" and result.get("game_id"):
                self.library_changed.emit(result["game_id"])
            elif (install_id in self._download_only and result.get("stage") == "waiting"
                  and result.get("waiting_for") == "next_stage"
                  and result.get("next_stage") in ("resolving", "downloading")):
                self.resume(install_id)  # "Solo descargar" stops before extracting
        self._emit_activity()

    def _failed(self, token: str, message: str) -> None:
        install_id = self._token_id.get(token, token)
        self._events.pop(token, None)
        self._running.discard(install_id)
        self._running.discard(token)
        item = dict(self._items.get(install_id) or {})
        if item:
            stage = "cancelled" if message.strip().lower().startswith("cancel") else "failed"
            item.update(stage=stage, error=message)
            self._apply(item)
        self._emit_activity()

    def _drop(self, token: str) -> None:
        self._items.pop(token, None)
        row = self._rows.pop(token, None)
        if row is not None:
            row.setParent(None)
            row.deleteLater()
        self._sync_sections()

    def _apply(self, item: dict) -> None:
        install_id = item["id"]
        self._items[install_id] = dict(item)
        row = self._rows.get(install_id)
        if row is None:
            row = InstallRow(self, item)
            self._rows[install_id] = row
        else:
            row.update_item(item)
        ended = item.get("stage") in ENDED and install_id not in self._running
        target = self.history_box if ended else self.active_box
        if row.parent() is None or row.parentWidget() is None or not self._in(target, row):
            for box in (self.active_box, self.history_box):
                index = box.indexOf(row)
                if index >= 0:
                    box.takeAt(index)
            target.insertWidget(0, row)
            row.show()
        self._sync_sections()

    @staticmethod
    def _in(box: QVBoxLayout, row: QWidget) -> bool:
        return box.indexOf(row) >= 0

    def _refresh_row(self, install_id: str) -> None:
        item = self._items.get(install_id)
        if item is not None and install_id in self._rows:
            self._rows[install_id].update_item(item)

    def _sync_sections(self) -> None:
        active = self.active_box.count()
        history = self.history_box.count()
        self.active_title.setVisible(active > 0)
        self.history_title.setVisible(history > 0)
        self.empty.setVisible(active == 0 and history == 0)

    def _emit_activity(self) -> None:
        count = sum(1 for install_id, item in self._items.items()
                    if item.get("stage") not in ENDED or install_id in self._running)
        self.activity_changed.emit(count)

    # --- words -----------------------------------------------------------------------

    def is_running(self, install_id: str) -> bool:
        return install_id in self._running

    def stage_line(self, item: dict) -> tuple[str, str]:
        text = self.text
        stage = item.get("stage", "queued")
        waiting = item.get("waiting_for", "")
        if stage == "failed":
            return (item.get("error") or text("stage.failed")).splitlines()[0], t.FAIL
        if stage == "ready":
            return text("stage.ready"), t.OK
        if stage == "cancelled":
            return text("stage.cancelled"), t.TEXT_3
        if stage == "waiting":
            if waiting == "choice":
                return text("dl.choice"), t.ACCENT
            if waiting == "installer_window":
                return text("dl.installer"), t.ACCENT
            next_stage = item.get("next_stage", "")
            if next_stage in READY_WORDS:
                return text(f"ready.{next_stage}"), t.TEXT_2
            return text("dl.waiting"), t.TEXT_3
        words = text(f"stage.{stage}") if stage in (
            "queued", "resolving", "downloading", "extracting", "installing", "detecting",
            "registering", "preparing", "shortcut") else stage
        if stage in TRANSFER:
            parts = [words]
            done, total = item.get("bytes_done") or 0, item.get("bytes_total")
            if total:
                parts.append(text("dl.bytes", done=text.bytes(done), total=text.bytes(total)))
            elif done:
                parts.append(text.bytes(done))
            if item.get("speed"):
                parts.append(text.speed(item["speed"]))
            eta = text.eta(item.get("eta_seconds"))
            if eta:
                parts.append(eta)
            return "  ·  ".join(parts), t.ACCENT
        if item.get("waiting_for") == "installer_window":
            return text("dl.installer"), t.ACCENT
        return words, t.ACCENT

    def say(self, message: str) -> None:
        self.notice.setText(message)
        self.notice.setVisible(bool(message))

    # --- lifecycle -------------------------------------------------------------------

    def is_busy(self) -> bool:
        return bool(self._runner.active_count)

    def cancel_all(self) -> None:
        self._closing = True
        for event in self._events.values():
            event.set()

    def rows(self) -> list[InstallRow]:
        return [row for row in self._rows.values() if shiboken6.isValid(row)]
