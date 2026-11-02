"""The GameDock main window: the library, the selected game and its actions."""

from __future__ import annotations

import html
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import art, styles
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.dialogs import (
    DesktopResultDialog,
    GameDialog,
    HelpDialog,
    ReportDialog,
    SettingsDialog,
    button,
    label,
)
from gamedock.ui.strings import Translator
from gamedock.ui.workers import TaskRunner

if TYPE_CHECKING:
    from gamedock.service import GameService
    from gamedock.ui.catalog import CatalogPanel

STATES = ("new", "prepared", "running", "exited", "failed")
POLL_MS = 2000
COVER_SIZE = QSize(220, 330)
THUMB_SIZE = QSize(40, 60)
GAME_ID_ROLE = Qt.ItemDataRole.UserRole


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class MainWindow(QMainWindow):
    def __init__(self, service: GameService, language: str = "es") -> None:
        super().__init__()
        self.service = service
        self.tr_ = Translator(language)
        self._games: dict[str, dict] = {}
        self._runtimes: list[dict] = []
        self._runtimes_loaded = False
        self._closing = False
        self._remove_box: QMessageBox | None = None
        self.catalog_text = CatalogText(language)
        self.catalog_panel: CatalogPanel | None = None
        # Replaceable in tests; called only when the reader first opens Catálogo.
        self.catalog_service_factory: Callable[[], Any] = self._default_catalog_service
        self._runner = TaskRunner(self)
        self._runner.idle.connect(self._on_idle)
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self.poll_status_now)

        self.setObjectName("mainWindow")
        self.setWindowTitle(self.tr_("app.title"))
        self.setStyleSheet(styles.STYLE_SHEET)
        self.resize(1200, 780)
        self.setMinimumSize(980, 640)
        self._build()
        self._bind_shortcuts()
        self.reload()
        self._fetch_runtimes(self._store_runtimes, lambda _message: None)
        (self.game_list if self._games else self.add_button).setFocus()

    # --- layout ------------------------------------------------------------------------

    def _build(self) -> None:
        tr = self.tr_
        root = QWidget()
        root.setObjectName("root")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 18, 24, 20)
        outer.setSpacing(16)

        top = QHBoxLayout()
        top.setSpacing(10)
        title = label(tr("app.title"), "heading", wrap=False)
        title.setAccessibleName(tr("app.title"))
        self.count_label = label("", "secondary", wrap=False)
        self.count_label.setObjectName("libraryCount")
        top.addWidget(title)
        top.addSpacing(6)
        top.addWidget(self.count_label, 0, Qt.AlignmentFlag.AlignBottom)
        top.addSpacing(14)
        ctext = self.catalog_text
        self.library_nav = button(ctext("nav.library"), "libraryNavButton", role="quiet")
        self.catalog_nav = button(ctext("nav.catalog"), "catalogNavButton", role="quiet")
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for nav in (self.library_nav, self.catalog_nav):
            nav.setCheckable(True)
            self._nav_group.addButton(nav)
            top.addWidget(nav)
        self.library_nav.setChecked(True)
        self.library_nav.clicked.connect(self.show_library)
        self.catalog_nav.clicked.connect(self.show_catalog)
        # Native accessibility toggles checked state without emitting clicked.
        self.library_nav.toggled.connect(lambda checked: self.show_library() if checked else None)
        self.catalog_nav.toggled.connect(lambda checked: self.show_catalog() if checked else None)
        top.addStretch(1)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("searchInput")
        self.search_input.setPlaceholderText(tr("library.search"))
        self.search_input.setAccessibleName(tr("library.search.name"))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumSize(280, styles.CONTROL_H)
        self.search_input.textChanged.connect(self._apply_filter)
        self.platform_filter = QComboBox()
        self.platform_filter.setObjectName("platformFilter")
        self.platform_filter.setAccessibleName(tr("library.filter.name"))
        self.platform_filter.setMinimumHeight(styles.CONTROL_H)
        for key, value in (("filter.all", None), ("filter.windows", "windows"),
                           ("filter.linux", "linux")):
            self.platform_filter.addItem(tr(key), value)
        self.platform_filter.currentIndexChanged.connect(self._apply_filter)
        self.help_button = button(tr("action.help"), "helpButton", role="quiet",
                                  tip=tr("tip.help"))
        self.help_button.clicked.connect(self.open_help)
        self.settings_button = button(tr("action.settings"), "settingsButton", role="quiet",
                                      tip=tr("tip.settings"))
        self.settings_button.clicked.connect(self.open_settings)
        self.add_button = button(tr("action.add"), "addGameButton", role="primary")
        self.add_button.clicked.connect(self.open_add)
        for widget in (self.search_input, self.platform_filter, self.help_button,
                       self.settings_button, self.add_button):
            top.addWidget(widget)
        outer.addLayout(top)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_library())
        self.pages.addWidget(self._build_empty())
        # The outer stack switches Biblioteca / Catálogo; ``pages`` stays library-only, so a
        # library reload never moves the reader out of the catalog.
        self.views = QStackedWidget()
        self.views.setObjectName("mainViews")
        self.views.addWidget(self.pages)
        self.catalog_page = QWidget()
        self.catalog_page.setObjectName("catalogPage")
        self._catalog_layout = QVBoxLayout(self.catalog_page)
        self._catalog_layout.setContentsMargins(0, 0, 0, 0)
        self.catalog_unavailable = label("", "message", selectable=True)
        self.catalog_unavailable.setObjectName("catalogUnavailableLabel")
        self.catalog_unavailable.setProperty("tone", "error")
        self.catalog_unavailable.hide()
        self._catalog_layout.addWidget(self.catalog_unavailable, 0, Qt.AlignmentFlag.AlignTop)
        self.views.addWidget(self.catalog_page)
        outer.addWidget(self.views, 1)
        self.setCentralWidget(root)

    def _build_library(self) -> QWidget:
        tr = self.tr_
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.game_list = QListWidget()
        self.game_list.setObjectName("gameList")
        self.game_list.setAccessibleName(tr("library.list.name"))
        self.game_list.setIconSize(THUMB_SIZE)
        self.game_list.setSpacing(2)
        self.game_list.setUniformItemSizes(True)
        self.game_list.setWordWrap(True)
        self.game_list.setMinimumWidth(340)
        self.game_list.currentItemChanged.connect(self._on_selection)
        self.no_match = label(tr("library.no_match"), "secondary")
        self.no_match.setObjectName("noMatchLabel")
        self.no_match.hide()
        left.addWidget(self.no_match)
        left.addWidget(self.game_list, 1)
        row.addLayout(left, 2)

        panel = QFrame()
        panel.setObjectName("detailPanel")
        panel.setProperty("role", "panel")
        detail = QHBoxLayout(panel)
        detail.setContentsMargins(22, 22, 22, 22)
        detail.setSpacing(24)
        self.cover = QLabel()
        self.cover.setObjectName("detailCover")
        self.cover.setFixedSize(COVER_SIZE)
        detail.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(12)
        self.name_label = label("", "heading")
        self.name_label.setObjectName("detailName")
        self.status_label = label("", "pill", wrap=False)
        self.status_label.setObjectName("detailStatus")
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        self.facts = QLabel()
        self.facts.setObjectName("detailFacts")
        self.facts.setTextFormat(Qt.TextFormat.RichText)
        self.facts.setWordWrap(True)
        self.facts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.name_label)
        info.addLayout(status_row)
        info.addWidget(self.facts)
        info.addStretch(1)

        self.message = label("", "message", selectable=True)
        self.message.setObjectName("operationMessage")
        self.message.hide()
        info.addWidget(self.message)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.play_button = button(tr("action.play"), "playButton", role="primary",
                                  tip=tr("tip.play"))
        self.play_button.setMinimumWidth(170)
        self.play_button.clicked.connect(self.play_selected)
        self.prepare_button = button(tr("action.prepare"), "prepareButton",
                                     tip=tr("tip.prepare"), height=styles.PRIMARY_H)
        self.prepare_button.clicked.connect(self.prepare_selected)
        actions.addWidget(self.play_button)
        actions.addWidget(self.prepare_button)
        actions.addStretch(1)
        info.addLayout(actions)

        more = QHBoxLayout()
        more.setSpacing(8)
        self.desktop_button = button(tr("action.desktop"), "desktopButton",
                                     tip=tr("tip.desktop"))
        self.desktop_button.clicked.connect(self.desktop_selected)
        self.diagnostics_button = button(tr("action.diagnostics"), "diagnosticsButton",
                                         tip=tr("tip.diagnostics"))
        self.diagnostics_button.clicked.connect(self.diagnose_selected)
        self.edit_button = button(tr("action.edit"), "editButton", tip=tr("tip.edit"))
        self.edit_button.clicked.connect(self.open_edit)
        self.remove_button = button(tr("action.remove"), "removeButton", role="quiet",
                                    tip=tr("tip.remove"))
        self.remove_button.clicked.connect(self.confirm_remove)
        for widget in (self.desktop_button, self.diagnostics_button, self.edit_button):
            more.addWidget(widget)
        more.addStretch(1)
        more.addWidget(self.remove_button)
        info.addLayout(more)
        detail.addLayout(info, 1)
        row.addWidget(panel, 3)
        return page

    def _build_empty(self) -> QWidget:
        tr = self.tr_
        page = QFrame()
        page.setProperty("role", "panel")
        column = QVBoxLayout(page)
        column.setSpacing(16)
        column.addStretch(1)
        mark = QLabel()
        mark.setPixmap(art.controller_mark(96, 52))
        mark.setAccessibleName(tr("art.monogram"))
        column.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_label = label(tr("library.empty"))
        self.empty_label.setObjectName("emptyStateLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.empty_label)
        empty_add = button(tr("action.add"), "emptyAddButton", role="primary")
        empty_add.clicked.connect(self.open_add)
        column.addWidget(empty_add, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addStretch(2)
        return page

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence.StandardKey.Find, self, self._focus_search)
        QShortcut(QKeySequence.StandardKey.New, self, self.open_add)

    def _focus_search(self) -> None:
        if self.views.currentWidget() is self.catalog_page and self.catalog_panel is not None:
            self.catalog_panel.search_input.setFocus()
        else:
            self.search_input.setFocus()

    # --- views -------------------------------------------------------------------------

    def _set_library_controls(self, shown: bool) -> None:
        for widget in (self.count_label, self.search_input, self.platform_filter,
                       self.add_button):
            widget.setVisible(shown)

    def show_library(self) -> None:
        self.library_nav.setChecked(True)
        self.views.setCurrentWidget(self.pages)
        self._set_library_controls(True)

    def show_catalog(self) -> None:
        self.catalog_nav.setChecked(True)
        self.views.setCurrentWidget(self.catalog_page)
        self._set_library_controls(False)
        self._ensure_catalog()
        if self.catalog_panel is not None:
            self.catalog_panel.search_input.setFocus()

    def _default_catalog_service(self) -> Any:
        data_dir = getattr(self.service, "data_dir", None)
        if not data_dir:
            raise RuntimeError(self.catalog_text("catalog.no_data_dir"))
        from gamedock.catalog import CatalogService  # lazy: no catalog work at startup

        return CatalogService(data_dir)

    def _ensure_catalog(self) -> None:
        if self.catalog_panel is not None or self._closing:
            return
        try:
            catalog_service = self.catalog_service_factory()
        except Exception as exc:  # noqa: BLE001 - shown in place; the library stays usable
            text = self.catalog_text("catalog.unavailable", message=str(exc) or type(exc).__name__)
            self.catalog_unavailable.setText(text)
            self.catalog_unavailable.setAccessibleName(text)
            _repolish(self.catalog_unavailable)
            self.catalog_unavailable.show()
            return
        from gamedock.ui.catalog import CatalogPanel

        self.catalog_unavailable.hide()
        panel = CatalogPanel(catalog_service, self.service, self.tr_.language, self.catalog_page)
        panel.game_added.connect(self._on_catalog_game_added)
        panel.idle.connect(self._on_idle)
        self._catalog_layout.insertWidget(1, panel, 1)
        self.catalog_panel = panel

    def _on_catalog_game_added(self, game_id: str) -> None:
        """A catalog download was registered: show it in the library with its actions."""
        if self._closing:
            return
        self.search_input.clear()
        self.platform_filter.setCurrentIndex(0)
        self.reload(select_id=game_id)
        self.show_library()
        self.game_list.setFocus()

    # --- library state -----------------------------------------------------------------

    def reload(self, select_id: str | None = None) -> None:
        """Re-read the library (a quick storage read) and keep or set the selection."""
        current = select_id or self.selected_id()
        try:
            games = self.service.list_games()
        except Exception as exc:  # noqa: BLE001 - shown, the window stays usable
            self._show_message(self.tr_("op.error", message=str(exc)), error=True)
            games = []
        self._games = {game["id"]: game for game in games}
        self.game_list.blockSignals(True)
        self.game_list.clear()
        for game in sorted(games, key=lambda g: g["name"].casefold()):
            self.game_list.addItem(self._make_item(game))
        self.game_list.blockSignals(False)
        self.count_label.setText(self.tr_.count(len(games)))
        self.pages.setCurrentIndex(0 if games else 1)
        self.search_input.setEnabled(bool(games))
        self.platform_filter.setEnabled(bool(games))
        self._apply_filter()
        self._select(current)

    def _make_item(self, game: dict) -> QListWidgetItem:
        item = QListWidgetItem()
        item.setData(GAME_ID_ROLE, game["id"])
        self._fill_item(item, game)
        return item

    def _fill_item(self, item: QListWidgetItem, game: dict) -> None:
        state = self._state_text(game)
        item.setText(f"{game['name']}\n{state}")
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{game['name']}, {state}")
        pixmap, _ = art.cover_pixmap(game, THUMB_SIZE.width(), THUMB_SIZE.height())
        icon = QIcon(pixmap)
        icon.addPixmap(pixmap, QIcon.Mode.Selected)  # no selection tint over the art
        item.setIcon(icon)
        item.setSizeHint(QSize(0, THUMB_SIZE.height() + 18))

    def _select(self, game_id: str | None) -> None:
        target = None
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            if item.isHidden():
                continue
            if target is None or item.data(GAME_ID_ROLE) == game_id:
                target = item
                if item.data(GAME_ID_ROLE) == game_id:
                    break
        if target is not None:
            self.game_list.setCurrentItem(target)
        self._show_details()

    def _apply_filter(self) -> None:
        query = self.search_input.text().strip().casefold()
        platform = self.platform_filter.currentData()
        visible = 0
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            game = self._games.get(item.data(GAME_ID_ROLE), {})
            shown = (not query or query in game.get("name", "").casefold()) and (
                platform is None or game.get("platform") == platform)
            item.setHidden(not shown)
            visible += shown
        self.no_match.setVisible(bool(self._games) and visible == 0)
        current = self.game_list.currentItem()
        if current is None or current.isHidden():
            self._select(None)

    def selected_id(self) -> str | None:
        item = self.game_list.currentItem()
        if item is None or item.isHidden():
            return None
        return item.data(GAME_ID_ROLE)

    def selected_game(self) -> dict | None:
        game_id = self.selected_id()
        return self._games.get(game_id) if game_id else None

    def _on_selection(self, *_args: object) -> None:
        self.message.hide()
        self._show_details()

    def _update_game(self, game: dict) -> None:
        self._games[game["id"]] = game
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            if item.data(GAME_ID_ROLE) == game["id"]:
                self._fill_item(item, game)
        if game["id"] == self.selected_id():
            self._show_details()

    def _set_status(self, game_id: str, status: str, last_error: str | None = None) -> None:
        game = self._games.get(game_id)
        if game is None:
            return
        updated = dict(game, status=status)
        if last_error is not None:
            updated["last_error"] = last_error
        self._update_game(updated)

    # --- details -----------------------------------------------------------------------

    def _state_text(self, game: dict) -> str:
        status = game.get("status", "new")
        return self.tr_(f"state.{status}") if status in STATES else status

    def _runtime_name(self, runtime_id: str) -> str:
        if runtime_id in ("", "auto"):
            return self.tr_("runtime.auto")
        for runtime in self._runtimes:
            if runtime.get("id") == runtime_id:
                return runtime.get("name") or runtime_id
        return runtime_id

    def _facts_html(self, game: dict) -> str:
        tr = self.tr_
        unreal = game.get("engine") == "unreal"
        windows = game.get("platform") == "windows"
        rows = [
            (tr("fact.exe"), Path(game.get("exe", "")).name),
            (tr("fact.platform"), tr(f"platform.{game.get('platform', 'linux')}")),
            (tr("fact.profile"), tr(f"engine.{game.get('engine', 'generic')}")),
        ]
        if windows:
            rows.append((tr("fact.runtime"), self._runtime_name(game.get("runtime_id", "auto"))))
        if unreal:
            screen = "screen.fullscreen" if game.get("fullscreen") else "screen.windowed"
            rows.append((tr("fact.screen"), tr(screen)))
            rows.append((tr("fact.renderer"), tr(f"renderer.{game.get('renderer', 'auto')}")))
        else:
            rows.append((tr("fact.screen"), tr("screen.default")))
        if game.get("last_error"):
            rows.append((tr("fact.error"), game["last_error"]))
        cells = "".join(
            f"<tr><td style='color:{styles.TEXT_DIM}; padding:4px 18px 4px 0;'>"
            f"{html.escape(key)}</td><td style='padding:4px 0;'>{html.escape(value)}</td></tr>"
            for key, value in rows
        )
        return f"<table cellspacing='0'>{cells}</table>"

    def _show_details(self) -> None:
        game = self.selected_game()
        has_game = game is not None
        if game is None:
            self.name_label.setText("")
            self.status_label.hide()
            self.facts.setText("")
            self.cover.clear()
            self.cover.setProperty("coverSource", "")
        else:
            self.name_label.setText(game["name"])
            self.status_label.setText(self._state_text(game))
            self.status_label.setProperty("state", game.get("status", "new"))
            self.status_label.show()
            _repolish(self.status_label)
            self.facts.setText(self._facts_html(game))
            self.facts.setToolTip(game.get("exe", ""))
            pixmap, source = art.cover_pixmap(game, COVER_SIZE.width(), COVER_SIZE.height())
            self.cover.setPixmap(pixmap)
            self.cover.setProperty("coverSource", source)
            self.cover.setAccessibleName(
                self.tr_("art.cover", name=game["name"]) if source else self.tr_("art.monogram"))
        self._sync_actions(has_game)
        running = has_game and game.get("status") == "running"
        if running and not self._poll.isActive():
            self._poll.start()
        elif not running:
            self._poll.stop()

    def _sync_actions(self, has_game: bool | None = None) -> None:
        if has_game is None:
            has_game = self.selected_game() is not None
        game_id = self.selected_id() or ""
        busy = bool(game_id) and self._runner.any_busy(f"op:{game_id}:")
        allowed = has_game and not busy and not self._closing
        running = has_game and (self.selected_game() or {}).get("status") == "running"
        self.play_button.setEnabled(allowed and not running)
        self.prepare_button.setEnabled(allowed and not running)
        for widget in (self.desktop_button, self.diagnostics_button, self.edit_button,
                       self.remove_button):
            widget.setEnabled(allowed)
        self.add_button.setEnabled(not self._closing)

    def _show_message(self, text: str, *, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("tone", "error" if error else "")
        self.message.setAccessibleName(text)
        _repolish(self.message)
        self.message.show()

    # --- background operations ---------------------------------------------------------

    def _run(
        self,
        operation: str,
        game_id: str,
        work: Callable[[], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[str], None],
        progress: str,
    ) -> None:
        key = f"op:{game_id}:{operation}"
        if self._closing or not self._runner.start(key, work, on_done, on_error):
            return
        if game_id == self.selected_id():
            self._show_message(progress)
        self._sync_actions()

    def prepare_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id, name = game["id"], game["name"]

        def done(result: dict) -> None:
            self._refresh_one(game_id, result.get("status", "prepared"))
            message = result.get("message", "")
            failed = result.get("status") == "failed"
            key = "op.prepare_failed" if failed else "op.prepared"
            self._report(game_id, self.tr_(key, message=message), error=failed)
            if failed and result.get("checks") and not self._closing:
                ReportDialog("prepareResultDialog", self.tr_("prepare.title", name=name),
                             self.tr_, result["checks"], "", result.get("log_path", ""),
                             message, self).open()

        def failed(message: str) -> None:
            self._refresh_one(game_id, None)
            self._report(game_id, self.tr_("op.prepare_failed", message=message), error=True)

        self._run("prepare", game_id, lambda: self.service.prepare_game(game_id), done, failed,
                  self.tr_("op.preparing", name=name))

    def play_selected(self) -> None:
        game = self.selected_game()
        if game is None or game.get("status") == "running":
            return
        game_id, name = game["id"], game["name"]

        def done(result: dict) -> None:
            status = result.get("status", "failed")
            message = result.get("message", "")
            if status == "running":
                self._set_status(game_id, "running")
                self._report(game_id, self.tr_("op.started", pid=result.get("pid"),
                                               message=message).strip())
            else:
                self._set_status(game_id, "failed", message)
                self._report(game_id, self.tr_("op.launch_failed", message=message), error=True)

        def failed(message: str) -> None:
            self._report(game_id, self.tr_("op.launch_failed", message=message), error=True)

        self._run("launch", game_id, lambda: self.service.launch_game(game_id), done, failed,
                  self.tr_("op.launching", name=name))

    def desktop_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id = game["id"]

        def done(result: dict) -> None:
            self.message.hide()
            if not self._closing:
                DesktopResultDialog(self.tr_, result, self).open()

        def failed(message: str) -> None:
            self._report(game_id, self.tr_("op.error", message=message), error=True)

        self._run("desktop", game_id, lambda: self.service.create_desktop(game_id, True), done,
                  failed, self.tr_("op.desktop"))

    def diagnose_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id, name = game["id"], game["name"]

        def done(result: dict) -> None:
            self.message.hide()
            if not self._closing:
                ReportDialog("diagnosticsDialog", self.tr_("diag.title", name=name), self.tr_,
                             result.get("checks", []), result.get("log_tail", ""),
                             result.get("log_path", ""), parent=self).open()

        def failed(message: str) -> None:
            self._report(game_id, self.tr_("op.error", message=message), error=True)

        self._run("diagnose", game_id, lambda: self.service.diagnose_game(game_id), done,
                  failed, self.tr_("op.diagnosing"))

    def poll_status_now(self) -> None:
        """Ask the service for the selected game's process state, off the GUI thread."""
        game = self.selected_game()
        if game is None or self._closing:
            return
        game_id = game["id"]
        key = f"status:{game_id}"

        def done(result: dict) -> None:
            status = result.get("status", game.get("status", "new"))
            previous = self._games.get(game_id, {}).get("status")
            self._set_status(game_id, status)
            if previous == "running" and status != "running":
                code = result.get("exit_code")
                text = (self.tr_("op.exited", code=code) if code is not None
                        else self.tr_("op.exited_unknown"))
                self._report(game_id, text, error=status == "failed")

        self._runner.start(key, lambda: self.service.game_status(game_id), done,
                           lambda _message: None)

    def _refresh_one(self, game_id: str, fallback_status: str | None) -> None:
        """Re-read one game after an operation; fall back to the operation's status."""
        try:
            self._update_game(self.service.get_game(game_id))
        except Exception:  # noqa: BLE001 - the operation result still updates the row
            if fallback_status:
                self._set_status(game_id, fallback_status)

    def _report(self, game_id: str, text: str, *, error: bool = False) -> None:
        if game_id == self.selected_id():
            self._show_message(text, error=error)
        self._sync_actions()

    def _on_idle(self) -> None:
        self._sync_actions()
        if self._closing:
            self.close()

    # --- runtimes ----------------------------------------------------------------------

    def _store_runtimes(self, runtimes: list[dict]) -> None:
        self._runtimes = list(runtimes)
        self._show_details()

    def _fetch_runtimes(
        self, on_done: Callable[[list[dict]], None], on_error: Callable[[str], None]
    ) -> None:
        def done(runtimes: list[dict]) -> None:
            self._runtimes = list(runtimes)
            self._runtimes_loaded = True
            on_done(self._runtimes)

        if not self._runner.start("runtimes", self.service.list_runtimes, done, on_error):
            # A scan is already running: answer with the cached list when it lands.
            QTimer.singleShot(300, self, lambda: self._fetch_runtimes(on_done, on_error))

    # --- dialogs -----------------------------------------------------------------------

    def open_add(self) -> None:
        if self._closing:
            return

        def submit(values: dict) -> None:
            game = self.service.add_game(values)
            self.search_input.clear()
            self.platform_filter.setCurrentIndex(0)
            self.reload(select_id=game["id"])

        self._open_game_dialog(GameDialog(self.tr_, self._runtimes, submit, parent=self))

    def open_edit(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id = game["id"]

        def submit(values: dict) -> None:
            updated = self.service.update_game(game_id, values)
            self.reload(select_id=updated.get("id", game_id))

        self._open_game_dialog(
            GameDialog(self.tr_, self._runtimes, submit, game=dict(game), parent=self))

    def _open_game_dialog(self, dialog: GameDialog) -> None:
        dialog.open()
        if not self._runtimes_loaded:

            def fill(runtimes: list[dict]) -> None:
                if shiboken6.isValid(dialog):
                    dialog.set_runtimes(runtimes)

            self._fetch_runtimes(fill, lambda _message: None)

    def confirm_remove(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        tr = self.tr_
        if self._remove_box is None:
            box = QMessageBox(self)
            box.setObjectName("removeConfirm")
            box.setIcon(QMessageBox.Icon.Question)
            box.setStandardButtons(QMessageBox.StandardButton.Yes
                                   | QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            box.setWindowModality(Qt.WindowModality.WindowModal)
            box.button(QMessageBox.StandardButton.Yes).setText(tr("remove.confirm"))
            box.button(QMessageBox.StandardButton.Cancel).setText(tr("action.cancel"))
            box.buttonClicked.connect(self._on_remove_answer)
            self._remove_box = box
        box = self._remove_box
        box.setProperty("gameId", game["id"])
        box.setWindowTitle(tr("remove.title"))
        box.setText(tr("remove.text", name=game["name"]))
        box.setInformativeText(tr("remove.info"))
        box.open()

    def _on_remove_answer(self, clicked: Any) -> None:
        box = self._remove_box
        if box is None or box.standardButton(clicked) != QMessageBox.StandardButton.Yes:
            return
        game_id = box.property("gameId")
        try:
            self.service.remove_game(game_id)
        except Exception as exc:  # noqa: BLE001 - shown, nothing else changes
            self._show_message(self.tr_("op.error", message=str(exc)), error=True)
            return
        self.reload()

    def open_settings(self) -> None:
        def load(on_done: Callable[[list[dict]], None], on_error: Callable[[str], None]) -> None:
            # The dialog may close before the scan returns; drop late answers then.
            self._fetch_runtimes(
                lambda runtimes: on_done(runtimes) if shiboken6.isValid(dialog) else None,
                lambda message: on_error(message) if shiboken6.isValid(dialog) else None,
            )

        dialog = SettingsDialog(self.tr_, str(getattr(self.service, "data_dir", "")), load, self)
        dialog.open()

    def open_help(self) -> None:
        HelpDialog(self.tr_, self).open()

    # --- lifecycle ---------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        """Never kill games; let running service calls finish before the window goes."""
        self._poll.stop()
        catalog_busy = self.catalog_panel is not None and self.catalog_panel.is_busy()
        if catalog_busy:
            # Ask owned catalog threads to stop; close again when they have finished.
            self.catalog_panel.cancel_all()
        if self._runner.active_count or catalog_busy:
            self._closing = True
            self._sync_actions()
            self._show_message(self.tr_("op.closing"))
            event.ignore()
            return
        event.accept()
