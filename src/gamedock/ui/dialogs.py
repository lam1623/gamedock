"""Dialogs: add/edit game, operation reports, desktop result, settings and help."""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from pathlib import Path

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import styles
from gamedock.ui.strings import Translator

LOG_LINE_LIMIT = 400
RENDERERS = ("auto", "dx12", "dx11", "vulkan")
_SHIPPING_SUFFIX = re.compile(r"-(Win64|Linux)-Shipping$", re.IGNORECASE)
ARCHIVE_SUFFIXES = (".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz",
                    ".tar.zst", ".tar.bz2")
_INSTALLER_STEM = re.compile(r"(^|[^a-z])(setup|install|installer)([^a-z]|$)", re.IGNORECASE)


def local_kind(path: str) -> str:
    """'archive' or 'installer' for files the install pipeline should take, else ''."""
    name = Path(path).name.lower()
    if name.endswith(ARCHIVE_SUFFIXES):
        return "archive"
    if name.endswith(".msi") or (name.endswith(".exe") and _INSTALLER_STEM.search(Path(name).stem)):
        return "installer"
    return ""


# --- small builders --------------------------------------------------------------------


def label(text: str, role: str = "", *, wrap: bool = True, selectable: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def button(text: str, name: str, *, role: str = "", tip: str = "", height: int = 0) -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setAccessibleName(text)
    if tip:
        widget.setToolTip(tip)
        widget.setAccessibleDescription(tip)
    if role:
        widget.setProperty("role", role)
    widget.setMinimumHeight(height or (styles.PRIMARY_H if role == "primary" else styles.CONTROL_H))
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def copy_feedback(widget: QPushButton, tr: Translator) -> None:
    """Show Copiado on the button for 1.5 s; the accessible name keeps the action."""
    original = widget.text()
    widget.setText(tr("action.copied"))
    # Bound to the button: if its dialog closes first, the timer dies with it.
    QTimer.singleShot(1500, widget, lambda: widget.setText(original))


class BaseDialog(QDialog):
    """Window-modal, non-blocking dialog that frees its stable objectName on close."""

    def __init__(self, name: str, title: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.finished.connect(self._release)

    def _release(self, _result: int) -> None:
        self.setObjectName("")
        self.deleteLater()


def footer(*buttons: QPushButton) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addStretch(1)
    for item in buttons:
        row.addWidget(item)
    return row


# --- inference -------------------------------------------------------------------------


def infer_platform(exe: str) -> str:
    return "windows" if exe.lower().endswith((".exe", ".bat", ".msi")) else "linux"


def infer_engine(exe: str) -> str:
    """Unreal games ship ``<Name>/Binaries/Win64/<Name>-Win64-Shipping.exe`` or an Engine dir."""
    path = Path(exe)
    if _SHIPPING_SUFFIX.search(path.stem):
        return "unreal"
    parts = [part.lower() for part in path.parts]
    if "binaries" in parts and ("win64" in parts or "linux" in parts):
        return "unreal"
    for parent in list(path.parents)[:4]:
        if (parent / "Engine" / "Binaries").is_dir():
            return "unreal"
    return "generic"


def infer_name(exe: str) -> str:
    stem = _SHIPPING_SUFFIX.sub("", Path(exe).stem)
    return stem.replace("_", " ").strip()


# --- add / edit ------------------------------------------------------------------------


class GameDialog(BaseDialog):
    """Add or edit one game. ``submit`` receives the values and may raise a service error."""

    def __init__(
        self,
        tr: Translator,
        runtimes: list[dict],
        submit: Callable[[dict], None],
        game: dict | None = None,
        parent: QWidget | None = None,
        install_local: Callable[[str, str], None] | None = None,
    ) -> None:
        self._editing = game is not None
        self._install_local = install_local if game is None else None
        super().__init__("gameDialog", tr("dialog.edit" if self._editing else "dialog.add"), parent)
        self.tr_ = tr
        self._submit = submit
        self._game = game or {}
        self._platform_touched = self._editing
        self._engine_touched = self._editing
        self.setMinimumWidth(640)
        self._build(runtimes)
        if game:
            self._load(game)
        self._sync_profile()

    # building ------------------------------------------------------------------------

    def _build(self, runtimes: list[dict]) -> None:
        tr = self.tr_
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.setSpacing(14)
        outer.addWidget(label(self.windowTitle(), "title"))

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.name_input = self._line("nameInput", tr("field.name"))
        form.addRow(self._form_label(tr("field.name"), self.name_input), self.name_input)

        self.exe_input = self._line("exeInput", tr("field.exe"))
        self.exe_input.textChanged.connect(self._on_exe_changed)
        self.local_notice = label("", "secondary")
        self.local_notice.setObjectName("localInstallNotice")
        self.local_notice.hide()
        exe_pick = button(tr("action.choose"), "exePickButton", tip=tr("pick.exe"))
        exe_pick.setAccessibleName(tr("pick.exe"))
        exe_pick.clicked.connect(self._pick_exe)
        form.addRow(self._form_label(tr("field.exe"), self.exe_input),
                    self._with_button(self.exe_input, exe_pick))
        form.addRow("", self.local_notice)

        self.platform_input = self._combo("platformInput", tr("field.platform"))
        if not self._editing:
            self.platform_input.addItem(tr("platform.auto"), "auto")
        for value in ("windows", "linux"):
            self.platform_input.addItem(tr(f"platform.{value}"), value)
        self.platform_input.activated.connect(self._mark_platform_touched)
        self.platform_input.currentIndexChanged.connect(self._sync_profile)
        form.addRow(self._form_label(tr("field.platform"), self.platform_input), self.platform_input)

        self.engine_input = self._combo("engineInput", tr("field.engine"))
        self.engine_input.setToolTip(tr("help.profile.body"))
        if not self._editing:
            self.engine_input.addItem(tr("engine.auto"), "auto")
        for value in ("unreal", "generic"):
            self.engine_input.addItem(tr(f"engine.{value}"), value)
        self.engine_input.activated.connect(self._mark_engine_touched)
        self.engine_input.currentIndexChanged.connect(self._sync_profile)
        form.addRow(self._form_label(tr("field.engine"), self.engine_input), self.engine_input)

        unreal_row = QHBoxLayout()
        self.fullscreen_input = QCheckBox(tr("field.fullscreen"))
        self.fullscreen_input.setObjectName("fullscreenInput")
        self.fullscreen_input.setAccessibleName(tr("field.fullscreen"))
        self.fullscreen_input.setChecked(True)
        self.fullscreen_input.setMinimumHeight(styles.CONTROL_H)
        self.renderer_input = self._combo("rendererInput", tr("field.renderer"))
        for value in RENDERERS:
            self.renderer_input.addItem(tr(f"renderer.{value}"), value)
        self.renderer_input.setCurrentIndex(self.renderer_input.findData("dx12"))
        unreal_row.addWidget(self.fullscreen_input)
        unreal_row.addSpacing(16)
        unreal_row.addWidget(self.renderer_input, 1)
        form.addRow(self._form_label(tr("field.renderer"), self.renderer_input), unreal_row)

        self.runtime_input = self._combo("runtimeInput", tr("field.runtime"))
        self.runtime_input.setToolTip(tr("help.proton.body"))
        self.set_runtimes(runtimes)
        form.addRow(self._form_label(tr("field.runtime"), self.runtime_input), self.runtime_input)

        self.workdir_input = self._line("workdirInput", tr("field.workdir"))
        self.workdir_input.setPlaceholderText(tr("field.auto_path"))
        dir_pick = button(tr("action.choose"), "workdirPickButton", tip=tr("pick.dir"))
        dir_pick.setAccessibleName(tr("pick.dir"))
        dir_pick.clicked.connect(lambda: self._pick_dir(self.workdir_input))
        form.addRow(self._form_label(tr("field.workdir"), self.workdir_input),
                    self._with_button(self.workdir_input, dir_pick))

        args_box = QVBoxLayout()
        args_box.setSpacing(4)
        self.args_input = self._line("argsInput", tr("field.args"))
        self.args_input.setToolTip(tr("field.args.hint"))
        self.args_input.setPlaceholderText(tr("field.optional"))
        self.args_input.textChanged.connect(self._validate_args)
        self.args_error = label("", "error")
        self.args_error.setObjectName("argsError")
        self.args_error.hide()
        args_box.addWidget(self.args_input)
        args_box.addWidget(self.args_error)
        form.addRow(self._form_label(tr("field.args"), self.args_input), args_box)

        self.cover_input = self._line("coverInput", tr("field.cover"))
        self.cover_input.setPlaceholderText(tr("field.optional"))
        cover_pick = button(tr("action.choose"), "coverPickButton", tip=tr("pick.cover"))
        cover_pick.setAccessibleName(tr("pick.cover"))
        cover_pick.clicked.connect(self._pick_cover)
        form.addRow(self._form_label(tr("field.cover"), self.cover_input),
                    self._with_button(self.cover_input, cover_pick))
        outer.addLayout(form)
        self._form = form
        self._exe_widgets = [self.platform_input, self.engine_input, self.renderer_input,
                             self.runtime_input, self.workdir_input, self.args_input,
                             self.cover_input]

        self.advanced_toggle = button(tr("field.advanced"), "advancedToggle", role="quiet")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        outer.addWidget(self.advanced_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.advanced = QWidget()
        self.advanced.setObjectName("advancedSection")
        adv = QFormLayout(self.advanced)
        adv.setContentsMargins(0, 0, 0, 0)
        adv.setSpacing(10)
        self.prefix_input = self._line("prefixInput", tr("field.prefix"))
        self.prefix_input.setPlaceholderText(tr("field.auto_path"))
        prefix_pick = button(tr("action.choose"), "prefixPickButton", tip=tr("pick.dir"))
        prefix_pick.clicked.connect(lambda: self._pick_dir(self.prefix_input))
        adv.addRow(self._form_label(tr("field.prefix"), self.prefix_input),
                   self._with_button(self.prefix_input, prefix_pick))
        self.userdata_input = self._line("userdataInput", tr("field.userdata"))
        self.userdata_input.setPlaceholderText(tr("field.auto_path"))
        userdata_pick = button(tr("action.choose"), "userdataPickButton", tip=tr("pick.dir"))
        userdata_pick.clicked.connect(lambda: self._pick_dir(self.userdata_input))
        adv.addRow(self._form_label(tr("field.userdata"), self.userdata_input),
                   self._with_button(self.userdata_input, userdata_pick))
        self.app_id_input = self._line("appIdInput", tr("field.app_id"))
        self.app_id_input.setPlaceholderText(tr("field.optional"))
        adv.addRow(self._form_label(tr("field.app_id"), self.app_id_input), self.app_id_input)
        self.writable_input = QCheckBox(tr("field.writable"))
        self.writable_input.setObjectName("writableInput")
        self.writable_input.setAccessibleName(tr("field.writable"))
        self.writable_input.setMinimumHeight(styles.CONTROL_H)
        adv.addRow("", self.writable_input)
        self.advanced.hide()
        outer.addWidget(self.advanced)

        self.form_error = label("", "error")
        self.form_error.setObjectName("formError")
        self.form_error.hide()
        outer.addWidget(self.form_error)

        cancel = button(tr("action.cancel"), "cancelGameButton")
        cancel.clicked.connect(self.reject)
        self.save_button = button(tr("action.save"), "saveGameButton", role="primary")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        outer.addLayout(footer(cancel, self.save_button))

    def _line(self, name: str, accessible: str) -> QLineEdit:
        widget = QLineEdit()
        widget.setObjectName(name)
        widget.setAccessibleName(accessible)
        widget.setMinimumHeight(styles.CONTROL_H)
        return widget

    def _combo(self, name: str, accessible: str) -> QComboBox:
        widget = QComboBox()
        widget.setObjectName(name)
        widget.setAccessibleName(accessible)
        widget.setMinimumHeight(styles.CONTROL_H)
        return widget

    @staticmethod
    def _form_label(text: str, buddy: QWidget) -> QLabel:
        widget = QLabel(text)
        widget.setBuddy(buddy)
        widget.setMinimumWidth(150)
        return widget

    @staticmethod
    def _with_button(field: QWidget, action: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field, 1)
        row.addWidget(action)
        return row

    def set_runtimes(self, runtimes: list[dict]) -> None:
        """Refill the runtime choices (they arrive from a background scan)."""
        self._runtimes = list(runtimes)
        selected = self.runtime_input.currentData() or self._game.get("runtime_id", "auto")
        self.runtime_input.clear()
        self._fill_runtimes(runtimes)
        if self.runtime_input.findData(selected) < 0:
            # A configured runtime that is no longer detected stays visible, never replaced.
            self.runtime_input.addItem(f"{selected} ({self.tr_('runtime.unavailable')})",
                                       selected)
        self._select(self.runtime_input, selected)

    def _fill_runtimes(self, runtimes: list[dict]) -> None:
        tr = self.tr_
        self.runtime_input.addItem(tr("runtime.auto"), "auto")
        model = self.runtime_input.model()
        for runtime in runtimes:
            text = runtime.get("name") or runtime.get("id", "")
            if not runtime.get("available"):
                text = f"{text} ({tr('runtime.unavailable')})"
            self.runtime_input.addItem(text, runtime.get("id"))
            if not runtime.get("available") and isinstance(model, QStandardItemModel):
                item = model.item(self.runtime_input.count() - 1)
                item.setEnabled(False)

    # loading and syncing -------------------------------------------------------------

    def _load(self, game: dict) -> None:
        self.name_input.setText(game.get("name", ""))
        self.exe_input.blockSignals(True)
        self.exe_input.setText(game.get("exe", ""))
        self.exe_input.blockSignals(False)
        self._select(self.platform_input, game.get("platform", "windows"))
        self._select(self.engine_input, game.get("engine", "generic"))
        self.fullscreen_input.setChecked(bool(game.get("fullscreen", False)))
        self._select(self.renderer_input, game.get("renderer", "auto"))
        self.workdir_input.setText(game.get("working_dir", ""))
        self.args_input.setText(shlex.join(game.get("args", [])))
        self.cover_input.setText(game.get("cover_path", ""))
        self.prefix_input.setText(game.get("prefix_path", ""))
        self.userdata_input.setText(game.get("userdata_path", ""))
        self.app_id_input.setText(game.get("app_id", ""))
        self.writable_input.setChecked(bool(game.get("writable_game_dir", False)))

    @staticmethod
    def _select(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _mark_platform_touched(self) -> None:
        self._platform_touched = True

    def _mark_engine_touched(self) -> None:
        self._engine_touched = True

    def _local_kind(self) -> str:
        return local_kind(self.exe_input.text().strip()) if self._install_local else ""

    def _on_exe_changed(self, text: str) -> None:
        exe = text.strip()
        kind = self._local_kind()
        self.local_notice.setText(self.tr_(f"dialog.local.{kind}") if kind else "")
        self.local_notice.setVisible(bool(kind))
        if hasattr(self, "save_button"):
            self.save_button.setText(self.tr_("action.install" if kind else "action.save"))
            self.save_button.setAccessibleName(self.save_button.text())
            # an archive or installer only needs a name: the pipeline finds the rest
            for row in range(self._form.rowCount()):
                item = self._form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                buddy = item.widget().buddy() if item and isinstance(item.widget(), QLabel) else None
                if buddy in self._exe_widgets:
                    self._form.setRowVisible(row, not kind)
            self.advanced_toggle.setVisible(not kind)
            if kind:
                self.advanced_toggle.setChecked(False)
            self.adjustSize()
        if not exe:
            return
        if not self._platform_touched:
            self._select(self.platform_input, infer_platform(exe))
        if not self._engine_touched:
            self._select(self.engine_input, infer_engine(exe))
        if not self.name_input.text().strip():
            self.name_input.setText(infer_name(exe))

    def _sync_profile(self) -> None:
        unreal = self.engine_input.currentData() == "unreal"
        self.fullscreen_input.setEnabled(unreal)
        self.renderer_input.setEnabled(unreal)
        self.runtime_input.setEnabled(self.platform_input.currentData() != "linux")

    def _toggle_advanced(self, shown: bool) -> None:
        self.advanced.setVisible(shown)
        self.adjustSize()

    # pickers -------------------------------------------------------------------------

    def _start_dir(self) -> str:
        exe = self.exe_input.text().strip()
        return str(Path(exe).parent) if exe else str(Path.home())

    def _pick_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.tr_("pick.exe"), self._start_dir())
        if path:
            self.exe_input.setText(path)

    def _pick_dir(self, target: QLineEdit) -> None:
        start = target.text().strip() or self._start_dir()
        path = QFileDialog.getExistingDirectory(self, self.tr_("pick.dir"), start)
        if path:
            target.setText(path)

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr_("pick.cover"), self._start_dir(), self.tr_("pick.images")
        )
        if path:
            self.cover_input.setText(path)

    # validation and save -------------------------------------------------------------

    def _parse_args(self) -> list[str] | None:
        try:
            return shlex.split(self.args_input.text())
        except ValueError as exc:
            self.args_error.setText(self.tr_("error.args", message=str(exc)))
            self.args_error.show()
            return None

    def _validate_args(self) -> None:
        if self._parse_args() is not None:
            self.args_error.hide()
            self.args_error.setText("")

    def _show_error(self, message: str) -> None:
        self.form_error.setText(message)
        self.form_error.show()

    def values(self) -> dict | None:
        """Return the service payload, or None after showing why it is not valid."""
        tr = self.tr_
        name = self.name_input.text().strip()
        exe = self.exe_input.text().strip()
        args = self._parse_args()
        if not name:
            self._show_error(tr("error.name"))
            return None
        if not exe:
            self._show_error(tr("error.exe"))
            return None
        if args is None:
            self._show_error(self.args_error.text())
            return None
        values: dict = {"name": name, "exe": exe, "args": args}
        optional = {
            "platform": self.platform_input.currentData(),
            "engine": self.engine_input.currentData(),
            "working_dir": self.workdir_input.text().strip(),
            "runtime_id": self.runtime_input.currentData(),
            "cover_path": self.cover_input.text().strip(),
            "prefix_path": self.prefix_input.text().strip(),
            "userdata_path": self.userdata_input.text().strip(),
            "app_id": self.app_id_input.text().strip(),
        }
        for key, value in optional.items():
            if self._editing and key in ("cover_path", "app_id"):
                values[key] = value  # clearing these is a valid edit
            elif value and value != "auto":
                values[key] = value
            elif key == "runtime_id" and value == "auto" and self._editing:
                values[key] = value
        if self.engine_input.currentData() == "unreal":
            values["fullscreen"] = self.fullscreen_input.isChecked()
            values["renderer"] = self.renderer_input.currentData()
        if self._editing or self.writable_input.isChecked():
            values["writable_game_dir"] = self.writable_input.isChecked()
        return values

    def _save(self) -> None:
        kind = self._local_kind()
        if kind and self._install_local is not None:
            self.form_error.hide()
            name = self.name_input.text().strip()
            try:
                self._install_local(self.exe_input.text().strip(), name)
            except Exception as exc:  # noqa: BLE001 - shown in the form
                self._show_error(str(exc) or type(exc).__name__)
                return
            self.accept()
            return
        values = self.values()
        if values is None:
            return
        self.form_error.hide()
        try:
            self._submit(values)
        except Exception as exc:  # noqa: BLE001 - service errors are shown in the form
            self._show_error(str(exc) or type(exc).__name__)
            return
        self.accept()


# --- shared report pieces --------------------------------------------------------------


class LogCard(QFrame):
    """A wrapped log card with Ajustar (wrap toggle) and Copiar on its bar."""

    def __init__(self, tr: Translator, text: str, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tr_ = tr
        self.setProperty("role", "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QFrame()
        bar.setProperty("role", "cardBar")
        bar_row = QHBoxLayout(bar)
        bar_row.setContentsMargins(12, 4, 6, 4)
        bar_row.addWidget(label(tr("diag.log"), "secondary"))
        bar_row.addStretch(1)
        self.wrap_button = button(tr("action.wrap"), "wrapLogButton", role="quiet")
        self.wrap_button.setCheckable(True)
        self.wrap_button.setChecked(True)
        self.wrap_button.toggled.connect(self._set_wrap)
        self.copy_button = button(tr("action.copy"), "copyLogButton", role="quiet")
        self.copy_button.clicked.connect(self._copy)
        bar_row.addWidget(self.wrap_button)
        bar_row.addWidget(self.copy_button)
        layout.addWidget(bar)

        lines = text.splitlines()[-LOG_LINE_LIMIT:]
        self.view = QPlainTextEdit("\n".join(lines) if lines else tr("diag.no_log"))
        self.view.setObjectName("logView")
        self.view.setAccessibleName(tr("diag.log"))
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.view.setMinimumHeight(180)
        layout.addWidget(self.view, 1)
        self._text = "\n".join(lines)
        if path:
            path_label = label(path, "secondary", selectable=True)
            path_label.setContentsMargins(12, 6, 12, 8)
            layout.addWidget(path_label)

    def _set_wrap(self, wrapped: bool) -> None:
        mode = (QPlainTextEdit.LineWrapMode.WidgetWidth if wrapped
                else QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setLineWrapMode(mode)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._text)
        copy_feedback(self.copy_button, self.tr_)


ACTION_TEXT = {"repair_sandbox": "action.repair"}
CHECK_NAMES = {"sandbox": "check.sandbox", "portal": "check.portal"}


def check_name(tr: Translator, name: str) -> str:
    """Words for a check's machine name ('portal' reads as Portal de documentos)."""
    key = CHECK_NAMES.get(name.strip().casefold())
    return tr(key) if key else name


def checks_widget(tr: Translator, checks: list[dict],
                  on_action: Callable[[str, Callable[[str, bool], None]], None] | None = None
                  ) -> QWidget:
    """Checks as row tiles: a state dot and word, the name, the detail, and the check's action."""
    from gamedock.ui import tokens
    from gamedock.ui.widgets import StatusDot, push

    box = QWidget()
    box.setProperty("role", "clear")
    grid = QVBoxLayout(box)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(6)
    for check in checks:
        tile = QFrame()
        tile.setProperty("role", "row")
        row = QHBoxLayout(tile)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)
        passed = bool(check.get("passed"))
        dot = StatusDot()
        dot.set_color(tokens.OK if passed else tokens.FAIL)
        state = label(tr("diag.passed" if passed else "diag.failed"), "secondary", wrap=False)
        state.setObjectName("checkState")
        if not passed:
            state.setStyleSheet(f"color: {tokens.FAIL};")
        state.setMinimumWidth(72)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(check_name(tr, str(check.get("name", "")))))
        detail = str(check.get("detail", ""))
        if detail:
            text.addWidget(label(detail, "secondary", selectable=True))
        row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(state, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(text, 1)
        dot.setContentsMargins(0, 4, 0, 0)
        action = str(check.get("action") or "")
        if action and not passed and on_action is not None and action in ACTION_TEXT:
            run = push(tr(ACTION_TEXT[action]), "checkActionButton", icon_name="repair",
                       icon_color=tokens.TEXT_2)
            run.setProperty("action", action)
            result = label("", "secondary")
            result.setObjectName("checkActionResult")
            result.hide()
            text.addWidget(result)

            def report(message: str, ok: bool, out=result, button=run, mark=dot,
                       word=state) -> None:
                if not shiboken6.isValid(out):
                    return
                out.setText(message)
                out.setStyleSheet("" if ok else f"color: {tokens.FAIL};")
                out.show()
                button.setEnabled(not ok)
                if ok:
                    mark.set_color(tokens.OK)
                    word.setText(tr("diag.passed"))
                    word.setStyleSheet("")

            def run_action(_checked=False, a=action, rep=report, button=run) -> None:
                button.setEnabled(False)
                on_action(a, rep)

            run.clicked.connect(run_action)
            row.addWidget(run, 0, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(tile)
    return box


class ReportDialog(BaseDialog):
    """Named checks plus an optional bounded log, for diagnostics and preparation."""

    def __init__(
        self,
        name: str,
        title: str,
        tr: Translator,
        checks: list[dict],
        log_tail: str,
        log_path: str,
        message: str = "",
        parent: QWidget | None = None,
        on_action: Callable[[str, Callable[[str, bool], None]], None] | None = None,
    ) -> None:
        super().__init__(name, title, parent)
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(title, "title"))
        if message:
            layout.addWidget(label(message, selectable=True))
        if checks:
            layout.addWidget(label(tr("diag.checks"), "section"))
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(checks_widget(tr, checks, on_action))
            scroll.setMinimumHeight(min(260, 60 * len(checks)))
            layout.addWidget(scroll)
        self.log_card = LogCard(tr, log_tail, log_path)
        layout.addWidget(self.log_card, 1)
        close = button(tr("action.close"), "closeReportButton")
        close.clicked.connect(self.accept)
        layout.addLayout(footer(close))


class DesktopResultDialog(BaseDialog):
    def __init__(self, tr: Translator, result: dict, parent: QWidget | None = None) -> None:
        super().__init__("desktopResultDialog", tr("desktop.title"), parent)
        self.tr_ = tr
        self.setMinimumWidth(620)
        paths = [str(p) for p in result.get("paths", [])]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(label(tr("desktop.title"), "title"))
        layout.addWidget(label(tr("desktop.written"), "section"))
        for path in paths:
            layout.addWidget(label(path, selectable=True))
        trusted = bool(result.get("trusted"))
        trust = label(tr("desktop.trusted" if trusted else "desktop.untrusted"),
                      "secondary" if trusted else "error")
        trust.setObjectName("desktopTrust")
        layout.addWidget(trust)
        warnings = [str(w) for w in result.get("warnings", [])]
        if warnings:
            layout.addWidget(label(tr("desktop.warnings"), "section"))
            for warning in warnings:
                layout.addWidget(label(warning, "secondary", selectable=True))
        self._paths = "\n".join(paths)
        copy = button(tr("action.copy"), "copyPathsButton")
        copy.clicked.connect(self._copy)
        close = button(tr("action.close"), "closeDesktopButton", role="primary")
        close.clicked.connect(self.accept)
        layout.addSpacing(6)
        layout.addLayout(footer(copy, close))
        self._copy_button = copy

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._paths)
        copy_feedback(self._copy_button, self.tr_)


# --- settings and help -----------------------------------------------------------------


class SettingsDialog(BaseDialog):
    """Detected runtimes (refreshed through ``load_runtimes``) and the data folder."""

    def __init__(
        self,
        tr: Translator,
        data_dir: str,
        load_runtimes: Callable[[Callable[[list[dict]], None], Callable[[str], None]], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("settingsDialog", tr("settings.title"), parent)
        self.tr_ = tr
        self._load_runtimes = load_runtimes
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(tr("settings.title"), "title"))
        tabs = QTabWidget()
        tabs.setObjectName("settingsTabs")

        runtimes_page = QWidget()
        runtimes_layout = QVBoxLayout(runtimes_page)
        runtimes_layout.setContentsMargins(16, 16, 16, 16)
        top = QHBoxLayout()
        self.runtime_state = label(tr("runtime.loading"), "secondary")
        self.runtime_state.setObjectName("runtimeState")
        top.addWidget(self.runtime_state, 1)
        self.refresh_button = button(tr("action.refresh"), "refreshRuntimesButton")
        self.refresh_button.clicked.connect(self.refresh)
        top.addWidget(self.refresh_button)
        runtimes_layout.addLayout(top)
        self.runtime_rows = QVBoxLayout()
        self.runtime_rows.setSpacing(10)
        rows_host = QWidget()
        rows_host.setLayout(self.runtime_rows)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(rows_host)
        runtimes_layout.addWidget(scroll, 1)
        tabs.addTab(runtimes_page, tr("settings.runtimes"))

        data_page = QWidget()
        data_layout = QVBoxLayout(data_page)
        data_layout.setContentsMargins(16, 16, 16, 16)
        data_layout.addWidget(label(tr("settings.data_dir"), "section"))
        data_row = QHBoxLayout()
        data_label = label(data_dir, selectable=True)
        data_label.setObjectName("dataDirLabel")
        data_row.addWidget(data_label, 1)
        self._data_dir = data_dir
        self._copy_button = button(tr("action.copy"), "copyDataDirButton")
        self._copy_button.clicked.connect(self._copy)
        data_row.addWidget(self._copy_button)
        data_layout.addLayout(data_row)
        data_layout.addStretch(1)
        tabs.addTab(data_page, tr("settings.data"))
        layout.addWidget(tabs, 1)

        close = button(tr("action.close"), "closeSettingsButton")
        close.clicked.connect(self.accept)
        layout.addLayout(footer(close))
        self.refresh()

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
        self._clear_rows()
        self.refresh_button.setEnabled(True)
        if not runtimes:
            self.runtime_state.setText(tr("runtime.none"))
            return
        self.runtime_state.setText(tr("runtime.count", count=len(runtimes)))
        for runtime in runtimes:
            card = QFrame()
            card.setProperty("role", "card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 14, 10)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(label(f"{runtime.get('name', runtime.get('id', ''))}"))
            text.addWidget(label(f"{runtime.get('backend', '')}  {runtime.get('proton_path', '')}",
                                 "secondary", selectable=True))
            row.addLayout(text, 1)
            available = bool(runtime.get("available"))
            state = label(tr("runtime.available" if available else "runtime.unavailable"),
                          "pill", wrap=False)
            state.setProperty("state", "prepared" if available else "new")
            row.addWidget(state, 0, Qt.AlignmentFlag.AlignVCenter)
            self.runtime_rows.addWidget(card)
        self.runtime_rows.addStretch(1)

    def _show_error(self, message: str) -> None:
        self.refresh_button.setEnabled(True)
        self.runtime_state.setText(self.tr_("op.error", message=message))
        self.runtime_state.setProperty("role", "error")

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._data_dir)
        copy_feedback(self._copy_button, self.tr_)


class HelpDialog(BaseDialog):
    TOPICS = ("prepare", "play", "proton", "profile", "desktop")

    def __init__(self, tr: Translator, parent: QWidget | None = None) -> None:
        super().__init__("helpDialog", tr("help.title"), parent)
        self.resize(640, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(tr("help.title"), "title"))
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 8, 0)
        body_layout.setSpacing(6)
        for topic in self.TOPICS:
            body_layout.addWidget(label(tr(f"help.{topic}.title"), "section"))
            body_layout.addWidget(label(tr(f"help.{topic}.body")))
            body_layout.addSpacing(10)
        body_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        close = button(tr("action.close"), "closeHelpButton", role="primary")
        close.clicked.connect(self.accept)
        layout.addLayout(footer(close))
