"""Ajustes: a dialog with icon tabs on the left and rows grouped in cards on the right.

Rows put the label on the left and the control on the right; switches are neutral (grey track,
white thumb when on). Every change is sent to ``service.update_settings`` off the GUI thread;
a refused change is undone and said in one line. Tabs whose backend is not available yet are
hidden instead of showing broken controls.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import gamedock
from gamedock import runtimes as runtimes_mod
from gamedock.ui import tokens as t
from gamedock.ui.dialogs import copy_feedback
from gamedock.ui.widgets import ElideLabel, Switch, push
from gamedock.ui.workers import UNSUPPORTED, guarded, supports

if TYPE_CHECKING:
    from gamedock.ui.window import MainWindow

SWITCHES = {
    "install": ("auto_install", "create_shortcut"),
    "updates_app": ("check_app_updates", "auto_apply_app_updates"),
    "updates_games": ("check_game_updates", "auto_refresh_catalog"),
}
NOTES = {"auto_install", "create_shortcut"}
AGES = (1, 3, 6, 12, 24, 48, 72, 168)


class TabButton(QPushButton):
    """A settings tab: the white focus ring shows only after keyboard navigation."""

    def __init__(self, text: str, name: str, icon_name: str) -> None:
        super().__init__(text)
        from gamedock.ui import icons

        self.setObjectName(name)
        self.setAccessibleName(text)
        self.setProperty("role", "nav")
        self.setProperty("tab", "true")
        self.setProperty("keyboard", "false")
        self.setIcon(icons.icon(icon_name, t.TEXT_2))
        self.setMinimumHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt override
        keyboard = event.reason() in (Qt.FocusReason.TabFocusReason,
                                      Qt.FocusReason.BacktabFocusReason,
                                      Qt.FocusReason.ShortcutFocusReason)
        self.setProperty("keyboard", "true" if keyboard else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        super().focusInEvent(event)


class SettingsDialog(QDialog):
    def __init__(self, window: MainWindow,
                 load_runtimes: Callable[[Callable[[list[dict]], None], Callable[[str], None]], None]
                 ) -> None:
        super().__init__(window)
        self.window_ = window
        self.service = window.service
        self.tr_ = window.tr_
        tr = self.tr_
        self._load_runtimes = load_runtimes
        self._values: dict[str, Any] = {}
        self._controls: dict[str, QWidget] = {}
        self._syncing = False
        self._runtimes: list[dict] | None = None  # the last scan, for «Proton por defecto» (#13)
        self._default_shown: dict | None = None  # what the default choice shows: resolve_default()
        self.setObjectName("settingsDialog")
        self.setWindowTitle(tr("settings.title"))
        self.setAccessibleName(tr("settings.title"))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.finished.connect(self._release)
        self.resize(860, 580)
        self.setMinimumSize(760, 520)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        nav = QFrame()
        nav.setObjectName("settingsNav")
        nav.setFixedWidth(208)
        nav_box = QVBoxLayout(nav)
        nav_box.setContentsMargins(12, 20, 12, 16)
        nav_box.setSpacing(2)
        heading = QLabel(tr("settings.title"))
        heading.setProperty("role", "title")
        heading.setContentsMargins(10, 0, 0, 14)
        nav_box.addWidget(heading)
        self.pages = QStackedWidget()
        self.pages.setObjectName("settingsPages")
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self.tabs: dict[str, QPushButton] = {}
        has_settings = supports(self.service, "settings") and supports(
            self.service, "update_settings")
        self._has_settings = has_settings
        specs = []
        if has_settings:
            specs += [("general", "settings.tab.general", "language", self._page_general),
                      ("install", "settings.tab.install", "downloads", self._page_install),
                      ("updates", "settings.tab.updates", "update", self._page_updates)]
        specs += [("system", "settings.tab.system", "settings", self._page_system),
                  ("about", "settings.tab.about", "info", self._page_about)]
        for key, text_key, icon_name, build in specs:
            tab = TabButton(tr(text_key), f"settingsTab_{key}", icon_name)
            tab.setIconSize(QSize(17, 17))
            tab.setCheckable(True)
            self._tab_group.addButton(tab)
            nav_box.addWidget(tab)
            index = self.pages.addWidget(self._scroll(build()))
            tab.clicked.connect(lambda _c=False, i=index: self.pages.setCurrentIndex(i))
            tab.toggled.connect(lambda on, b=tab: b.setFocus(Qt.FocusReason.OtherFocusReason)
                                if on and self.isVisible() else None)
            self.tabs[key] = tab
        nav_box.addStretch(1)
        close = push(tr("action.close"), "closeSettingsButton", height=t.CONTROL_H)
        close.clicked.connect(self.accept)
        nav_box.addWidget(close)
        outer.addWidget(nav)
        outer.addWidget(self.pages, 1)
        first = next(iter(self.tabs.values()))
        first.setChecked(True)
        self.setStyleSheet(
            'QPushButton[role="nav"][tab="true"]:focus { border: 2px solid transparent; }'
            'QPushButton[role="nav"][tab="true"][keyboard="true"]:focus {'
            f' border: 2px solid {t.FOCUS}; }}')
        QTimer.singleShot(0, self, lambda: first.setFocus(Qt.FocusReason.OtherFocusReason)
                          if shiboken6.isValid(first) else None)
        if has_settings:
            self._load_settings()
        self.refresh()

    # --- building --------------------------------------------------------------------

    def _release(self, _result: int) -> None:
        self.setObjectName("")
        self.deleteLater()

    @staticmethod
    def _scroll(page: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _page(self, title_key: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setProperty("role", "clear")
        box = QVBoxLayout(page)
        box.setContentsMargins(32, 26, 32, 24)
        box.setSpacing(6)
        title = QLabel(self.tr_(title_key))
        title.setProperty("role", "title")
        box.addWidget(title)
        box.addSpacing(10)
        return page, box

    def _group(self, box: QVBoxLayout, heading_key: str) -> QVBoxLayout:
        heading = QLabel(self.tr_(heading_key))
        heading.setStyleSheet(f"color: {t.TEXT_2}; font-size: {t.SECONDARY_PX}px; font-weight: 600;")
        heading.setContentsMargins(17, 0, 0, 0)
        box.addWidget(heading)
        card = QFrame()
        card.setProperty("role", "settingsCard")
        rows = QVBoxLayout(card)
        rows.setContentsMargins(16, 4, 16, 4)
        rows.setSpacing(0)
        box.addWidget(card)
        box.addSpacing(18)
        return rows

    def _row(self, rows: QVBoxLayout, text: str, control: QWidget, note: str = "") -> QWidget:
        if rows.count():
            line = QFrame()
            line.setProperty("role", "hairline")
            rows.addWidget(line)
        row = QWidget()
        row.setProperty("role", "clear")
        line_box = QHBoxLayout(row)
        line_box.setContentsMargins(0, 12, 0, 12)
        line_box.setSpacing(16)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        name = QLabel(text)
        name.setWordWrap(True)
        texts.addWidget(name)
        if note:
            hint = QLabel(note)
            hint.setProperty("role", "muted")
            hint.setWordWrap(True)
            texts.addWidget(hint)
        line_box.addLayout(texts, 1)
        line_box.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        rows.addWidget(row)
        return row

    def _switch(self, key: str) -> Switch:
        tr = self.tr_
        widget = Switch(f"setting_{key}", tr(f"settings.{key}"))
        widget.toggled.connect(lambda checked, k=key: self._changed(k, checked))
        self._controls[key] = widget
        return widget

    def _status_line(self, box: QVBoxLayout, name: str) -> ElideLabel:
        line = ElideLabel("")
        line.setObjectName(name)
        line.setStyleSheet(f"color: {t.FAIL};")
        line.hide()
        box.addWidget(line)
        return line

    def _page_general(self) -> QWidget:
        tr = self.tr_
        page, box = self._page("settings.tab.general")
        rows = self._group(box, "settings.group.language")
        combo = QComboBox()
        combo.setObjectName("setting_language")
        combo.setAccessibleName(tr("settings.language"))
        combo.setMinimumWidth(170)
        for code in ("es", "en"):
            combo.addItem(tr(f"lang.{code}"), code)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo: self._changed("language", c.currentData()))
        self._controls["language"] = combo
        self._row(rows, tr("settings.language"), combo, tr("settings.language.note"))
        self.general_error = self._status_line(box, "settingsGeneralError")
        box.addStretch(1)
        return page

    def _page_install(self) -> QWidget:
        tr = self.tr_
        page, box = self._page("settings.tab.install")
        rows = self._group(box, "settings.group.install")
        for key in SWITCHES["install"]:
            self._row(rows, tr(f"settings.{key}"), self._switch(key),
                      tr(f"settings.{key}.note") if key in NOTES else "")
        self.install_error = self._status_line(box, "settingsInstallError")
        box.addStretch(1)
        return page

    def _page_updates(self) -> QWidget:
        tr = self.tr_
        page, box = self._page("settings.tab.updates")
        rows = self._group(box, "settings.group.app")
        for key in SWITCHES["updates_app"]:
            self._row(rows, tr(f"settings.{key}"), self._switch(key))
        rows = self._group(box, "settings.group.games")
        for key in SWITCHES["updates_games"]:
            self._row(rows, tr(f"settings.{key}"), self._switch(key))
        combo = QComboBox()
        combo.setObjectName("setting_catalog_max_age_hours")
        combo.setAccessibleName(tr("settings.catalog_max_age_hours"))
        combo.setMinimumWidth(120)
        for hours in AGES:
            combo.addItem(tr("settings.hours", count=hours), hours)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo: self._changed("catalog_max_age_hours", c.currentData()))
        self._controls["catalog_max_age_hours"] = combo
        self._row(rows, tr("settings.catalog_max_age_hours"), combo)
        self.updates_error = self._status_line(box, "settingsUpdatesError")
        box.addStretch(1)
        return page

    def _page_system(self) -> QWidget:
        tr = self.tr_
        page, box = self._page("settings.tab.system")
        if self._has_settings:
            self._default_group(box)
        heading_row = QHBoxLayout()
        self.runtime_state = QLabel(tr("runtime.loading"))
        self.runtime_state.setObjectName("runtimeState")
        self.runtime_state.setProperty("role", "secondary")
        heading_row.addWidget(self.runtime_state, 1)
        self.refresh_button = push(tr("action.refresh"), "refreshRuntimesButton",
                                   icon_name="refresh", icon_color=t.TEXT_2, height=32)
        self.refresh_button.clicked.connect(self.refresh)
        heading_row.addWidget(self.refresh_button)
        box.addLayout(heading_row)
        box.addSpacing(6)
        self.runtime_card = QFrame()
        self.runtime_card.setProperty("role", "settingsCard")
        self.runtime_rows = QVBoxLayout(self.runtime_card)
        self.runtime_rows.setContentsMargins(16, 4, 16, 4)
        self.runtime_rows.setSpacing(0)
        box.addWidget(self.runtime_card)
        box.addSpacing(18)
        rows = self._group(box, "settings.group.data")
        self._data_dir = str(getattr(self.service, "data_dir", ""))
        data = ElideLabel(self._data_dir, role="secondary")
        data.setObjectName("dataDirLabel")
        self._copy_button = push(tr("action.copy"), "copyDataDirButton", height=32)
        self._copy_button.clicked.connect(self._copy)
        holder = QWidget()
        holder.setProperty("role", "clear")
        hold = QHBoxLayout(holder)
        hold.setContentsMargins(0, 0, 0, 0)
        hold.addWidget(self._copy_button)
        row = self._row(rows, tr("settings.data_dir"), holder)
        row.layout().itemAt(0).layout().addWidget(data)
        box.addStretch(1)
        return page

    def _default_group(self, box: QVBoxLayout) -> None:
        """«Proton por defecto» (#13): the runner every game without its own runs with."""
        tr = self.tr_
        rows = self._group(box, "settings.group.proton")
        combo = QComboBox()
        combo.setObjectName("setting_default_runtime_id")
        combo.setAccessibleName(tr("settings.default_runtime"))
        combo.setMinimumWidth(220)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setEnabled(False)  # until both the settings and the runner scan have arrived
        combo.addItem(tr("runtime.loading"), None)
        combo.activated.connect(self._default_chosen)
        self.default_combo = combo
        self._row(rows, tr("settings.default_runtime"), combo, tr("settings.default_runtime.note"))
        note = QLabel("")
        note.setObjectName("settingsDefaultRuntimeNote")
        note.setProperty("role", "secondary")
        note.setWordWrap(True)
        note.setContentsMargins(0, 0, 0, 12)
        note.hide()
        rows.addWidget(note)  # the card's whole width, so the fallback reads in one line
        self.default_note = note
        self.system_error = self._status_line(box, "settingsSystemError")

    def _default_ready(self) -> bool:
        return self._default_shown is not None

    def _sync_default(self) -> None:
        """Fill «Proton por defecto» from the saved value and the usable runners found."""
        combo = getattr(self, "default_combo", None)
        if combo is None or self._runtimes is None or "default_runtime_id" not in self._values:
            return
        tr = self.tr_
        setting = str(self._values.get("default_runtime_id") or "")
        usable = [{**r, "available": True} for r in self._runtimes if r.get("available", True)]
        shown = runtimes_mod.resolve_default(usable, setting)
        combo.blockSignals(True)
        combo.clear()
        for runtime in usable:
            combo.addItem(str(runtime.get("name") or runtime.get("id", "")), runtime.get("id"))
        if not usable:
            combo.addItem(tr("settings.default_runtime.none"), None)
        combo.setCurrentIndex(max(0, combo.findData(shown["id"])))
        combo.setToolTip(combo.currentText())
        combo.blockSignals(False)
        combo.setEnabled(bool(usable))
        if shown["missing"]:
            name = setting.partition(":")[2] or setting
            self.default_note.setText(tr("settings.default_runtime.missing", name=name,
                                         used=shown["name"] or tr("settings.default_runtime.none")))
        self.default_note.setVisible(shown["missing"])
        self._default_shown = shown

    def _default_chosen(self, index: int) -> None:
        value = self.default_combo.itemData(index)
        shown = self._default_shown
        if value is None or shown is None:
            return
        if value == shown["id"] and not shown["missing"]:
            return  # already the runner in use: nothing to save
        self._changed("default_runtime_id", value)

    def _page_about(self) -> QWidget:
        tr = self.tr_
        page, box = self._page("settings.tab.about")
        rows = self._group(box, "settings.group.version")
        version = QLabel(gamedock.__version__)
        version.setObjectName("versionLabel")
        version.setProperty("role", "secondary")
        self._row(rows, tr("settings.version"), version)
        if supports(self.service, "check_updates"):
            self.check_button = push(tr("settings.check_now"), "checkUpdatesButton",
                                     icon_name="refresh", icon_color=t.TEXT_2, height=32)
            self.check_button.clicked.connect(self.check_now)
            self.check_result = ElideLabel("")
            self.check_result.setObjectName("checkUpdatesResult")
            self.check_result.setProperty("role", "secondary")
            row = self._row(rows, tr("settings.tab.updates"), self.check_button)
            row.layout().itemAt(0).layout().addWidget(self.check_result)
            window = self.window_
            window.update_status.connect(self._on_update_status)
        help_button = push(tr("settings.help"), "settingsHelpButton", icon_name="help",
                           icon_color=t.TEXT_2, height=32)
        help_button.clicked.connect(self.window_.open_help)
        self._row(rows, tr("help.title"), help_button)
        box.addStretch(1)
        return page

    # --- settings values -------------------------------------------------------------

    def _load_settings(self) -> None:
        def done(values: object) -> None:
            if shiboken6.isValid(self) and isinstance(values, dict):
                self._show_values(values)

        self.window_._runner.start("settings:dialog", guarded(self.service.settings), done,
                                   lambda _message: None)

    def _show_values(self, values: dict) -> None:
        self._values = dict(values)
        self._syncing = True
        try:
            for key, control in self._controls.items():
                if key not in values:
                    continue
                if isinstance(control, Switch):
                    control.setChecked(bool(values[key]))
                elif isinstance(control, QComboBox):
                    index = control.findData(values[key])
                    if index < 0 and key == "catalog_max_age_hours":
                        control.addItem(self.tr_("settings.hours", count=values[key]), values[key])
                        index = control.count() - 1
                    control.setCurrentIndex(max(0, index))
        finally:
            self._syncing = False
        self._sync_dependent()
        self._sync_default()

    def _sync_dependent(self) -> None:
        auto = self._controls.get("auto_apply_app_updates")
        check = self._controls.get("check_app_updates")
        if isinstance(auto, Switch) and isinstance(check, Switch):
            auto.setEnabled(check.isChecked())
        age = self._controls.get("catalog_max_age_hours")
        refresh = self._controls.get("auto_refresh_catalog")
        if age is not None and isinstance(refresh, Switch):
            age.setEnabled(refresh.isChecked())

    def _error_line(self, key: str) -> ElideLabel | None:
        if key == "default_runtime_id":
            return getattr(self, "system_error", None)
        if key == "language":
            return getattr(self, "general_error", None)
        if key in SWITCHES["install"]:
            return getattr(self, "install_error", None)
        return getattr(self, "updates_error", None)

    def _changed(self, key: str, value: Any) -> None:
        if self._syncing or value is None:
            return
        self._sync_dependent()
        previous = self._values.get(key)
        line = self._error_line(key)

        def done(values: object) -> None:
            if not shiboken6.isValid(self):
                return
            if isinstance(values, dict):
                self._values = dict(values)
                self.window_._settings = dict(values)
                if line is not None:
                    line.hide()
                if key == "default_runtime_id":
                    self._sync_default()
                    # the window redraws what names the runner: game page, facts line, Software
                    saved = getattr(self.window_, "settings_saved", None)
                    if callable(saved):
                        saved(key, dict(values))
            elif values is UNSUPPORTED:
                failed(self.tr_("op.unavailable"))

        def failed(message: str) -> None:
            if not shiboken6.isValid(self):
                return
            if previous is not None:
                self._show_values({**self._values, key: previous})
            if line is not None:
                line.setText(self.tr_("settings.saved_failed", message=message))
                line.show()

        work = guarded(lambda: self.service.update_settings({key: value}))
        self.window_._runner.start(f"settings:save:{key}:{value}", work, done, failed)

    def _on_update_status(self, message: str) -> None:
        if shiboken6.isValid(self) and message and hasattr(self, "check_result"):
            self.check_result.setText(message)

    def check_now(self) -> None:
        tr = self.tr_
        self.check_button.setEnabled(False)
        self.check_result.setText(tr("settings.checking"))

        def done(report: dict | None, error: str) -> None:
            if not shiboken6.isValid(self):
                return
            self.check_button.setEnabled(True)
            if report is None:
                self.check_result.setText(tr("settings.check_failed", message=error))
                return
            app = report.get("app") or {}
            if app.get("available"):
                self.check_result.setText(tr("settings.update_found", latest=app.get("latest", "")))
            else:
                self.check_result.setText(tr("settings.up_to_date"))

        self.window_.check_updates_now(done)

    # --- runtimes ----------------------------------------------------------------------

    def refresh(self) -> None:
        self.refresh_button.setEnabled(False)
        self.runtime_state.setText(self.tr_("runtime.loading"))
        self._load_runtimes(self.show_runtimes, self._show_error)

    def _clear_rows(self) -> None:
        while self.runtime_rows.count():
            item = self.runtime_rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def show_runtimes(self, runtimes: list[dict]) -> None:
        tr = self.tr_
        if self._runtimes is None:  # keep the choice's order stable while this dialog is open
            self._runtimes = list(runtimes)
        else:
            order = {r.get("id"): i for i, r in enumerate(self._runtimes)}
            self._runtimes = sorted(runtimes, key=lambda r: order.get(r.get("id"), len(order)))
        self._sync_default()
        self._clear_rows()
        self.refresh_button.setEnabled(True)
        self.runtime_card.setVisible(bool(runtimes))
        if not runtimes:
            self.runtime_state.setText(tr("runtime.none"))
            return
        self.runtime_state.setText(tr("runtime.count", count=len(runtimes)))
        for runtime in runtimes:
            available = bool(runtime.get("available", True))
            state = QLabel(tr("runtime.available" if available else "runtime.unavailable"))
            state.setProperty("role", "secondary" if available else "muted")
            row = self._row(self.runtime_rows, str(runtime.get("name", runtime.get("id", ""))),
                            state)
            detail = ElideLabel(f"{runtime.get('backend', '')}  {runtime.get('proton_path', '')}"
                                .strip(), role="muted")
            row.layout().itemAt(0).layout().addWidget(detail)

    def _show_error(self, message: str) -> None:
        self.refresh_button.setEnabled(True)
        self.runtime_state.setText(self.tr_("op.error", message=message))
        self.runtime_state.setStyleSheet(f"color: {t.FAIL};")

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._data_dir)
        copy_feedback(self._copy_button, self.tr_)

