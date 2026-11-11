"""Software: the runners and translation layers that run the games (#13). Owned by the #13 child.

Slots (base for #12 and #13): the window mounts ``SoftwarePage`` as its own page and shows the
Software entry in the sidebar only when ``SoftwarePage.READY`` is true; the game page (#12) mounts
``GameSoftwareSection`` and calls ``refresh(game)`` whenever the record changes. Keep both constructor
signatures and ``refresh``: the two children build on them.

Every service read runs on the widget's own :class:`TaskRunner`; results arrive on the GUI thread.
"""
from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import fonts
from gamedock.ui import tokens as t
from gamedock.ui.software_strings import STRINGS, SoftwareText, short_version
from gamedock.ui.widgets import ElideLabel, StatusDot, icon_button, push
from gamedock.ui.workers import UNSUPPORTED, TaskRunner, guarded, supports

STATE_COLOR = {"ready": t.OK, "incomplete": t.TEXT_3, "runtime_missing": t.FAIL}


def _label(text: str, role: str = "", *, name: str = "", wrap: bool = False,
           selectable: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    if role:
        widget.setProperty("role", role)
    if name:
        widget.setObjectName(name)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def _fit_value(widget: QLabel) -> QLabel:
    """A wrapped value that takes the column it is given: it never asks the page for more width."""
    widget.setWordWrap(True)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    widget.setMinimumWidth(40)
    return widget


class _ElideCombo(QComboBox):
    """A combo whose closed text ends in an ellipsis when its field is narrower than the text."""

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        option.currentText = self.fontMetrics().elidedText(option.currentText, Qt.TextElideMode.ElideRight,
                                                           max(0, field.width()))
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


def _hairline() -> QFrame:
    line = QFrame()
    line.setProperty("role", "hairline")
    return line


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def _named_with_version(dep: dict) -> bool:
    version = str(dep.get("version") or "")
    base = version[:-2] if version.endswith(".0") else version
    return not version or base in str(dep.get("name") or "")


def runner_state(runner: dict) -> str:
    return "ready" if runner.get("available") else (runner.get("reason") or "incomplete")


class SoftwarePage(QWidget):
    """Every runner (Proton, Wine) and translation layer (DXVK, VKD3D-Proton) installed, with versions."""

    READY = True  # the sidebar entry shows: the page has content (#13)

    COLUMNS = ("runner", "version", "wine", "dxvk", "vkd3d", "games", "state")

    def __init__(self, service, language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("softwarePage")
        self.service = service
        self.language = language
        self.text = SoftwareText(language)
        self.tasks = TaskRunner(self, max_threads=1)
        self.inventory: dict | None = None
        self.details: dict[str, QWidget] = {}
        self._build()

    # --- layout ------------------------------------------------------------------------

    def _build(self) -> None:
        text = self.text
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("softwareScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setProperty("role", "clear")
        column = QVBoxLayout(body)
        column.setContentsMargins(40, 4, 40, 24)
        column.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.state_label = _label(text("sw.loading"), "secondary", name="softwareState")
        top.addWidget(self.state_label, 1)
        self.top_actions = top
        self.more_button = push(text("sw.more"), "softwareMoreButton", icon_name="download",
                                icon_color=t.TEXT_2)
        self.more_button.setCheckable(True)
        self.more_button.setVisible(supports(self.service, "runner_releases")
                                    and supports(self.service, "install_runner"))
        top.addWidget(self.more_button)
        self.refresh_button = icon_button("refresh", "softwareRefreshButton", text("sw.refresh"))
        self.refresh_button.clicked.connect(self.refresh)
        top.addWidget(self.refresh_button)
        column.addLayout(top)

        self.message = _label("", "message", name="softwareMessage", wrap=True, selectable=True)
        self.message.hide()
        column.addWidget(self.message)
        self.more = MoreVersions(self.service, self.text, self)
        self.more.hide()
        self.more.installed.connect(lambda _runner: self.refresh())
        self.more_button.toggled.connect(self._toggle_more)
        column.addWidget(self.more)

        self.runners_title = _label(text("sw.runners"), "section", name="softwareRunnersTitle")
        column.addWidget(self.runners_title)
        self.table = QFrame()
        self.table.setObjectName("softwareRunnerTable")
        self.table.setProperty("role", "card")
        self.grid = QGridLayout(self.table)
        self.grid.setContentsMargins(16, 6, 8, 6)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(0)
        column.addWidget(self.table)
        column.addSpacing(14)

        self.layers_title = _label(text("sw.layers"), "section", name="softwareLayersTitle")
        column.addWidget(self.layers_title)
        self.layers_box = QVBoxLayout()
        self.layers_box.setSpacing(6)
        column.addLayout(self.layers_box)
        self.column = column
        column.addStretch(1)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll)
        for widget in (self.runners_title, self.table, self.layers_title):
            widget.hide()

    def _toggle_more(self, on: bool) -> None:
        self.more.setVisible(on)
        if on:
            self.more.load()

    # --- data --------------------------------------------------------------------------

    def refresh(self) -> None:
        """Re-read what is installed (the window calls it each time the page is shown)."""
        if self.tasks.is_busy("inventory"):
            return
        if not supports(self.service, "software_inventory"):
            self._show_message(self.text("sw.unsupported"))
            return
        self.refresh_button.setEnabled(False)
        if self.inventory is None:
            self.state_label.setText(self.text("sw.loading"))
        self.tasks.start("inventory", guarded(lambda: self.service.software_inventory()),
                         self._loaded, self._failed)

    def _loaded(self, result: Any) -> None:
        self.refresh_button.setEnabled(True)
        if result is UNSUPPORTED or not isinstance(result, dict):
            self._show_message(self.text("sw.unsupported"))
            return
        self.inventory = result
        self.message.hide()
        self._render(result)

    def _failed(self, message: str) -> None:
        self.refresh_button.setEnabled(True)
        self._show_message(self.text("sw.error", message=message))

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.setProperty("tone", "error")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.show()
        if self.inventory is None:
            self.state_label.setText("")

    # --- render ------------------------------------------------------------------------

    def _render(self, inventory: dict) -> None:
        text = self.text
        runners = list(inventory.get("runners") or [])
        ready = sum(1 for r in runners if r.get("available"))
        summary = f"{text.count('sw.runners', len(runners))} · {text.count('sw.ready', ready)}"
        self.state_label.setText(summary if runners else "")
        notes = [text("sw.unmatched", name=g.get("name", ""), runtime=g.get("runtime_id", ""))
                 for g in inventory.get("unmatched") or []]
        if not runners:
            notes.insert(0, text("sw.empty"))
        if notes:
            self.message.setText("\n".join(notes))
            self.message.setProperty("tone", "")
            self.message.style().unpolish(self.message)
            self.message.style().polish(self.message)
            self.message.show()
        self._render_runners(runners)
        self._render_layers(list(inventory.get("layers") or []), runners)

    def _render_runners(self, runners: list[dict]) -> None:
        text = self.text
        _clear(self.grid)
        self.details = {}
        self.table.setVisible(bool(runners))
        self.runners_title.setVisible(bool(runners))
        if not runners:
            return
        for col, key in enumerate(self.COLUMNS):
            head = _label(text(f"col.{key}"), "caption")
            head.setMinimumHeight(32)
            self.grid.addWidget(head, 0, col)
        self.grid.setColumnStretch(self.COLUMNS.index("games"), 1)
        for key, width in (("runner", 230), ("wine", 56), ("dxvk", 84), ("vkd3d", 96), ("state", 120)):
            self.grid.setColumnMinimumWidth(self.COLUMNS.index(key), width)
        row = 1
        for runner in runners:
            self.grid.addWidget(_hairline(), row, 0, 1, len(self.COLUMNS) + 1)
            row += 1
            self._runner_row(runner, row)
            row += 1
            details = self._runner_details(runner)
            self.grid.addWidget(details, row, 0, 1, len(self.COLUMNS) + 1)
            row += 1

    def _runner_row(self, runner: dict, row: int) -> None:
        text = self.text
        rid = runner.get("id", "")
        name_box = QWidget()
        name_box.setProperty("role", "clear")
        name_box.setObjectName(f"runnerRow:{rid}")
        lines = QVBoxLayout(name_box)
        lines.setContentsMargins(0, 8, 0, 8)
        lines.setSpacing(1)
        name = ElideLabel(runner.get("name") or rid)
        name.setFont(fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold))
        lines.addWidget(name)
        where = text("where.compat") if runner.get("source") == "compatibilitytools.d" else ""
        place = text(f"where.{runner.get('backend', 'native')}")
        default = text("where.default") if runner.get("default") else ""  # #13: the Settings default
        caption = _label(" · ".join(p for p in (place, where, default) if p), "caption")
        caption.setObjectName("runnerCell:place")
        lines.addWidget(caption)
        self.grid.addWidget(name_box, row, 0)

        values = {"version": runner.get("version", ""), "wine": runner.get("wine", ""),
                  "dxvk": short_version(runner.get("dxvk", "")), "vkd3d": short_version(runner.get("vkd3d", ""))}
        for key, value in values.items():
            cell = _label(value, "secondary")
            cell.setFont(fonts.numeric_font(t.SECONDARY_PX))
            cell.setObjectName(f"runnerCell:{key}")
            full = runner.get(key, "")
            if full and full != value:
                cell.setToolTip(full)
            self.grid.addWidget(cell, row, self.COLUMNS.index(key))

        games = runner.get("games") or []
        # #13: games that follow the default carry no mark (its row says «Por defecto»); a game's own runner does
        names = [g.get("name", "") if g.get("auto") else text("games.own", name=g.get("name", "")) for g in games]
        games_cell = ElideLabel(", ".join(names) if names else text("games.none"))
        games_cell.setProperty("role", "secondary" if names else "muted")
        games_cell.setObjectName("runnerCell:games")
        games_cell.setToolTip("\n".join(names))
        self.grid.addWidget(games_cell, row, self.COLUMNS.index("games"))

        state = runner_state(runner)
        state_box = QWidget()
        state_box.setProperty("role", "clear")
        state_row = QHBoxLayout(state_box)
        state_row.setContentsMargins(0, 0, 0, 0)
        state_row.setSpacing(4)
        dot = StatusDot()
        dot.set_color(STATE_COLOR.get(state, t.TEXT_3))
        state_row.addWidget(dot)
        word = _label(text(f"state.{state}"), "secondary", name="runnerCell:state")
        state_row.addWidget(word)
        state_row.addStretch(1)
        self.grid.addWidget(state_box, row, self.COLUMNS.index("state"))

        info = icon_button("info", f"runnerInfo:{rid}", text("sw.info"), size=28)
        info.setCheckable(True)
        info.toggled.connect(lambda on, key=rid: self.details[key].setVisible(on))
        self.grid.addWidget(info, row, len(self.COLUMNS), Qt.AlignmentFlag.AlignVCenter)

    def _runner_details(self, runner: dict) -> QWidget:
        text = self.text
        box = QWidget()
        box.setProperty("role", "clear")
        box.setObjectName(f"runnerDetails:{runner.get('id', '')}")
        lines = QVBoxLayout(box)
        lines.setContentsMargins(0, 0, 0, 10)
        lines.setSpacing(2)
        state = runner_state(runner)
        if state == "incomplete":
            lines.addWidget(_label(text("detail.incomplete"), "secondary", wrap=True))
        elif state == "runtime_missing":
            lines.addWidget(_label(text("detail.runtime_missing", runtime=runner.get("runtime", "")),
                                   "secondary", wrap=True))
        lines.addWidget(_label(text("detail.path", path=runner.get("path", "")), "caption", selectable=True))
        if runner.get("runtime"):
            lines.addWidget(_label(text("detail.runtime", runtime=runner["runtime"]), "caption"))
        if runner.get("nvapi"):
            lines.addWidget(_label(text("detail.nvapi", version=runner["nvapi"]), "caption"))
        if state == "ready":
            lines.addWidget(_label(text("detail.read"), "caption"))
        box.hide()
        self.details[runner.get("id", "")] = box
        return box

    def _render_layers(self, layers: list[dict], runners: list[dict]) -> None:
        text = self.text
        _clear(self.layers_box)
        self.layers_title.setVisible(bool(layers))
        names = {r.get("id"): r.get("name", "") for r in runners}
        for layer in layers:
            lid = layer.get("id", "")
            card = QFrame()
            card.setProperty("role", "row")
            card.setObjectName(f"layerRow:{lid}")
            box = QVBoxLayout(card)
            box.setContentsMargins(16, 8, 8, 8)
            box.setSpacing(2)
            line = QHBoxLayout()
            line.setSpacing(12)
            title = _label(layer.get("name", lid))
            title.setFont(fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold))
            title.setMinimumWidth(130)
            line.addWidget(title)
            covers = _label(text(f"layer.{lid}") if lid in ("dxvk", "vkd3d") else "", "secondary")
            covers.setMinimumWidth(240)
            line.addWidget(covers)
            versions = [text("layer.in", version=short_version(v), runner=names.get(r, r))
                        for r, v in (layer.get("versions") or {}).items()]
            where = ElideLabel("; ".join(versions) if versions else text("layer.none"))
            where.setProperty("role", "muted")
            where.setObjectName(f"layerVersions:{lid}")
            where.setFont(fonts.numeric_font(t.SECONDARY_PX))
            where.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            line.addWidget(where, 1)
            info = icon_button("info", f"layerInfo:{lid}", text("sw.info"), size=28)
            info.setCheckable(True)
            line.addWidget(info)
            box.addLayout(line)
            detail = _label(text(f"layer.{lid}.info") if lid in ("dxvk", "vkd3d") else "", "caption", wrap=True)
            detail.setObjectName(f"layerDetails:{lid}")
            detail.hide()
            info.toggled.connect(detail.setVisible)
            box.addWidget(detail)
            self.layers_box.addWidget(card)


