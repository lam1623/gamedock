"""Software: the runners and translation layers that run the games (#13). Owned by the #13 child.

Slots (base for #12 and #13): the window mounts ``SoftwarePage`` as its own page and shows the
Software entry in the sidebar only when ``SoftwarePage.READY`` is true; the game page (#12) mounts
``GameSoftwareSection`` and calls ``refresh(game)`` whenever the record changes. Keep both constructor
signatures and ``refresh``: the two children build on them.

Every service read runs on the widget's own :class:`TaskRunner`; results arrive on the GUI thread.
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import fonts
from gamedock.ui import tokens as t
from gamedock.ui.software_strings import SoftwareText, short_version
from gamedock.ui.widgets import ElideLabel, StatusDot, icon_button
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
        self.refresh_button = icon_button("refresh", "softwareRefreshButton", text("sw.refresh"))
        self.refresh_button.clicked.connect(self.refresh)
        top.addWidget(self.refresh_button)
        column.addLayout(top)

        self.message = _label("", "message", name="softwareMessage", wrap=True, selectable=True)
        self.message.hide()
        column.addWidget(self.message)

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
        lines.addWidget(_label(" · ".join(p for p in (place, where) if p), "caption"))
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
        names = [text("games.auto", name=g.get("name", "")) if g.get("auto") else g.get("name", "")
                 for g in games]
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


class GameSoftwareSection(QWidget):
    """One game's software on its page: runner, renderer, translation layers, prefix dependencies."""

    def __init__(self, service, game_id: str, language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("gameSoftwareSection")
        self.service = service
        self.game_id = game_id
        self.language = language
        self.hide()  # nothing to show until #13

    def refresh(self, game: dict) -> None:
        """The game page calls this with the current record whenever it changes."""
        self.game_id = str(game.get("id") or self.game_id)
