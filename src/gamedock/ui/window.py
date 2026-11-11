"""The GameDock main window: sidebar shell, the library with its hero and cover grid, and the
hosts for Catálogo, Descargas, Ajustes and the update pill (docs/redesign-contract.md)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import shiboken6
from PySide6.QtCore import QEvent, QObject, QProcess, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gamedock import artwork
from gamedock.ui import art, components_view, covers, fonts, icons, images, styles
from gamedock.ui import tokens as t
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.dialogs import (
    DesktopResultDialog,
    GameDialog,
    HelpDialog,
    ReportDialog,
    label,
)
from gamedock.ui.game_view import GameView
from gamedock.ui.strings import Translator
from gamedock.ui.widgets import (
    CoverLabel,
    ElideLabel,
    HeroBanner,
    Notice,
    SearchField,
    StatusDot,
    icon_button,
    push,
    repolish,
)
from gamedock.ui.workers import UNSUPPORTED, TaskRunner, guarded, supports

if TYPE_CHECKING:
    from gamedock.service import GameService

STATES = ("new", "prepared", "running", "exited", "failed")
POLL_MS = 2000
UPDATE_DELAY_MS = 4000
GAME_ID_ROLE = covers.KEY_ROLE
PAD_X = 40  # page side padding
HERO_MIN, HERO_MAX, HERO_SHARE = 300, 460, 0.40
ART_PARALLEL = 2
ACTION_ADD, ACTION_BROWSE = "action:add", "action:browse"


def _repolish(widget: QWidget) -> None:
    repolish(widget)


def logo_box(hero_height: int, column_width: int) -> tuple[int, int]:
    """The box a trimmed logo is contain-fitted in: about 440 x 150, never wider than the column."""
    return min(440, max(160, column_width)), max(72, min(150, round(hero_height * 0.36)))


class MainWindow(QMainWindow):
    update_progress = Signal(str, object)  # "check" or "apply", {"phase", "message"} (any thread)
    update_status = Signal(str)  # one line for Acerca de while a check or an update runs

    def __init__(self, service: GameService, language: str = "es") -> None:
        super().__init__()
        self.service = service
        self.tr_ = Translator(language)
        self.catalog_text = CatalogText(language)
        app = QApplication.instance()
        if app is not None:
            app.setFont(fonts.ui_font(t.BODY_PX))
        self._games: dict[str, dict] = {}
        self._runtimes: list[dict] = []
        self._runtimes_loaded = False
        self._closing = False
        self._cancel = threading.Event()
        self._remove_box: QMessageBox | None = None
        self._shown_id: str | None = None
        self._filter = "all"
        self._repair: set[str] = set()
        self._game_updates: dict[str, dict] = {}
        self._update_report: dict | None = None
        self._settings: dict | None = None
        self._art_asked: set[str] = set()
        self._art_queue: list[str] = []
        self._art_supported = supports(service, "game_art")
        self._restart_argv: list[str] | None = None
        self._restart_ready = False
        self._install_count = 0
        self._page_info: dict[str, tuple[tuple, dict, bool]] = {}  # game id -> (identity, info, fetched)
        self.catalog_panel: Any = None
        self._catalog_service: Any = None
        self._install_service: Any = None
        # Replaceable in tests; each is called only when its feature is first needed.
        self.catalog_service_factory: Callable[[], Any] = self._default_catalog_service
        self.install_service_factory: Callable[[], Any] = self._default_install_service
        self.restart_launcher: Callable[[list[str]], Any] = self._launch_detached
        self.open_url: Callable[[QUrl], Any] = QDesktopServices.openUrl
        self.images = images.ImageCache(self)
        self.images.loaded.connect(self._on_image_loaded)
        self._runner = TaskRunner(self)
        self._runner.idle.connect(self._on_idle)
        self.update_progress.connect(self._on_update_progress)
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self.poll_status_now)

        self.setObjectName("mainWindow")
        self.setWindowTitle(self.tr_("app.title"))
        self.setStyleSheet(styles.STYLE_SHEET)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 740)
        self._build()
        self._chain_focus()
        self._bind_shortcuts()
        self.reload()
        self._fetch_runtimes(self._store_runtimes, lambda _message: None)
        (self.game_list if self._games else self.add_button).setFocus()
        QTimer.singleShot(UPDATE_DELAY_MS, self, self.check_updates_on_start)

    # --- layout ------------------------------------------------------------------------

    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        shell.addWidget(self._build_sidebar())

        main = QWidget()
        main.setObjectName("contentArea")
        self.content = main
        column = QVBoxLayout(main)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_context_bar())

        self.pages = QStackedWidget()
        self.pages.setObjectName("libraryPages")
        self.pages.addWidget(self._build_library())
        self.pages.addWidget(self._build_empty())
        # The outer stack switches Biblioteca / Catálogo / Descargas; ``pages`` stays
        # library-only, so a library reload never moves the reader out of the catalog.
        self.views = QStackedWidget()
        self.views.setObjectName("mainViews")
        self.views.addWidget(self.pages)
        self.game_page = self._build_game_page()
        self.views.addWidget(self.game_page)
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
        self.software_page = components_view.SoftwarePage(self.service, self.tr_.language)
        self.views.addWidget(self.software_page)
        column.addWidget(self.views, 1)
        shell.addWidget(main, 1)
        self.setCentralWidget(root)
        self.notice = Notice(main)
        self.notice.action.connect(self.show_downloads)

    def _nav_button(self, text: str, name: str, icon_name: str) -> QPushButton:
        nav = push(text, name, role="nav", height=40)
        nav.setIcon(icons.icon(icon_name, t.TEXT_2, checked=t.TEXT))
        nav.setIconSize(QSize(18, 18))
        nav.setCheckable(True)
        nav.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return nav

    def _build_sidebar(self) -> QFrame:
        tr, ctext = self.tr_, self.catalog_text
        rail = QFrame()
        rail.setObjectName("sideNav")
        rail.setFixedWidth(t.SIDEBAR_W)
        box = QVBoxLayout(rail)
        box.setContentsMargins(12, 20, 12, 16)
        box.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(10, 0, 0, 0)
        brand.setSpacing(10)
        mark = QLabel()
        mark.setObjectName("brandMark")
        mark.setPixmap(art.brand_mark(28))
        mark.setAccessibleName(tr("app.title"))
        title = QLabel(tr("app.title"))
        title.setObjectName("brandName")
        title.setAccessibleName(tr("app.title"))
        brand.addWidget(mark)
        brand.addWidget(title, 1)
        box.addLayout(brand)
        box.addSpacing(28)

        self.library_nav = self._nav_button(ctext("nav.library"), "libraryNavButton", "library")
        self.catalog_nav = self._nav_button(ctext("nav.catalog"), "catalogNavButton", "catalog")
        self.downloads_nav = self._nav_button(ctext("nav.downloads"), "downloadsNavButton",
                                              "downloads")
        # Software (#13): the entry shows once its page has content (components_view.SoftwarePage.READY)
        self.software_nav = self._nav_button(ctext("nav.software"), "softwareNavButton", "software")
        self.software_nav.setVisible(bool(components_view.SoftwarePage.READY))
        badge_row = QHBoxLayout(self.downloads_nav)
        badge_row.setContentsMargins(0, 0, 10, 0)
        badge_row.addStretch(1)
        self.downloads_badge = QLabel("")
        self.downloads_badge.setObjectName("downloadsBadge")
        self.downloads_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.downloads_badge.setMinimumSize(20, 18)
        self.downloads_badge.setFont(fonts.numeric_font(t.CAPTION_PX, QFont.Weight.Bold))
        self.downloads_badge.hide()
        badge_row.addWidget(self.downloads_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for nav in (self.library_nav, self.catalog_nav, self.downloads_nav, self.software_nav):
            self._nav_group.addButton(nav)
            box.addWidget(nav)
        self.library_nav.setChecked(True)
        self.library_nav.clicked.connect(self.show_library)
        self.catalog_nav.clicked.connect(self.show_catalog)
        self.downloads_nav.clicked.connect(self.show_downloads)
        self.software_nav.clicked.connect(self.show_software)
        # Native accessibility toggles checked state without emitting clicked.
        self.library_nav.toggled.connect(lambda checked: self.show_library() if checked else None)
        self.catalog_nav.toggled.connect(lambda checked: self.show_catalog() if checked else None)
        self.downloads_nav.toggled.connect(
            lambda checked: self.show_downloads() if checked else None)
        self.software_nav.toggled.connect(lambda checked: self.show_software() if checked else None)
        box.addStretch(1)

        self.update_pill = push(tr("nav.update_app"), "updatePill", role="pill", height=34,
                                icon_name="update", icon_color=t.ACCENT)
        self.update_pill.clicked.connect(self._on_update_pill)
        self.update_pill.hide()
        box.addWidget(self.update_pill)
        box.addSpacing(8)
        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.settings_button = push(tr("action.settings"), "settingsButton", role="navQuiet",
                                    tip=tr("tip.settings"), icon_name="settings",
                                    icon_color=t.TEXT_2, height=t.CONTROL_H + 2)
        self.settings_button.clicked.connect(self.open_settings)
        self.help_button = icon_button("help", "helpButton", tr("action.help"),
                                       role="navQuiet", size=t.CONTROL_H + 2)
        self.help_button.setMinimumHeight(t.CONTROL_H + 2)
        self.help_button.clicked.connect(self.open_help)
        foot.addWidget(self.settings_button, 1)
        foot.addWidget(self.help_button)
        box.addLayout(foot)
        return rail

    def _build_context_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("contextBar")
        bar.setFixedHeight(t.TOPBAR_H)
        row = QHBoxLayout(bar)
        row.setContentsMargins(PAD_X, 20, PAD_X, 8)
        row.setSpacing(12)
        self.view_title = QLabel(self.catalog_text("nav.library"))
        self.view_title.setObjectName("viewTitle")
        row.addWidget(self.view_title)
        row.addStretch(1)
        self.context_bar = bar
        bar.hide()  # the library opens on its hero; other views show their title here
        return bar

    def _build_library(self) -> QWidget:
        tr = self.tr_
        page = QWidget()
        page.setObjectName("libraryPage")
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_hero())

        toolbar = QWidget()
        toolbar.setObjectName("libraryToolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(PAD_X, 18, PAD_X, 10)
        bar.setSpacing(10)
        section = QLabel(tr("library.section"))
        section.setObjectName("librarySection")
        section.setProperty("role", "section")
        self.count_label = QLabel("")
        self.count_label.setObjectName("libraryCount")
        self.count_label.setProperty("role", "muted")
        self.count_label.setFont(fonts.numeric_font(t.SECONDARY_PX))
        bar.addWidget(section)
        bar.addWidget(self.count_label)
        bar.addSpacing(14)
        self.filter_box = QWidget()
        self.filter_box.setObjectName("libraryFilter")
        self.filter_box.setAccessibleName(tr("library.filter.name"))
        chips = QHBoxLayout(self.filter_box)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        self._chip_group = QButtonGroup(self)
        self._chip_group.setExclusive(True)
        self.filter_chips: dict[str, QPushButton] = {}
        for key, text_key in (("all", "chip.all"), ("installed", "chip.installed"),
                              ("updates", "chip.updates")):
            chip = push(tr(text_key), f"filterChip_{key}", role="chip", height=32)
            chip.setCheckable(True)
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            chip.clicked.connect(lambda _c=False, k=key: self._set_filter(k))
            self._chip_group.addButton(chip)
            self.filter_chips[key] = chip
            chips.addWidget(chip)
        self.filter_chips["all"].setChecked(True)
        bar.addWidget(self.filter_box)
        bar.addStretch(1)
        self.search_input = SearchField("searchInput", tr("library.search"),
                                        tr("library.search.name"), height=t.CONTROL_H)
        self.search_input.setMinimumWidth(150)
        self.search_input.setMaximumWidth(280)
        self.search_input.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.search_input.textChanged.connect(self._apply_filter)
        self.add_button = push(tr("action.add"), "addGameButton", icon_name="add",
                               height=t.CONTROL_H, tip=tr("action.add"))
        self.add_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.add_button.clicked.connect(self.open_add)
        self.library_toolbar = toolbar
        toolbar.installEventFilter(self)
        bar.addWidget(self.search_input)
        bar.addWidget(self.add_button)
        column.addWidget(toolbar)

        self.no_match = label(tr("library.no_match"), "secondary")
        self.no_match.setObjectName("noMatchLabel")
        self.no_match.setContentsMargins(PAD_X, 8, PAD_X, 8)
        self.no_match.hide()
        column.addWidget(self.no_match)
        grid_box = QWidget()
        grid_row = QHBoxLayout(grid_box)
        grid_row.setContentsMargins(PAD_X - covers.RING, 0, PAD_X - covers.RING - 8, 0)
        self.game_list = covers.CoverGrid("gameList", tr("library.list.name"),
                                          language=self.tr_.language)
        self.game_list.currentItemChanged.connect(self._on_selection)
        self.game_list.itemActivated.connect(self._on_card_activated)
        self.game_list.itemClicked.connect(self._on_card_clicked)
        self.game_list.installEventFilter(self)  # Space on an action card
        self._card_fired: tuple[str, float] = ("", 0.0)
        self.game_list.covers_resized.connect(self._refresh_card_art)
        grid_row.addWidget(self.game_list)
        column.addWidget(grid_box, 1)
        self.library_page = page
        page.installEventFilter(self)
        return page

    def _build_hero(self) -> QFrame:
        tr = self.tr_
        hero = HeroBanner(self.images)
        hero.setObjectName("detailPanel")
        hero.setFixedHeight(HERO_MIN)
        hero.art_changed.connect(self._sync_hero_cover)
        self.detail_panel = hero
        self.hero = hero
        row = QHBoxLayout(hero)
        row.setContentsMargins(PAD_X, 32, PAD_X, 26)
        row.setSpacing(28)
        self.cover = CoverLabel(self.images, "detailCover")
        self.cover.setFixedSize(150, 225)
        row.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignBottom)

        info_box = QWidget()
        info_box.setObjectName("heroInfo")
        info_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._hero_info = info_box
        info = QVBoxLayout(info_box)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(10)
        info.addStretch(1)
        self.logo_label = QLabel()
        self.logo_label.setObjectName("heroLogo")
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self.logo_label.hide()
        self._logo_path = ""
        info.addWidget(self.logo_label)
        self.name_label = QLabel("")
        self.name_label.setObjectName("detailName")
        self.name_label.setWordWrap(True)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.name_label.setFont(fonts.px_font(t.HERO_TITLE_PX, QFont.Weight.Bold))
        info.addWidget(self.name_label)

        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_dot = StatusDot()
        self.status_dot.setObjectName("detailDot")
        self.status_label = ElideLabel("")
        self.status_label.setObjectName("detailStatus")
        status_row.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.status_label, 1)
        info.addLayout(status_row)
        self.message = ElideLabel("")
        self.message.setObjectName("operationMessage")
        self.message.setProperty("role", "secondary")
        self.message.hide()
        info.addWidget(self.message)
        info.addSpacing(6)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.play_button = push(tr("action.play"), "playButton", role="primary",
                                tip=tr("tip.play"), icon_name="play", icon_color=t.ON_ACCENT,
                                height=t.PRIMARY_H, filled_icon=True)
        self.play_button.setMinimumWidth(148)
        self.play_button.clicked.connect(self.play_selected)
        self.prepare_button = push(tr("action.prepare"), "prepareButton", role="glass",
                                   tip=tr("tip.prepare"), icon_name="prepare", height=t.PRIMARY_H)
        self.prepare_button.clicked.connect(self.prepare_selected)
        self.repair_button = push(tr("action.repair"), "repairButton", role="glass",
                                  tip=tr("tip.repair"), icon_name="repair", height=t.PRIMARY_H)
        self.repair_button.clicked.connect(lambda _checked=False: self.repair_sandbox())
        self.repair_button.hide()
        self.update_game_button = push(tr("action.update"), "updateGameButton", role="glass",
                                       tip=tr("tip.update_game"), icon_name="update",
                                       height=t.PRIMARY_H)
        self.update_game_button.clicked.connect(self.update_selected_game)
        self.update_game_button.hide()
        self.more_button = icon_button("more", "moreButton", tr("action.more"), role="glass",
                                       size=t.PRIMARY_H, color=t.TEXT)
        self._build_menu()
        for widget in (self.play_button, self.prepare_button, self.repair_button,
                       self.update_game_button, self.more_button):
            actions.addWidget(widget)
        actions.addStretch(1)
        info.addLayout(actions)

        facts_row = QHBoxLayout()
        facts_row.setSpacing(6)
        self.facts = ElideLabel("")
        self.facts.setObjectName("detailFacts")
        self.facts.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.facts.setFont(fonts.numeric_font(t.SECONDARY_PX))
        self.details_toggle = push(tr("action.details"), "detailsToggle", role="link", height=22,
                                   tip=tr("tip.details"))
        self.details_toggle.clicked.connect(
            lambda _checked=False: self.open_game_page(keyboard=not self._details_by_mouse))
        self._details_by_mouse = False
        self.details_toggle.installEventFilter(self)  # a mouse click opens without a focus ring
        facts_row.addWidget(self.facts, 0)
        facts_row.addWidget(self.details_toggle, 0)
        facts_row.addStretch(1)
        info.addSpacing(2)
        info.addLayout(facts_row)
        row.addWidget(info_box, 1)
        hero.installEventFilter(self)
        return hero

    def _build_menu(self) -> None:
        tr = self.tr_
        menu = QMenu(self)
        menu.setObjectName("gameMenu")
        self.game_menu = menu
        entries = (
            ("desktopAction", "action.desktop", "desktop", self.desktop_selected),
            ("diagnosticsAction", "action.diagnostics", "diagnostics", self.diagnose_selected),
            ("editAction", "action.edit", "edit", self.open_edit),
            ("openFolderAction", "action.open_folder", "folder", self.open_folder_selected),
        )
        self.menu_actions: dict[str, QAction] = {}
        for name, text_key, icon_name, slot in entries:
            action = menu.addAction(icons.icon(icon_name, t.TEXT_2, size=16), tr(text_key))
            action.setObjectName(name)
            action.triggered.connect(slot)
            self.menu_actions[name] = action
        menu.addSeparator()
        remove = menu.addAction(icons.icon("remove", t.FAIL, size=16), tr("action.remove"))
        remove.setObjectName("removeAction")
        remove.triggered.connect(self.confirm_remove)
        self.menu_actions["removeAction"] = remove
        self.more_button.setMenu(menu)

    def _build_game_page(self) -> GameView:
        """The library game's own page (#12): Detalles opens it, Volver or Escape comes back."""
        page = GameView(self.service, self.images, self.tr_, self.game_menu)
        page.back_requested.connect(self.show_library)
        page.play_requested.connect(lambda: self._page_act(self.play_selected))
        page.prepare_requested.connect(lambda: self._page_act(self.prepare_selected))
        page.repair_requested.connect(lambda: self._page_act(self.repair_sandbox))
        page.update_requested.connect(lambda: self._page_act(self.update_selected_game))
        page.open_folder_requested.connect(lambda: self._page_act(self.open_folder_selected))
        page.full_loader = self._load_full_shot  # the larger view's full-size picture (#15)
        page.catalog_provider = self.catalog_service  # the Me gusta / Me encanta store (#14)
        # a runner or renderer chosen in the software section (#13) updates every facts line
        page.software.record_changed.connect(self._update_game)
        self.game_menu.aboutToShow.connect(self._page_select)
        return page

    def _build_empty(self) -> QWidget:
        tr = self.tr_
        page = QFrame()
        page.setObjectName("emptyPage")
        column = QVBoxLayout(page)
        column.setSpacing(14)
        column.addStretch(1)
        mark = QLabel()
        mark.setPixmap(art.brand_mark(72))
        mark.setAccessibleName(tr("app.title"))
        column.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addSpacing(6)
        title = QLabel(tr("library.empty.title"))
        title.setObjectName("emptyStateTitle")
        title.setProperty("role", "title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(title)
        self.empty_label = label(tr("library.empty"), "secondary")
        self.empty_label.setObjectName("emptyStateLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.empty_label)
        column.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addStretch(1)
        empty_add = push(tr("action.add"), "emptyAddButton", role="primary", icon_name="add",
                         icon_color=t.ON_ACCENT, height=t.PRIMARY_H)
        empty_add.clicked.connect(self.open_add)
        browse = push(self.catalog_text("nav.browse"), "emptyCatalogButton", icon_name="catalog",
                      height=t.PRIMARY_H)
        browse.clicked.connect(self.show_catalog)
        row.addWidget(empty_add)
        row.addWidget(browse)
        row.addStretch(1)
        column.addLayout(row)
        column.addStretch(2)
        return page

    # --- measured layout ---------------------------------------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Resize and watched is self.library_page:
            QTimer.singleShot(0, self, self._fit_library)
        elif event.type() == QEvent.Type.Resize and watched is self.library_toolbar:
            self._fit_toolbar()
        elif watched is self.details_toggle and event.type() in (
                QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._details_by_mouse = event.type() == QEvent.Type.MouseButtonPress
        elif (event.type() == QEvent.Type.KeyPress and watched is self.game_list
              and event.key() == Qt.Key.Key_Space and not event.isAutoRepeat()):
            item = self.game_list.currentItem()
            if item is not None and not item.isHidden() and item.data(covers.KIND_ROLE) == "action":
                self._fire_card(item.data(GAME_ID_ROLE))
                return True
        return super().eventFilter(watched, event)

    def hero_height(self, page_height: int) -> int:
        return max(HERO_MIN, min(HERO_MAX, round(page_height * HERO_SHARE)))

    def _fit_library(self) -> None:
        page = self.library_page
        if page.height() <= 0:
            return
        hero_h = self.hero_height(page.height())
        if self.hero.height() != hero_h:
            self.hero.setFixedHeight(hero_h)
        margins = self.hero.layout().contentsMargins()
        cover_h = min(300, hero_h - margins.top() - margins.bottom())
        size = QSize(round(cover_h / t.COVER_RATIO), cover_h)
        if self.cover.size() != size:
            self.cover.setFixedSize(size)
        self._render_logo()

    def _fit_toolbar(self) -> None:
        """Drop the add button's word before anything gets clipped on narrow windows."""
        layout = self.library_toolbar.layout()
        margins = layout.contentsMargins()
        fixed = sum(layout.itemAt(i).sizeHint().width() for i in range(layout.count())
                    if layout.itemAt(i).widget() not in (self.search_input, self.add_button))
        word = self.tr_("action.add")
        full = self.add_button.fontMetrics().horizontalAdvance(word) + 18 + 46
        spacing = layout.spacing() * (layout.count() - 1)
        room = self.library_toolbar.width() - margins.left() - margins.right() - fixed - spacing
        compact = room - self.search_input.minimumWidth() < full
        self.add_button.setText("" if compact else word)
        self.add_button.setFixedWidth(t.CONTROL_H if compact else full)

    def _chain_focus(self) -> None:
        """Tab goes through the sidebar, the hero's actions, the toolbar, then the grid."""
        chain = [self.library_nav, self.catalog_nav, self.downloads_nav, self.update_pill,
                 self.settings_button, self.help_button, self.play_button, self.prepare_button,
                 self.repair_button, self.update_game_button, self.more_button,
                 self.details_toggle, *self.filter_chips.values(), self.search_input,
                 self.add_button, self.game_list]
        for first, second in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(first, second)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence.StandardKey.Find, self, self._focus_search)
        QShortcut(QKeySequence.StandardKey.New, self, self.open_add)

    def _focus_search(self) -> None:
        if self.views.currentWidget() is self.catalog_page and self.catalog_panel is not None:
            if self.catalog_panel.downloads_shown():
                self.show_catalog()  # Descargas has no search: Ctrl+F goes to Catálogo
            self.catalog_panel.search_input.setFocus()
        else:
            self.search_input.setFocus()

    # --- views -------------------------------------------------------------------------

    def _set_title(self, key: str | None) -> None:
        if key is None:
            self.context_bar.hide()
            return
        text = self.catalog_text(f"nav.{key}")
        self.view_title.setText(text)
        self.view_title.setAccessibleName(text)
        self.context_bar.show()

    def show_library(self) -> None:
        leaving_page = self.views.currentWidget() is self.game_page
        self.library_nav.setChecked(True)
        self.views.setCurrentWidget(self.pages)
        self._set_title(None)
        if leaving_page:
            self.game_list.setFocus()  # back where the reader was: the selected card

    def game_page_shown(self) -> bool:
        return self.views.currentWidget() is self.game_page

    def open_game_page(self, game_id: str | None = None, *, keyboard: bool = True) -> None:
        """Detalles: the selected game (or ``game_id``) on a page of its own (#12).

        From the keyboard the focus lands on Jugar (or Volver); after a mouse click it rests on the
        page itself, so no white ring appears on a button nobody pressed. Escape works either way.
        """
        if game_id is not None and game_id != self.selected_id():
            self._select(game_id)
        game = self.selected_game()
        if game is None or self._closing:
            return
        self.game_page.open(game)
        self.library_nav.setChecked(True)
        self.views.setCurrentWidget(self.game_page)
        self._set_title(None)  # the page opens on its own full-bleed hero
        self._sync_game_page()
        self._sync_actions()
        if self.message.isVisible():
            self.game_page.show_message(self.message.text(),
                                        error=self.message.property("tone") == "error")
        self._fetch_runtimes(self._store_runtimes, lambda _message: None)  # fresh, in a worker
        self._load_page_info(game)
        if keyboard:
            target = self.game_page.play if self.game_page.play.isEnabled() else self.game_page.back
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.game_page.setFocus(Qt.FocusReason.MouseFocusReason)

    def _page_select(self) -> None:
        """Page actions act on the page's game: make sure it is the selected one."""
        page_id = self.game_page.game_id()
        if self.game_page_shown() and page_id and page_id != self.selected_id():
            self._select(page_id)

    def _page_act(self, action: Callable[[], Any]) -> None:
        self._page_select()
        if self.selected_id() == self.game_page.game_id():
            action()

    def _sync_game_page(self) -> None:
        """Refill the open page from its record; leave it when the record is gone."""
        page_id = self.game_page.game_id()
        if not page_id:
            return
        game = self._games.get(page_id)
        if game is None:
            if self.game_page_shown():
                self.show_library()
            return
        self.game_page.set_game(game, self._status(game))
        self.game_page.set_runtime(self._page_runtime(game))

    def _page_runtime(self, game: dict) -> str:
        """The runtime the record really runs with, by its name; never "Automático"."""
        tr = self.tr_
        if not self._runtimes_loaded:
            return tr("page.runtime.checking")
        runtime_id = game.get("runtime_id") or "auto"
        if runtime_id == "auto":
            usable = [r for r in self._runtimes if r.get("available", True)]
            if not usable:
                return tr("page.runtime.none")
            return usable[0].get("name") or usable[0].get("id", "")
        found = next((r for r in self._runtimes if r.get("id") == runtime_id), None)
        if found is None:
            return tr("page.runtime.missing", name=runtime_id.split(":", 1)[-1])
        name = found.get("name") or runtime_id
        return name if found.get("available", True) else tr("page.runtime.unavailable", name=name)

    @staticmethod
    def _page_identity(game: dict) -> tuple:
        return tuple(str(game.get(k) or "") for k in ("source_key", "name", "art_appid", "app_id"))

    def _load_page_info(self, game: dict) -> None:
        """The matched catalog game's description, screenshots, genres and date, in workers:
        the catalog's cache first, then (once per session) Steam through the catalog."""
        game_id = game["id"]
        identity = self._page_identity(game)
        cached = self._page_info.get(game_id)
        if cached is not None and cached[0] == identity:
            self.game_page.apply_info(game_id, cached[1])
            if cached[2] or not cached[1] or artwork.page_complete(cached[1]):
                return
            self._fetch_page_info(game, identity)
            return
        try:
            catalog = self.catalog_service()
        except Exception:  # noqa: BLE001 - no catalog: the page shows the record only
            return
        if not supports(catalog, "get_game"):
            return
        record = dict(game)

        def done(result: object) -> None:
            info = result if isinstance(result, dict) else {}
            self._page_info[game_id] = (identity, info, False)
            self.game_page.apply_info(game_id, info)
            if info and not artwork.page_complete(info):
                self._fetch_page_info(record, identity)

        self._runner.start(f"page:{game_id}",
                           guarded(lambda: artwork.library_details(catalog, record)), done,
                           lambda _message: None)

    def _fetch_page_info(self, game: dict, identity: tuple) -> None:
        if self._closing or not supports(self.catalog_service(), "game_art"):
            return
        game_id, catalog, cancel = game["id"], self.catalog_service(), self._cancel

        def done(result: object) -> None:
            info = result if isinstance(result, dict) else {}
            previous = self._page_info.get(game_id, (identity, {}, True))[1]
            info = info or previous
            # an answer with Steam's data is kept for the session; an empty one (Steam did not answer:
            # no description and no screenshot) is asked again the next time the reader opens the page
            arrived = bool(info.get("description") or info.get("screenshot_paths"))
            self._page_info[game_id] = (identity, info, arrived)
            self.game_page.apply_info(game_id, info)

        def failed(_message: str) -> None:
            cached = self._page_info.get(game_id)
            if cached is not None:
                self._page_info[game_id] = (cached[0], cached[1], False)  # asked again on the next open

        self._runner.start(f"page:{game_id}:fetch",
                           guarded(lambda: artwork.library_details(catalog, game, fetch=True,
                                                                   cancel=cancel)),
                           done, failed)

    def _load_full_shot(self, key: str, index: int, done: Callable[[str], Any]) -> None:
        """The full-size file of the page's screenshot ``index`` (catalog game ``key``), in a worker;
        ``done("")`` keeps the thumbnail (no catalog, no full-size file, or closing)."""
        try:
            catalog = self.catalog_service()
        except Exception:  # noqa: BLE001 - no catalog: the thumbnail stays
            done("")
            return
        if self._closing or not supports(catalog, "game_screenshot"):
            done("")
            return
        cancel = self._cancel
        self._runner.start(f"pageshot:{key}:{index}",
                           guarded(lambda: catalog.game_screenshot(key, index, cancel=cancel)),
                           lambda result: done(result if isinstance(result, str) else ""),
                           lambda _message: done(""))

    def show_catalog(self) -> None:
        self.catalog_nav.setChecked(True)
        self.views.setCurrentWidget(self.catalog_page)
        self._set_title("catalog")
        self._ensure_catalog()
        if self.catalog_panel is not None:
            self.catalog_panel.show_browse()
            self.catalog_panel.search_input.setFocus()

    def show_downloads(self) -> None:
        """The Descargas destination, hosted by the catalog workspace."""
        self.downloads_nav.setChecked(True)
        self.views.setCurrentWidget(self.catalog_page)
        self._set_title("downloads")
        self._ensure_catalog()
        if self.catalog_panel is not None:
            self.catalog_panel.show_downloads()
            self.catalog_panel.job_list.setFocus()

    def show_software(self) -> None:
        """The Software page (#13): runners and translation layers, re-read on arrival."""
        arriving = self.views.currentWidget() is not self.software_page
        self.software_nav.setChecked(True)
        self.views.setCurrentWidget(self.software_page)
        self._set_title("software")
        if arriving:  # clicked and toggled both land here: read once per visit
            self.software_page.refresh()

    def _on_panel_page(self, page: str) -> None:
        if self.views.currentWidget() is not self.catalog_page:
            return
        if page == "game":  # the game page opens on its own full-bleed hero
            self.context_bar.hide()
            return
        if page == "catalog" and self.catalog_nav.isChecked():
            self._set_title("catalog")
            return
        if page == "downloads":
            self.show_downloads()
        else:
            self.show_catalog()

    def _on_activity(self, count: int) -> None:
        self._install_count = count
        self.downloads_badge.setText(str(count) if count else "")
        self.downloads_badge.setVisible(count > 0)
        name = self.catalog_text("nav.downloads")
        self.downloads_nav.setAccessibleName(
            self.catalog_text("downloads.active", name=name, count=count) if count else name)

    def _default_catalog_service(self) -> Any:
        data_dir = getattr(self.service, "data_dir", None)
        if not data_dir:
            raise RuntimeError(self.catalog_text("catalog.no_data_dir"))
        from gamedock.catalog import CatalogService  # lazy: no catalog work at startup

        return CatalogService(data_dir)

    def _default_install_service(self) -> Any:
        from gamedock.install_pipeline import InstallService  # lazy

        return InstallService(getattr(self.service, "data_dir", ""), self.service,
                              self.catalog_service())

    def catalog_service(self) -> Any:
        """The window's one catalog service, built on first need (may raise)."""
        if self._catalog_service is None:
            self._catalog_service = self.catalog_service_factory()
        return self._catalog_service

    def install_service(self) -> Any:
        """The window's one install service, or None when it cannot be built."""
        if self._install_service is None:
            try:
                self._install_service = self.install_service_factory()
            except Exception:  # noqa: BLE001 - installs stay hidden; the library keeps working
                return None
        return self._install_service

    def _ensure_catalog(self) -> None:
        if self.catalog_panel is not None or self._closing:
            return
        try:
            catalog_service = self.catalog_service()
            if not supports(catalog_service, "search_games"):  # the workspace needs the grouped API
                raise NotImplementedError("search_games")
        except Exception as exc:  # noqa: BLE001 - shown in place; the library stays usable
            text = self.catalog_text("catalog.unavailable", message=str(exc) or type(exc).__name__)
            self.catalog_unavailable.setText(text)
            self.catalog_unavailable.setAccessibleName(text)
            _repolish(self.catalog_unavailable)
            self.catalog_unavailable.show()
            return
        self.catalog_unavailable.hide()
        panel = self._make_catalog_panel(catalog_service)
        panel.game_added.connect(self._on_catalog_game_added)
        panel.idle.connect(self._on_idle)
        panel.page_changed.connect(self._on_panel_page)
        panel.activity_changed.connect(self._on_activity)
        self._catalog_layout.insertWidget(1, panel, 1)
        panel.show()
        self.catalog_panel = panel

    def _make_catalog_panel(self, catalog_service: Any) -> QWidget:
        from gamedock.ui.catalog_games import CatalogWorkspace

        workspace = CatalogWorkspace(catalog_service, self.service, self.install_service,
                                     self.images, self.tr_.language, self.catalog_page)
        workspace.library_changed.connect(self._on_library_changed)
        workspace.play_requested.connect(self.play_game)
        workspace.install_started.connect(self._on_install_started)
        workspace.set_library(list(self._games.values()))
        return workspace

    def _on_library_changed(self, game_id: str) -> None:
        """An install finished: refresh the library in place (the reader stays where they are)."""
        if not self._closing:
            self.reload(select_id=self.selected_id() or game_id)

    def _on_install_started(self, title: str, update: bool) -> None:
        text_key = "op.update_queued" if update else "op.install_queued"
        self.notice.show_text(self.tr_(text_key, name=title), self.tr_("notice.view"))

    def _on_catalog_game_added(self, game_id: str) -> None:
        """A catalog install or download was registered: show it in the library."""
        if self._closing:
            return
        self.search_input.clear()
        self._set_filter("all")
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
        grid = self.game_list
        grid.blockSignals(True)
        grid.clear()
        for game in sorted(games, key=lambda g: g["name"].casefold()):
            item = QListWidgetItem()
            self._fill_item(item, game)
            grid.addItem(item)
        if 0 < len(games) <= 2:
            for key, text_key, icon_name in ((ACTION_ADD, "card.add", "add"),
                                             (ACTION_BROWSE, "card.browse", "catalog")):
                item = QListWidgetItem()
                covers.set_card(item, title=self.tr_(text_key), caption="", key=key,
                                kind="action", icon_name=icon_name, language=self.tr_.language)
                grid.addItem(item)
        grid.blockSignals(False)
        self.count_label.setText(self.tr_.count(len(games)))
        self.pages.setCurrentIndex(0 if games else 1)
        self.search_input.setEnabled(bool(games))
        self._apply_filter()
        self._select(current)
        self._refresh_card_art()
        self._queue_art(games)
        self._share_library()
        QTimer.singleShot(0, self, self._fit_library)

    def _fill_item(self, item: QListWidgetItem, game: dict) -> None:
        text, color = self._status(game, short=True)
        covers.set_card(item, title=game["name"], caption=text, key=game["id"], dot=color,
                        badge="update" if game["id"] in self._game_updates else "",
                        language=self.tr_.language)
        self._set_item_art(item, game)

    def _set_item_art(self, item: QListWidgetItem, game: dict) -> None:
        size = self.game_list.cover_size()
        path = game.get("cover_path", "")
        pixmap = (self.images.request(path, size.width(), size.height(), images.FILL,
                                      self.devicePixelRatioF()) if path else None)
        if pixmap is not None and self.images.is_landscape(path):
            pixmap = None  # a header or logo cropped to 2:3 says nothing: typographic cover
        item.setData(covers.ART_ROLE, pixmap)

    def _refresh_card_art(self) -> None:
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            game = self._games.get(item.data(GAME_ID_ROLE))
            if game is not None:
                self._set_item_art(item, game)

    def _on_image_loaded(self, key: str) -> None:
        path = key.split("|", 2)[2]
        if self.images.is_landscape(path):
            # a landscape cover cannot fill a 2:3 card: library_art swaps in Steam's portrait one
            self._queue_art([g for g in self._games.values() if g.get("cover_path") == path],
                            force=True)
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            game = self._games.get(item.data(GAME_ID_ROLE))
            if game is not None and game.get("cover_path") == path:
                self._set_item_art(item, game)
        if path == self._logo_path:
            self._render_logo()
        game = self.selected_game()
        if game is not None and path == game.get("cover_path"):
            self._sync_hero_cover()

    def _is_game_item(self, item: QListWidgetItem | None) -> bool:
        return item is not None and item.data(covers.KIND_ROLE) == "game"

    def _select(self, game_id: str | None) -> None:
        target = None
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            if item.isHidden() or not self._is_game_item(item):
                continue
            if target is None or item.data(GAME_ID_ROLE) == game_id:
                target = item
                if item.data(GAME_ID_ROLE) == game_id:
                    break
        if target is not None:
            self.game_list.setCurrentItem(target)
            self._shown_id = target.data(GAME_ID_ROLE)
        else:
            self._shown_id = None
        self._show_details()

    def _set_filter(self, key: str) -> None:
        self._filter = key
        self.filter_chips[key].setChecked(True)
        self._apply_filter()

    def _passes(self, game: dict, query: str) -> bool:
        if query and query not in game.get("name", "").casefold():
            return False
        if self._filter == "installed":
            return game.get("status") in ("prepared", "exited", "running")
        if self._filter == "updates":
            return game["id"] in self._game_updates
        return True

    def _apply_filter(self) -> None:
        query = self.search_input.text().strip().casefold()
        visible = 0
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            if not self._is_game_item(item):
                item.setHidden(bool(query) or self._filter != "all")
                continue
            game = self._games.get(item.data(GAME_ID_ROLE), {})
            shown = self._passes(game, query)
            item.setHidden(not shown)
            visible += shown
        self.no_match.setVisible(bool(self._games) and visible == 0)
        current = self.game_list.currentItem()
        if current is None or current.isHidden() or not self._is_game_item(current):
            shown = self._shown_id if self._shown_id in self._visible_ids() else None
            self._select(shown)

    def _visible_ids(self) -> set[str]:
        return {self.game_list.item(r).data(GAME_ID_ROLE) for r in range(self.game_list.count())
                if not self.game_list.item(r).isHidden()
                and self._is_game_item(self.game_list.item(r))}

    def selected_id(self) -> str | None:
        item = self.game_list.currentItem()
        if self._is_game_item(item) and not item.isHidden():
            return item.data(GAME_ID_ROLE)
        if self._shown_id in self._games and self._shown_id in self._visible_ids():
            return self._shown_id
        return None

    def selected_game(self) -> dict | None:
        game_id = self.selected_id()
        return self._games.get(game_id) if game_id else None

    def _on_selection(self, current: QListWidgetItem | None, *_args: object) -> None:
        if not self._is_game_item(current):
            return  # an action card keeps the hero on the last game
        self._shown_id = current.data(GAME_ID_ROLE)
        self._hide_message()
        self._show_details()

    def _on_card_activated(self, item: QListWidgetItem) -> None:
        """Enter or a double click: an action card acts, a game card plays."""
        if item.data(covers.KIND_ROLE) == "action":
            self._fire_card(item.data(GAME_ID_ROLE))
        elif self._is_game_item(item):
            self.play_selected()

    def _on_card_clicked(self, item: QListWidgetItem) -> None:
        """One click acts on Añadir juego / Explorar catálogo (#11); a game card only selects."""
        if item is not None and item.data(covers.KIND_ROLE) == "action":
            self._fire_card(item.data(GAME_ID_ROLE))

    def _fire_card(self, key: str) -> None:
        # a double click delivers a click and an activation: the second one is the same request
        now = time.monotonic()
        last_key, last_at = self._card_fired
        if key == last_key and now - last_at < QApplication.doubleClickInterval() / 1000:
            return
        self._card_fired = (key, now)
        if key == ACTION_ADD:
            self.open_add()
        elif key == ACTION_BROWSE:
            self.show_catalog()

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

    def _status(self, game: dict, *, short: bool = False) -> tuple[str, str]:
        """The status words and dot colour of one record."""
        tr = self.tr_
        status = game.get("status", "new")
        if status == "running":
            return tr("status.running"), t.OK
        if status == "failed":
            error = (game.get("last_error") or "").strip()
            return (error.splitlines()[0] if error and not short else tr("status.failed")), t.FAIL
        if game.get("id") in self._game_updates:
            return tr("status.update"), t.ACCENT
        if status in ("prepared", "exited"):
            return tr("status.ready"), t.OK
        return tr("status.needs_prepare"), t.TEXT_3

    def _state_text(self, game: dict) -> str:
        return self._status(game)[0]

    def _runtime_name(self, runtime_id: str) -> str:
        if runtime_id in ("", "auto"):
            return self.tr_("runtime.auto")
        for runtime in self._runtimes:
            if runtime.get("id") == runtime_id:
                return runtime.get("name") or runtime_id
        return runtime_id

    def _resolved_runtime(self, runtime_id: str) -> str:
        """The runtime a record really uses: its own, or the first available one for auto."""
        if runtime_id not in ("", "auto"):
            return self._runtime_name(runtime_id)
        for runtime in self._runtimes:
            if runtime.get("available", True):
                return runtime.get("name") or runtime.get("id", "")
        return ""  # not known yet (or none): the facts line leaves it out, never "Automático"

    def _facts_text(self, game: dict) -> str:
        tr = self.tr_
        parts = [tr(f"platform.{game.get('platform', 'linux')}")]
        if game.get("platform") == "windows":
            parts.append(self._resolved_runtime(game.get("runtime_id", "auto")))
        if game.get("engine") == "unreal":
            renderer = game.get("renderer", "auto")
            if renderer != "auto":
                parts.append(tr(f"renderer.{renderer}"))
            parts.append(tr("screen.fullscreen" if game.get("fullscreen") else "screen.windowed"))
        if game.get("installed_label"):
            parts.append(game["installed_label"])
        return "  ·  ".join(part for part in parts if part)

    def _show_details(self) -> None:
        game = self.selected_game()
        has_game = game is not None
        if game is None:
            self.name_label.setText("")
            self.status_label.setText("")
            self.facts.setText("")
            self.hero.set_art("", "", "")
            self.cover.set_cover("", "")
            self._logo_path = ""
            self.logo_label.hide()
            self.name_label.show()
        else:
            self.name_label.setText(game["name"])
            self.name_label.setAccessibleName(game["name"])
            text, color = self._status(game)
            self.status_label.setText(text)
            self.status_label.setAccessibleName(text)
            self.status_label.setProperty("state", game.get("status", "new"))
            self.status_dot.set_color(color)
            self.facts.setText(self._facts_text(game))
            self.facts.setToolTip(game.get("exe", ""))
            hero_path = game.get("hero_path", "")
            self.hero.set_art(hero_path, game.get("cover_path", ""), game["name"])
            self.cover.set_cover(game.get("cover_path", ""), game["name"])
            self.cover.setAccessibleName(self.tr_("art.cover", name=game["name"])
                                         if game.get("cover_path") else self.tr_("art.monogram"))
            self._sync_hero_cover()
            self._logo_path = game.get("logo_path", "") if hero_path or game.get("logo_path") else ""
            self._render_logo()
        self._sync_game_page()
        self._sync_actions(has_game)
        running = has_game and game.get("status") == "running"
        if running and not self._poll.isActive():
            self._poll.start()
        elif not running:
            self._poll.stop()

    def _sync_hero_cover(self) -> None:
        """The 2:3 cover sits beside the title only while no wide art fills the hero."""
        game = self.selected_game() or {}
        wide = bool(game.get("hero_path")) or self.images.is_landscape(game.get("cover_path", ""))
        self.cover.setVisible(bool(game) and not wide)

    def _render_logo(self) -> None:
        """Contain-fit the record's logo in a box that scales with the hero; else the title."""
        path = self._logo_path
        if not path:
            self.logo_label.hide()
            self.name_label.show()
            return
        box_w, box_h = logo_box(self.hero.height(), self._hero_info.width() or 440)
        pixmap = self.images.request(path, box_w, box_h, images.LOGO, self.devicePixelRatioF())
        if pixmap is None:
            self.logo_label.setVisible(False)
            self.name_label.setVisible(True)
            return
        self.logo_label.setPixmap(pixmap)
        self.logo_label.setProperty("logoSource", path)
        self.logo_label.setAccessibleName(self.name_label.text())
        size = pixmap.deviceIndependentSize().toSize()
        self.logo_label.setFixedSize(size)
        self.logo_label.show()
        self.name_label.hide()

    def _sync_actions(self, has_game: bool | None = None) -> None:
        if has_game is None:
            has_game = self.selected_game() is not None
        game = self.selected_game() or {}
        game_id = game.get("id", "")
        busy = bool(game_id) and self._runner.any_busy(f"op:{game_id}:")
        allowed = has_game and not busy and not self._closing
        running = has_game and game.get("status") == "running"
        self.play_button.setEnabled(allowed and not running)
        self.prepare_button.setEnabled(allowed and not running)
        self.prepare_button.setVisible(has_game and game.get("status", "new") in ("new", "failed"))
        self.repair_button.setVisible(has_game and self._needs_repair(game))
        self.repair_button.setEnabled(not self._runner.is_busy("op:sandbox:repair")
                                      and not self._closing)
        update = self._game_updates.get(game_id)
        if update and update.get("new_label"):
            text = self.tr_("action.update_to", label=update["new_label"])
            self.update_game_button.setText(text)
            self.update_game_button.setAccessibleName(text)
        self.update_game_button.setVisible(bool(update))
        self.update_game_button.setEnabled(allowed and not running)
        self.more_button.setEnabled(has_game and not self._closing)
        for action in self.menu_actions.values():
            action.setEnabled(allowed)
        self.details_toggle.setVisible(has_game)
        self.add_button.setEnabled(not self._closing)
        page_game = self._games.get(self.game_page.game_id())
        if page_game is not None:
            self._sync_page_actions(page_game)

    def _sync_page_actions(self, game: dict) -> None:
        """The page offers the hero's actions with the same states (computed for its record)."""
        game_id = game["id"]
        busy = self._runner.any_busy(f"op:{game_id}:")
        allowed = not busy and not self._closing
        running = game.get("status") == "running"
        update = self._game_updates.get(game_id)
        self.game_page.set_actions({
            "play": allowed and not running,
            "prepare_visible": game.get("status", "new") in ("new", "failed"),
            "prepare": allowed and not running,
            "repair_visible": self._needs_repair(game),
            "repair": not self._runner.is_busy("op:sandbox:repair") and not self._closing,
            "update_visible": bool(update),
            "update": allowed and not running,
            "update_text": self.tr_("action.update_to", label=update["new_label"])
            if update and update.get("new_label") else "",
            "more": not self._closing,
        })

    def _needs_repair(self, game: dict) -> bool:
        return game.get("id") in self._repair or "repair_sandbox" in (
            game.get("action"), game.get("last_action"))

    def _show_message(self, text: str, *, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("tone", "error" if error else "")
        self.message.setStyleSheet(f"color: {t.FAIL};" if error else f"color: {t.TEXT_2};")
        self.message.setAccessibleName(text)
        self.message.show()
        if self.game_page.game_id() and self.game_page.game_id() == self.selected_id():
            self.game_page.show_message(text, error=error)

    def _hide_message(self) -> None:
        self.message.hide()
        self.game_page.hide_message()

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

    def _note_repair(self, game_id: str, checks: list[dict] | None, action: str = "") -> None:
        wants = action == "repair_sandbox" or any(
            check.get("action") == "repair_sandbox" and not check.get("passed")
            for check in checks or [])
        if wants:
            self._repair.add(game_id)
        else:
            self._repair.discard(game_id)

    def prepare_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id, name = game["id"], game["name"]

        def done(result: dict) -> None:
            self._note_repair(game_id, result.get("checks"), result.get("action", ""))
            self._refresh_one(game_id, result.get("status", "prepared"))
            message = result.get("message", "")
            failed = result.get("status") == "failed"
            key = "op.prepare_failed" if failed else "op.prepared"
            self._report(game_id, self.tr_(key, message=message), error=failed)
            if failed and result.get("checks") and not self._closing:
                ReportDialog("prepareResultDialog", self.tr_("prepare.title", name=name),
                             self.tr_, result["checks"], "", result.get("log_path", ""),
                             message, self, on_action=self._run_check_action).open()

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
                self._repair.discard(game_id)
                self._set_status(game_id, "running")
                self._report(game_id, self.tr_("op.started", pid=result.get("pid"),
                                               message=message).strip())
            else:
                self._note_repair(game_id, result.get("checks"), result.get("action", ""))
                self._set_status(game_id, "failed", message)
                self._report(game_id, self.tr_("op.launch_failed", message=message), error=True)

        def failed(message: str) -> None:
            self._report(game_id, self.tr_("op.launch_failed", message=message), error=True)

        self._run("launch", game_id, lambda: self.service.launch_game(game_id), done, failed,
                  self.tr_("op.launching", name=name))

    def play_game(self, game_id: str) -> None:
        """Select ``game_id`` in the library and play it (Jugar from Descargas or a page)."""
        self.show_library()
        if game_id not in self._games:
            self.reload(select_id=game_id)
        self.search_input.clear()
        self._set_filter("all")
        self._select(game_id)
        if self.selected_id() == game_id:
            self.play_selected()

    def repair_sandbox(self, report: Callable[[str, bool], None] | None = None) -> None:
        """``repair_sandbox()`` in a worker, then the portal check again; one line either way."""
        game = self.selected_game()
        game_id = game["id"] if game else ""
        key = "op:sandbox:repair"
        if self._closing or not supports(self.service, "repair_sandbox"):
            return

        def say(text: str, ok: bool) -> None:
            self._report(game_id, text, error=not ok)
            if callable(report):
                report(text, ok)
            self._sync_actions()

        def checked(health: object) -> None:
            data = health if isinstance(health, dict) else {}
            if data.get("ok", True):
                self._repair.discard(game_id)
                if game_id in self._games:
                    self._games[game_id] = dict(self._games[game_id], last_action="", action="")
                say(self.tr_("op.repaired_check"), True)
            else:
                say(data.get("message") or self.tr_("op.repair_failed", message=""), False)

        def done(result: object) -> None:
            if result is UNSUPPORTED:
                say(self.tr_("op.unavailable"), False)
                return
            data = result if isinstance(result, dict) else {}
            if not data.get("ok"):
                say(self.tr_("op.repair_failed", message=data.get("message", "")), False)
                return
            if supports(self.service, "sandbox_health"):
                self._runner.start("op:sandbox:check", guarded(self.service.sandbox_health),
                                   checked, lambda message: say(message, False))
            else:
                checked({"ok": True})

        def failed(message: str) -> None:
            say(self.tr_("op.repair_failed", message=message), False)

        if self._runner.start(key, guarded(self.service.repair_sandbox), done, failed):
            self._show_message(self.tr_("op.repairing"))
            self._sync_actions()

    def _run_check_action(self, action: str, report: Callable[[str, bool], None]) -> None:
        """A check's ``action`` names a GameService method the UI offers as a button."""
        if action == "repair_sandbox":
            self.repair_sandbox(report)

    def desktop_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        game_id = game["id"]

        def done(result: dict) -> None:
            self._hide_message()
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
            self._hide_message()
            self._note_repair(game_id, result.get("checks"))
            self._sync_actions()
            if not self._closing:
                ReportDialog("diagnosticsDialog", self.tr_("diag.title", name=name), self.tr_,
                             result.get("checks", []), result.get("log_tail", ""),
                             result.get("log_path", ""), parent=self,
                             on_action=self._run_check_action).open()

        def failed(message: str) -> None:
            self._report(game_id, self.tr_("op.error", message=message), error=True)

        self._run("diagnose", game_id, lambda: self.service.diagnose_game(game_id), done,
                  failed, self.tr_("op.diagnosing"))

    def open_folder_selected(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        folder = game.get("install_dir") or game.get("working_dir") or str(
            Path(game.get("exe", "")).parent)
        if folder:
            self.open_url(QUrl.fromLocalFile(folder))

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
            if status == "failed" or result.get("action"):
                self._note_repair(game_id, None, result.get("action", ""))
            elif status == "running":
                self._repair.discard(game_id)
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
        if not game_id or game_id == self.selected_id():
            self._show_message(text, error=error)
        self._sync_actions()

    def _on_idle(self) -> None:
        self._sync_actions()
        if self._closing:
            self.close()

    # --- artwork for records without it (once per session) -----------------------------

    def _queue_art(self, games: list[dict], force: bool = False) -> None:
        if not self._art_supported or self._closing:
            return
        for game in games:
            game_id = game["id"]
            if game_id in self._art_asked:
                continue
            if not force and game.get("cover_path") and game.get("hero_path"):
                continue
            self._art_asked.add(game_id)
            self._art_queue.append(game_id)
        self._pump_art()

    def _pump_art(self) -> None:
        running = len([1 for game_id in self._art_asked if self._runner.is_busy(f"art:{game_id}")])
        while self._art_queue and running < ART_PARALLEL and self._art_supported:
            game_id = self._art_queue.pop(0)
            cancel = self._cancel

            def work(gid: str = game_id, stop: threading.Event = cancel) -> object:
                return self.service.game_art(gid, cancel=stop)

            if self._runner.start(f"art:{game_id}", guarded(work),
                                  lambda result, gid=game_id: self._on_art(gid, result),
                                  lambda _message: self._pump_art()):
                running += 1

    def _on_art(self, game_id: str, result: object) -> None:
        if result is UNSUPPORTED:
            self._art_supported = False
            self._art_queue.clear()
            return
        if isinstance(result, dict) and result.get("id") == game_id and game_id in self._games:
            merged = dict(self._games[game_id], **{k: result[k] for k in (
                "cover_path", "hero_path", "logo_path") if k in result})
            self._update_game(merged)
        self._pump_art()

    def _share_library(self) -> None:
        """Hand the records to the grouped catalog for its installed/update badges."""
        panel = self.catalog_panel
        if panel is not None and hasattr(panel, "set_library"):
            panel.set_library(list(self._games.values()))

    # --- updates -----------------------------------------------------------------------

    def check_updates_on_start(self) -> None:
        if self._closing or not supports(self.service, "settings"):
            return

        def loaded(values: object) -> None:
            if not isinstance(values, dict):
                return
            self._settings = values
            if values.get("check_app_updates") or values.get("check_game_updates"):
                self.check_updates_now()

        self._runner.start("settings:load", guarded(self.service.settings), loaded,
                           lambda _message: None)

    def check_updates_now(self, on_done: Callable[[dict | None, str], None] | None = None) -> None:
        if self._closing or not supports(self.service, "check_updates"):
            if on_done is not None:
                on_done(None, self.tr_("op.unavailable"))
            return
        cancel = self._cancel

        def done(report: object) -> None:
            if isinstance(report, dict):
                self.apply_update_report(report)
                if on_done is not None:
                    on_done(report, "")
            elif on_done is not None:
                on_done(None, self.tr_("op.unavailable"))

        def failed(message: str) -> None:
            if on_done is not None:
                on_done(None, message)

        emit = self.update_progress.emit

        def progress(info: object) -> None:
            try:
                emit("check", info)
            except RuntimeError:  # the window went away during shutdown
                pass

        if not self._runner.start("updates:check",
                                  guarded(lambda: self.service.check_updates(progress=progress,
                                                                             cancel=cancel)),
                                  done, failed) and on_done is not None:
            on_done(None, self.tr_("settings.checking"))

    def apply_update_report(self, report: dict) -> None:
        self._update_report = report
        app = report.get("app") or {}
        settings = self._settings or {}
        show_app = bool(app.get("available")) and settings.get("check_app_updates", True)
        if show_app and not self._restart_ready and not self._runner.is_busy("updates:apply"):
            self.update_pill.setText(self.tr_("nav.update_app"))
            self.update_pill.setToolTip(app.get("latest", "") if app.get("can_apply", True)
                                        else app.get("reason", ""))
            self.update_pill.setEnabled(bool(app.get("can_apply", True)))
            self.update_pill.setProperty("state", "available")
        self.update_pill.setVisible(show_app or self._restart_ready)
        games = report.get("games") or []
        if settings.get("check_game_updates", True):
            self._game_updates = {g["game_id"]: g for g in games if g.get("game_id")}
        else:
            self._game_updates = {}
        for row in range(self.game_list.count()):
            item = self.game_list.item(row)
            game = self._games.get(item.data(GAME_ID_ROLE))
            if game is not None:
                self._fill_item(item, game)
        self._apply_filter()
        self._show_details()
        if (show_app and app.get("can_apply", True) and settings.get("auto_apply_app_updates")
                and not self._restart_ready):
            self.apply_app_update_now(ask_restart=True)

    def _on_update_progress(self, kind: str, info: object) -> None:
        """Show an update's ``{"phase", "message"}`` in one line while it runs."""
        if self._closing or not isinstance(info, dict):
            return
        message = str(info.get("message") or "").strip()
        if not message or info.get("phase") == "done":
            return
        self.update_status.emit(message)
        if kind == "apply" and self._runner.is_busy("updates:apply"):
            width = self.update_pill.width() - 46
            self.update_pill.setText(self.update_pill.fontMetrics().elidedText(
                message, Qt.TextElideMode.ElideRight, max(60, width)))
            self.update_pill.setToolTip(message)

    def _on_update_pill(self) -> None:
        if self.update_pill.property("state") == "restart":
            self.restart_now()
        else:
            self.apply_app_update_now()

    def apply_app_update_now(self, *, ask_restart: bool = False) -> None:
        if self._closing or not supports(self.service, "apply_app_update"):
            return
        cancel = self._cancel

        def done(result: object) -> None:
            data = result if isinstance(result, dict) else {}
            self.update_status.emit("")
            if data.get("updated") and data.get("restart") is True:
                self.update_pill.setText(self.tr_("nav.restart"))
                self.update_pill.setIcon(icons.icon("refresh", t.ACCENT))
                self.update_pill.setProperty("state", "restart")
                self.update_pill.setEnabled(True)
                self.update_pill.show()
                self._restart_ready = True
                if ask_restart:
                    self._ask_restart(data.get("message", ""))
            elif data.get("updated"):
                self.update_pill.hide()
                self.notice.show_text(data.get("message") or self.tr_("nav.restart_not_needed"))
            else:
                self.update_pill.setText(self.tr_("nav.update_app"))
                self.update_pill.setEnabled(True)
                self.notice.show_text(data.get("message") or self.tr_("nav.update_failed"))

        def failed(message: str) -> None:
            self.update_pill.setText(self.tr_("nav.update_app"))
            self.update_pill.setEnabled(True)
            self.notice.show_text(f"{self.tr_('nav.update_failed')}: {message}")

        emit = self.update_progress.emit

        def progress(info: object) -> None:
            try:
                emit("apply", info)
            except RuntimeError:
                pass

        if self._runner.start("updates:apply",
                              guarded(lambda: self.service.apply_app_update(progress=progress,
                                                                            cancel=cancel)),
                              done, failed):
            self.update_pill.setText(self.tr_("nav.updating_app"))
            self.update_pill.setEnabled(False)

    def _ask_restart(self, message: str) -> None:
        box = QMessageBox(self)
        box.setObjectName("restartConfirm")
        box.setWindowTitle(self.tr_("update.restart.title"))
        box.setText(self.tr_("update.restart.title"))
        box.setInformativeText(message or self.tr_("update.restart.text"))
        now = box.addButton(self.tr_("update.restart.now"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self.tr_("update.restart.later"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(now)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.buttonClicked.connect(lambda clicked: self.restart_now() if clicked is now else None)
        box.open()

    def restart_now(self) -> None:
        """Close cleanly, then relaunch through ``restart_argv()`` (never while work runs)."""
        if not supports(self.service, "restart_argv"):
            return

        def done(argv: object) -> None:
            if isinstance(argv, list) and argv:
                self._restart_argv = [str(part) for part in argv]
                self.close()

        self._runner.start("updates:restart", guarded(self.service.restart_argv), done,
                           lambda message: self.notice.show_text(message))

    @staticmethod
    def _launch_detached(argv: list[str]) -> Any:
        return QProcess.startDetached(argv[0], argv[1:])

    def update_selected_game(self) -> None:
        game = self.selected_game()
        if game is None:
            return
        update = self._game_updates.get(game["id"])
        if not update:
            return
        self.start_install(update.get("key", ""), update.get("entry_id", ""), title=game["name"],
                           update_game_id=game["id"])

    def start_install(self, key: str, entry_id: str, *, title: str = "", link_url: str | None = None,
                      update_game_id: str | None = None, download_only: bool = False) -> bool:
        """Start an install in Descargas; False when the pipeline is not available."""
        self._ensure_catalog()
        panel = self.catalog_panel
        if panel is None or not hasattr(panel, "start_install"):
            self.notice.show_text(self.tr_("op.unavailable"))
            return False
        return bool(panel.start_install(key, entry_id, title=title, link_url=link_url,
                                        update_game_id=update_game_id,
                                        download_only=download_only))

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
            self._set_filter("all")
            self.reload(select_id=game["id"])

        self._open_game_dialog(GameDialog(self.tr_, self._runtimes, submit, parent=self,
                                          install_local=self.install_local))

    def install_local(self, path: str, name: str = "") -> None:
        """Hand a local archive or installer to the install pipeline (raises when unavailable)."""
        self._ensure_catalog()
        panel = self.catalog_panel
        if panel is None or not hasattr(panel, "start_local") or not panel.installs_available():
            raise RuntimeError(self.tr_("op.unavailable"))
        if not panel.start_local(path, name or None):
            raise RuntimeError(self.tr_("op.unavailable"))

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
            box.setIcon(QMessageBox.Icon.NoIcon)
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
        from gamedock.ui.settings_dialog import SettingsDialog

        def load(on_done: Callable[[list[dict]], None], on_error: Callable[[str], None]) -> None:
            # The dialog may close before the scan returns; drop late answers then.
            self._fetch_runtimes(
                lambda runtimes: on_done(runtimes) if shiboken6.isValid(dialog) else None,
                lambda message: on_error(message) if shiboken6.isValid(dialog) else None,
            )

        dialog = SettingsDialog(self, load)
        dialog.open()

    def settings_saved(self, key: str, values: dict) -> None:
        """Settings saved ``key`` (#13): a new default runner redraws everything that names it."""
        self._settings = dict(values)
        if key != "default_runtime_id" or self._closing:
            return

        def done(_runtimes: list[dict]) -> None:
            self._show_details()  # the library facts line
            self._sync_game_page()  # the open page's runtime row and its software section

        self._fetch_runtimes(done, lambda _message: None)
        if self.software_page.inventory is not None or self.views.currentWidget() is self.software_page:
            self.software_page.refresh()  # its runner rows mark the default «Por defecto»

    def open_help(self) -> None:
        HelpDialog(self.tr_, self).open()

    # --- lifecycle ---------------------------------------------------------------------

    def is_busy(self) -> bool:
        catalog_busy = self.catalog_panel is not None and self.catalog_panel.is_busy()
        return bool(self._runner.active_count) or catalog_busy

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        """Never kill games; cancel owned work and close once every worker has returned."""
        self._poll.stop()
        self._cancel.set()
        self._art_queue.clear()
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
        self._closing = True
        self.images.close()
        self.images.wait(2000)
        event.accept()
        argv, self._restart_argv = self._restart_argv, None
        if argv:
            self.restart_launcher(argv)