class _Bridge(QObject):
    snapshot = Signal(str, object)  # release tag, progress dict (from the install worker)


class MoreVersions(QFrame):
    """GE-Proton releases behind the page's "Más versiones" button: list, install, progress, cancel.

    Listing reads only GitHub's release list; a download starts only from a row's Instalar click.
    Progress arrives from the worker through a queued signal; Cancelar sets that install's Event.
    """

    installed = Signal(dict)

    def __init__(self, service, text: SoftwareText, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("softwareMoreVersions")
        self.setProperty("role", "card")
        self.service = service
        self.text = text
        self.tasks = TaskRunner(self, max_threads=2)
        self.releases: list[dict] | None = None
        self.rows: dict[str, dict[str, QWidget]] = {}
        self.cancels: dict[str, threading.Event] = {}
        self.installing = ""
        self._bridge = _Bridge(self)
        self._bridge.snapshot.connect(self._on_progress)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 12, 12)
        box.setSpacing(8)
        self.hint = _label(text("more.loading"), "secondary", name="moreVersionsHint", wrap=True)
        box.addWidget(self.hint)
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(0)
        box.addLayout(self.list_box)
        self.status = _fit_value(_label("", "caption", name="moreVersionsStatus", wrap=True, selectable=True))
        self.status.hide()
        box.addWidget(self.status)

    def load(self) -> None:
        if self.releases is not None or self.tasks.is_busy("releases"):
            return
        self.hint.setText(self.text("more.loading"))
        self.tasks.start("releases", lambda: self.service.runner_releases(), self._listed, self._list_failed)

    def _listed(self, releases: Any) -> None:
        self.releases = list(releases or [])
        target = next((r.get("target") for r in self.releases if r.get("target")), "")
        if not self.releases:
            self.hint.setText(self.text("more.none"))
        else:
            self.hint.setText(self.text("more.hint", path=target) if target else self.text("more.hint.nowhere"))
        self._render()

    def _list_failed(self, message: str) -> None:
        self.releases = None
        self.hint.setText(self.text("more.error", message=message))

    def _render(self) -> None:
        text = self.text
        _clear(self.list_box)
        self.rows = {}
        for index, release in enumerate(self.releases or []):
            tag = release.get("tag", "")
            if index:
                self.list_box.addWidget(_hairline())
            row = QWidget()
            row.setProperty("role", "clear")
            row.setObjectName(f"release:{tag}")
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 6, 0, 6)
            line.setSpacing(12)
            name = _label(tag)
            name.setFont(fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold))
            name.setMinimumWidth(170)
            line.addWidget(name)
            facts = [release.get("date", ""), text.size(release.get("size"))]
            if release.get("prerelease"):
                facts.append(text("more.prerelease"))
            meta = _label(" · ".join(f for f in facts if f), "muted")
            meta.setFont(fonts.numeric_font(t.SECONDARY_PX))
            line.addWidget(meta)
            phase = _label("", "secondary", name=f"releasePhase:{tag}")
            line.addWidget(phase, 1)
            bar = QProgressBar()
            bar.setObjectName(f"releaseProgress:{tag}")
            bar.setProperty("role", "thin")
            bar.setTextVisible(False)
            bar.setFixedWidth(160)
            bar.setRange(0, 1000)
            bar.hide()
            line.addWidget(bar)
            install = push(text("more.install"), f"releaseInstall:{tag}", height=30)
            install.clicked.connect(lambda _=False, r=release: self.install(r))
            cancel = push(text("more.cancel"), f"releaseCancel:{tag}", role="quiet", height=30)
            cancel.clicked.connect(lambda _=False, key=tag: self.cancel(key))
            cancel.hide()
            done = _label(text("more.installed"), "muted", name=f"releaseInstalled:{tag}")
            line.addWidget(install)
            line.addWidget(cancel)
            line.addWidget(done)
            installed = bool(release.get("installed"))
            install.setVisible(not installed)
            install.setEnabled(not self.installing and bool(release.get("target")))
            done.setVisible(installed)
            self.rows[tag] = {"install": install, "cancel": cancel, "bar": bar, "phase": phase, "done": done}
            self.list_box.addWidget(row)

    def install(self, release: dict) -> None:
        tag = release.get("tag", "")
        if self.installing or tag not in self.rows:
            return
        self.installing = tag
        cancel = threading.Event()
        self.cancels[tag] = cancel
        widgets = self.rows[tag]
        for other in self.rows.values():
            other["install"].setEnabled(False)
        widgets["install"].hide()
        widgets["cancel"].show()
        widgets["bar"].setValue(0)
        widgets["bar"].show()
        widgets["phase"].setText(self.text("more.phase.verify"))
        self.status.hide()
        emit = self._bridge.snapshot.emit
        self.tasks.start(f"install:{tag}",
                         lambda: self.service.install_runner(tag, progress=lambda snap: emit(tag, snap),
                                                             cancel=cancel),
                         lambda runner: self._installed(tag, runner),
                         lambda message: self._install_failed(tag, message))

    def cancel(self, tag: str) -> None:
        if tag in self.cancels:
            self.cancels[tag].set()
            self.rows[tag]["cancel"].setEnabled(False)

    def _on_progress(self, tag: str, snap: object) -> None:
        widgets = self.rows.get(tag)
        if widgets is None or not isinstance(snap, dict):
            return
        phase = snap.get("phase", "")
        done, total = int(snap.get("done") or 0), int(snap.get("total") or 0)
        if phase == "download":
            widgets["phase"].setText(self.text("more.phase.download", done=self.text.size(done),
                                               total=self.text.size(total)))
            widgets["bar"].setValue(int(1000 * done / total) if total else 0)
        elif phase in ("verify", "extract", "done"):
            widgets["phase"].setText(self.text(f"more.phase.{phase}"))
            if phase == "extract" and total:
                widgets["bar"].setValue(int(1000 * done / total))

    def _finish(self, tag: str) -> None:
        self.installing = ""
        self.cancels.pop(tag, None)

    def _installed(self, tag: str, runner: Any) -> None:
        self._finish(tag)
        for release in self.releases or []:
            if release.get("tag") == tag:
                release["installed"] = True
        self._render()
        name = runner.get("name", tag) if isinstance(runner, dict) else tag
        self._set_status(self.text("more.done", name=name))
        if isinstance(runner, dict):
            self.installed.emit(runner)

    def _install_failed(self, tag: str, message: str) -> None:
        self._finish(tag)
        self._render()
        if message == "Cancelado":
            self._set_status(self.text("more.cancelled", tag=tag))
        else:
            self._set_status(self.text("more.failed", tag=tag, message=message), error=True)

    def _set_status(self, message: str, *, error: bool = False) -> None:
        self.status.setText(message)
        self.status.setProperty("role", "error" if error else "secondary")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.show()


class GameSoftwareSection(QWidget):
    """One game's software on its page: runner, renderer, translation layers, prefix dependencies.

    Hidden until the first read arrives. Choosing a runner or a renderer saves it to the record with
    ``set_game_software`` (the next Jugar and Preparar read it) and emits ``record_changed`` with the
    saved record, so the page hosting the section can redraw its facts line.
    """

    record_changed = Signal(dict)

    DEPS_SHOWN = 3

    def __init__(self, service, game_id: str, language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("gameSoftwareSection")
        self.service = service
        self.game_id = game_id
        self.language = language
        self.text = SoftwareText(language)
        self.tasks = TaskRunner(self, max_threads=1)
        self.info: dict | None = None
        self._again = False
        self._build()
        self.hide()  # nothing to show until the first read arrives

    # --- layout ------------------------------------------------------------------------

    def _build(self) -> None:
        text = self.text
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = _label(text("game.title"), "section", name="gameSoftwareTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.info_button = icon_button("info", "gameSoftwareInfo", text("sw.info"), size=28)
        self.info_button.setCheckable(True)
        head.addWidget(self.info_button)
        outer.addLayout(head)

        self.panel = QFrame()
        self.panel.setObjectName("gameSoftwarePanel")
        self.panel.setProperty("role", "panel")
        self.grid = QGridLayout(self.panel)
        self.grid.setContentsMargins(16, 12, 16, 12)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)  # the labels column is as wide as its longest label
        outer.addWidget(self.panel)

        self.linux_label = _fit_value(_label(text("game.linux"), "secondary", name="gameSoftwareLinux", wrap=True))
        self.runner_combo = self._combo("gameRunnerCombo", text("game.runner"))
        self.runner_combo.activated.connect(self._runner_chosen)
        self.layers_label = _fit_value(_label("", "caption", name="gameSoftwareLayers"))
        self.renderer_combo = self._combo("gameRendererCombo", text("game.renderer"))
        self.renderer_combo.activated.connect(self._renderer_chosen)
        self.renderer_fixed = _label(text("game.renderer.fixed"), "secondary", name="gameRendererFixed")
        self.d3d_label = _fit_value(_label("", "secondary", name="gameSoftwareDirect3D", wrap=True))
        self.prefix_label = _fit_value(_label("", "secondary", name="gameSoftwarePrefix", wrap=True))
        self.deps_label = _fit_value(_label("", "secondary", name="gameSoftwareDeps", wrap=True))
        self.dlls_label = _fit_value(_label("", "caption", name="gameSoftwareDlls", wrap=True))
        self.details = _fit_value(_label("", "caption", name="gameSoftwareDetails", wrap=True, selectable=True))
        self.details.hide()
        self.info_button.toggled.connect(self.details.setVisible)
        self.status = _label("", "caption", name="gameSoftwareStatus", wrap=True)
        self.status.hide()

        runner_box = self._stack(self.runner_combo, self.layers_label)
        renderer_box = self._stack(self.renderer_combo, self.renderer_fixed)
        deps_box = self._stack(self.deps_label, self.dlls_label, self.details)
        self.rows: dict[str, tuple[QLabel, QWidget]] = {}
        for index, (key, widget) in enumerate((
                ("linux", self.linux_label), ("runner", runner_box), ("renderer", renderer_box),
                ("direct3d", self.d3d_label), ("prefix", self.prefix_label), ("deps", deps_box))):
            name = _label("" if key == "linux" else text(f"game.{key}"), "muted")
            name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            name.setContentsMargins(0, 8 if key in ("runner", "renderer") else 0, 0, 0)
            self.grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(widget, index, 1)
            self.rows[key] = (name, widget)
        outer.addWidget(self.status)

    def _combo(self, name: str, accessible: str) -> QComboBox:
        combo = _ElideCombo()
        combo.setObjectName(name)
        combo.setAccessibleName(accessible)
        combo.setMinimumHeight(t.CONTROL_H)
        combo.setMaximumWidth(420)
        # the column decides the width, not the longest choice; a long one ends in an ellipsis
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        combo.currentIndexChanged.connect(lambda _i, c=combo: c.setToolTip(c.currentText()))
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return combo

    @staticmethod
    def _stack(*widgets: QWidget) -> QWidget:
        box = QWidget()
        box.setProperty("role", "clear")
        lines = QVBoxLayout(box)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(4)
        for widget in widgets:
            lines.addWidget(widget)
        return box

    def _show_row(self, key: str, visible: bool) -> None:
        name, widget = self.rows[key]
        name.setVisible(visible)
        widget.setVisible(visible)

    # --- data --------------------------------------------------------------------------

    def refresh(self, game: dict) -> None:
        """The game page calls this with the current record whenever it changes."""
        new_id = str(game.get("id") or self.game_id)
        if new_id != self.game_id:
            self.info = None
            self.hide()
        self.game_id = new_id
        if not supports(self.service, "game_software"):
            return
        if self.tasks.is_busy("read"):
            self._again = True
            return
        game_id = self.game_id
        self.tasks.start("read", guarded(lambda: self.service.game_software(game_id)),
                         lambda result: self._loaded(game_id, result), self._failed)

    def _loaded(self, game_id: str, result: Any) -> None:
        if self._again:
            self._again = False
            self.refresh({"id": self.game_id})
            if game_id != self.game_id:
                return
        if result is UNSUPPORTED or not isinstance(result, dict) or game_id != self.game_id:
            return
        self.info = result
        self._render(result)
        self.show()

    def _failed(self, message: str) -> None:
        self._again = False
        self._set_status(self.text("game.error", message=message), error=True)
        self.show()

    def _set_status(self, message: str, *, error: bool = False) -> None:
        self.status.setText(message)
        self.status.setProperty("role", "error" if error else "caption")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setVisible(bool(message))

    # --- render ------------------------------------------------------------------------

    def _render(self, info: dict) -> None:
        windows = info.get("platform") == "windows"
        self._show_row("linux", not windows)
        for key in ("runner", "renderer", "prefix", "deps"):
            self._show_row(key, windows)
        self.info_button.setVisible(windows)
        self._render_direct3d(info.get("direct3d") or {})
        if not windows:
            return
        self._render_runner(info)
        self._render_renderer(info)
        self._render_prefix(info.get("prefix") or {})

    def _render_runner(self, info: dict) -> None:
        text = self.text
        combo = self.runner_combo
        combo.blockSignals(True)
        combo.clear()
        current = info.get("runner") or {}
        auto_name = current.get("name", "") if info.get("auto") else ""
        if info.get("auto") and not current:
            combo.addItem(text("game.auto.none"), "auto")
        else:
            first = next((r for r in info.get("runners") or [] if r.get("available")), None)
            combo.addItem(text("game.auto"), "auto")  # «Por defecto»: the runner chosen in Settings
            auto_name = auto_name or (info.get("default") or {}).get("name") or (first or {}).get("name", "")
        model = combo.model()
        for runner in info.get("runners") or []:
            label = runner.get("name", runner.get("id", ""))
            if not runner.get("available"):
                label = text("game.runner.gone", name=label)
            combo.addItem(label, runner.get("id"))
            version = runner.get("version") or ""
            if version and version != runner.get("name"):  # the version on hover, not in the closed field
                combo.setItemData(combo.count() - 1, version, Qt.ItemDataRole.ToolTipRole)
            if not runner.get("available") and isinstance(model, QStandardItemModel):
                model.item(combo.count() - 1).setEnabled(False)
        index = combo.findData("auto" if info.get("auto") else info.get("runtime_id"))
        combo.setCurrentIndex(max(0, index))
        combo.blockSignals(False)
        if current:
            versions = {"wine": current.get("wine") or "?", "dxvk": short_version(current.get("dxvk", "")) or "?",
                        "vkd3d": short_version(current.get("vkd3d", "")) or "?"}
            if info.get("auto") and auto_name:  # say which runner Por defecto resolves to
                self.layers_label.setText(text("game.layers.auto", name=auto_name, **versions))
            else:
                self.layers_label.setText(text("game.layers", **versions))
        self.layers_label.setVisible(bool(current))

    def _render_renderer(self, info: dict) -> None:
        text = self.text
        choices = list(info.get("renderers") or ["auto"])
        combo = self.renderer_combo
        combo.blockSignals(True)
        combo.clear()
        for value in choices:
            combo.addItem(text(f"renderer.{value}"), value)
        current = info.get("renderer", "auto")
        if combo.findData(current) < 0 and len(choices) > 1:
            combo.addItem(text(f"renderer.{current}") if current in ("dx11", "dx12", "vulkan") else current,
                          current)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.blockSignals(False)
        selectable = len(choices) > 1
        combo.setVisible(selectable)
        self.renderer_fixed.setVisible(not selectable)

    def _render_direct3d(self, d3d: dict) -> None:
        text = self.text
        apis = text.join([text(f"api.{api}") for api in d3d.get("apis") or [] if f"api.{api}" in STRINGS["es"]])
        how = d3d.get("how", "")
        if how == "unreal-rhi":
            line = text("game.d3d.unreal", apis=apis)
        elif how == "imports":
            line = text("game.d3d.imports", apis=apis)
        elif how == "runtime":
            line = text("game.d3d.runtime")
        elif d3d.get("error"):
            line = text("game.d3d.error")
        else:
            line = text("game.d3d.none")
        self.d3d_label.setText(line)

    def _render_prefix(self, prefix: dict) -> None:
        text = self.text
        kind = prefix.get("kind", "missing")
        if kind == "missing":
            self.prefix_label.setText(text("game.prefix.missing"))
        elif kind == "wine":
            self.prefix_label.setText(text("game.prefix.wine"))
        elif prefix.get("built_by"):
            self.prefix_label.setText(text("game.prefix.built", built=prefix["built_by"],
                                           version=prefix.get("proton_version", "")))
        else:
            self.prefix_label.setText(text("game.prefix.version", version=prefix.get("proton_version", "")))
        deps = prefix.get("dependencies") or []
        main = [d for d in deps if not d.get("component") and not d.get("from_wine")]
        names = [d["name"] for d in main[:self.DEPS_SHOWN]]
        if len(main) > self.DEPS_SHOWN:
            names.append(text("game.deps.more", count=len(main) - self.DEPS_SHOWN))
        self.deps_label.setText("\n".join(names) if names else text("game.deps.none"))
        native = [text(f"family.{d['family']}") for d in prefix.get("dlls") or []
                  if d.get("origin") in ("native", "mixed") and f"family.{d.get('family')}" in STRINGS["es"]]
        self.dlls_label.setText(text("game.dlls", families=text.join(native)) if native
                                else text("game.dlls.none"))
        self.dlls_label.setVisible(kind != "missing")
        lines = [d["name"] if _named_with_version(d) else f"{d['name']} {d.get('version', '')}".rstrip()
                 for d in deps]
        lines.append(text("game.deps.info"))
        self.details.setText("\n".join(lines))

    # --- choices -----------------------------------------------------------------------

    def _runner_chosen(self, _index: int) -> None:
        value = self.runner_combo.currentData()
        if self.info is not None and value != ("auto" if self.info.get("auto") else self.info.get("runtime_id")):
            self._save(runtime_id=value)

    def _renderer_chosen(self, _index: int) -> None:
        value = self.renderer_combo.currentData()
        if self.info is not None and value != self.info.get("renderer"):
            self._save(renderer=value)

    def _save(self, **values: str) -> None:
        if not supports(self.service, "set_game_software") or self.tasks.is_busy("save"):
            return
        game_id = self.game_id
        self.runner_combo.setEnabled(False)
        self.renderer_combo.setEnabled(False)
        self.tasks.start("save", lambda: self.service.set_game_software(game_id, **values),
                         lambda record: self._saved(game_id, record), self._save_failed)

    def _saved(self, game_id: str, record: Any) -> None:
        self.runner_combo.setEnabled(True)
        self.renderer_combo.setEnabled(True)
        if game_id != self.game_id:
            return
        self._set_status(self.text("game.saved"))
        if isinstance(record, dict):
            self.record_changed.emit(record)
        self.refresh({"id": game_id})

    def _save_failed(self, message: str) -> None:
        self.runner_combo.setEnabled(True)
        self.renderer_combo.setEnabled(True)
        self._set_status(self.text("game.save.error", message=message), error=True)
        if self.info is not None:
            self._render(self.info)  # back to what the record holds
