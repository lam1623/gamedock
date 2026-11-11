"""The library game's own page (#12): Detalles opens it, Volver or Escape goes back to the library.

Same anatomy as the catalog game page (``catalog_games.GamePageView``): a full-bleed hero with the
logo or title, the status line and the actions; then the description and screenshots of the matched
catalog game on the left and how the game runs on the right; then the game's software (#13), its
files with Abrir carpeta, and the last error with Reparar when the record asks for it.

The page holds no service logic: the window fills it (record, status, resolved runtime, catalog
details, action states) and acts on its signals, exactly as it does for the library hero.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import components_view, fonts, images
from gamedock.ui import tokens as t
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.strings import Translator
from gamedock.ui.widgets import CoverLabel, ElideLabel, HeroBanner, StatusDot, icon_button, push
from gamedock.ui.workers import TaskRunner, guarded, supports

PAD_X = 40
RIGHT_MIN = 300
SHOT_GAP = 10
SHOTS = 6
LABEL_W = 132

SETUP_KEYS = ("platform", "runtime", "renderer", "screen", "profile", "installed")
FILE_KEYS = ("exe", "folder", "prefix", "userdata")
_MONTHS = {"jan": 1, "ene": 1, "feb": 2, "mar": 3, "apr": 4, "abr": 4, "may": 5, "jun": 6, "jul": 7,
           "aug": 8, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dec": 12, "dic": 12}


def release_text(raw: str, text: CatalogText) -> str:
    """'2024-09-10' or Steam's '10 SEP 2024' as '10 sep 2024' (es) / 'Sep 10 2024' (en); else as given."""
    raw = " ".join((raw or "").split())
    if not raw:
        return ""
    try:
        day = date.fromisoformat(raw[:10])
    except ValueError:
        parts = raw.replace(",", " ").split()
        numbers = [p for p in parts if p.isdigit()]
        month = next((_MONTHS[p[:3].casefold()] for p in parts if p[:3].casefold() in _MONTHS), 0)
        year = next((int(p) for p in numbers if len(p) == 4), 0)
        dom = next((int(p) for p in numbers if len(p) <= 2), 0)
        try:
            day = date(year, month, dom)
        except ValueError:
            return raw
    return f"{text.short_date(day.isoformat())} {day.year}"


def _value_label(name: str) -> QLabel:
    value = QLabel("")
    value.setObjectName(name)
    value.setProperty("role", "secondary")
    value.setWordWrap(True)
    value.setTextFormat(Qt.TextFormat.PlainText)
    value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    # long paths wrap at their separators; the label never asks the page for more width
    value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    value.setMinimumWidth(40)
    return value


def _card(name: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName(name)
    card.setProperty("role", "panel")
    box = QVBoxLayout(card)
    box.setContentsMargins(20, 16, 20, 16)
    box.setSpacing(10)
    return card, box


class GameView(QScrollArea):
    """One library record as a page of its own (``libraryGamePage``)."""

    back_requested = Signal()
    play_requested = Signal()
    prepare_requested = Signal()
    repair_requested = Signal()
    update_requested = Signal()
    open_folder_requested = Signal()

    def __init__(self, service, cache: images.ImageCache, tr: Translator, menu: QMenu,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tr_ = tr
        self.text = CatalogText(tr.language)
        self.images = cache
        self._game: dict = {}
        self._info: dict = {}
        # set by the window: full_loader(key, index, done) fetches a screenshot's full-size file (#15)
        self.full_loader: Callable[[str, int, Callable[[str], None]], Any] | None = None
        self._shots: list[str] = []
        self._shot_size = QSize(200, 113)
        # #14 marks: the catalog comes from ``catalog_provider`` (set by the window) or, when unset, from
        # the window's ``catalog_service``; reads and writes run in one worker thread, in click order
        self.catalog_provider: Callable[[], Any] | None = None
        self._mark_key = ""
        self._mark_token = 0
        self._marking = 0
        self._mark_seq = 0
        self._confirmed_mark = ""
        self._mark_runner = TaskRunner(self, max_threads=1)
        self.setObjectName("libraryGamePage")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("libraryGameBody")
        body.setProperty("role", "clear")
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 32)
        column.setSpacing(0)
        column.addWidget(self._build_hero(menu))
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setContentsMargins(PAD_X, 20, PAD_X, 0)
        self.columns.setSpacing(40)
        self.columns.addWidget(self._build_about(), 3)
        self.columns.addWidget(self._build_setup(service), 2)
        column.addLayout(self.columns)
        lower = QVBoxLayout()
        lower.setContentsMargins(PAD_X, 24, PAD_X, 0)
        lower.setSpacing(16)
        lower.addWidget(self._build_files())
        lower.addWidget(self._build_error())
        column.addLayout(lower)
        column.addStretch(1)
        self.setWidget(body)
        self.viewport().installEventFilter(self)
        cache.loaded.connect(self._on_image)
        for keys in (QKeySequence(Qt.Key.Key_Escape), QKeySequence(QKeySequence.StandardKey.Back)):
            shortcut = QShortcut(keys, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.back_requested)
        self._chain_focus()

    # --- building ------------------------------------------------------------------------

    def _build_hero(self, menu: QMenu) -> HeroBanner:
        tr = self.tr_
        hero = HeroBanner(self.images)
        hero.setObjectName("libraryGameHero")
        hero.setFixedHeight(340)
        hero.art_changed.connect(self._sync_cover)
        self.hero = hero
        box = QVBoxLayout(hero)
        box.setContentsMargins(PAD_X, 16, PAD_X, 24)
        box.setSpacing(12)
        self.back = push(tr("page.back"), "libraryBackButton", role="glass", icon_name="back",
                         height=32)
        self.back.clicked.connect(self.back_requested)
        box.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        box.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(28)
        box.addLayout(row)
        self.cover = CoverLabel(self.images, "libraryGameCover")
        self.cover.setFixedSize(160, 240)
        row.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignBottom)
        info_box = QWidget()
        info_box.setObjectName("libraryGameInfo")
        info_box.setProperty("role", "clear")
        info_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._info_box = info_box
        info = QVBoxLayout(info_box)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(10)
        info.addStretch(1)
        self.logo = QLabel()
        self.logo.setObjectName("libraryGameLogo")
        self.logo.hide()
        info.addWidget(self.logo)
        self.title = QLabel("")
        self.title.setObjectName("libraryGameTitle")
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setFont(fonts.px_font(36, QFont.Weight.Bold))
        info.addWidget(self.title)
        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_dot = StatusDot()
        self.status_dot.setObjectName("libraryGameDot")
        self.status = ElideLabel("")
        self.status.setObjectName("libraryGameStatus")
        self.status.setFont(fonts.px_font(t.BODY_PX, QFont.Weight.DemiBold))
        status_row.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.status, 1)
        info.addLayout(status_row)
        self.facts = ElideLabel("")
        self.facts.setObjectName("libraryGameFacts")
        self.facts.setProperty("role", "secondary")
        self.facts.setFont(fonts.numeric_font(t.SECONDARY_PX))
        info.addWidget(self.facts)
        self.message = ElideLabel("")
        self.message.setObjectName("libraryGameMessage")
        self.message.setProperty("role", "secondary")
        self.message.hide()
        info.addWidget(self.message)
        info.addSpacing(4)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.play = push(tr("action.play"), "libraryPlayButton", role="primary", tip=tr("tip.play"),
                         icon_name="play", icon_color=t.ON_ACCENT, height=t.PRIMARY_H,
                         filled_icon=True)
        self.play.setMinimumWidth(148)
        self.play.clicked.connect(self.play_requested)
        self.prepare = push(tr("action.prepare"), "libraryPrepareButton", role="glass",
                            tip=tr("tip.prepare"), icon_name="prepare", height=t.PRIMARY_H)
        self.prepare.clicked.connect(self.prepare_requested)
        self.repair = push(tr("action.repair"), "libraryRepairButton", role="glass",
                           tip=tr("tip.repair"), icon_name="repair", height=t.PRIMARY_H)
        self.repair.clicked.connect(self.repair_requested)
        self.update_button = push(tr("action.update"), "libraryUpdateButton", role="glass",
                                  tip=tr("tip.update_game"), icon_name="update", height=t.PRIMARY_H)
        self.update_button.clicked.connect(self.update_requested)
        self.more = icon_button("more", "libraryMoreButton", tr("action.more"), role="glass",
                                size=t.PRIMARY_H, color=t.TEXT)
        self.more.setMenu(menu)
        for widget in (self.play, self.prepare, self.repair, self.update_button, self.more):
            actions.addWidget(widget)
        # #14: Me gusta / Me encanta of the matched catalog game; hidden without a catalog match
        from gamedock.ui.catalog_games import MarkButtons  # lazy, like ShotDialog below

        self.marks = MarkButtons(self.text, "library")
        self.marks.mark_requested.connect(self._on_mark)
        self.marks.hide()
        actions.addWidget(self.marks)
        actions.addStretch(1)
        info.addLayout(actions)
        row.addWidget(info_box, 1)
        return hero

    def _build_about(self) -> QWidget:
        tr = self.tr_
        box = QWidget()
        box.setObjectName("libraryGameAbout")
        box.setProperty("role", "clear")
        box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        box.installEventFilter(self)
        self.about_box = box
        left = QVBoxLayout(box)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        self.description = QLabel("")
        self.description.setObjectName("libraryGameDescription")
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setStyleSheet(f"font-size: {t.BODY_L_PX}px; color: {t.TEXT_2};")
        self.description.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left.addWidget(self.description)
        self.read_more = push(tr("page.read_more"), "libraryReadMore", role="link", height=22)
        self.read_more.setCheckable(True)
        self.read_more.toggled.connect(self._toggle_description)
        left.addWidget(self.read_more, 0, Qt.AlignmentFlag.AlignLeft)
        self.shots_title = QLabel(tr("page.shots"))
        self.shots_title.setObjectName("libraryShotsTitle")
        self.shots_title.setProperty("role", "section")
        left.addSpacing(10)
        left.addWidget(self.shots_title)
        self.shot_grid = QGridLayout()
        self.shot_grid.setHorizontalSpacing(SHOT_GAP)
        self.shot_grid.setVerticalSpacing(SHOT_GAP)
        self.shot_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.shot_buttons: list[QPushButton] = []
        for number in range(SHOTS):
            shot = QPushButton()
            shot.setObjectName(f"libraryShot{number}")
            shot.setProperty("role", "icon")
            shot.setStyleSheet("QPushButton { padding: 0; }")
            shot.setFixedSize(self._shot_size)
            shot.setIconSize(self._shot_size)
            shot.setCursor(Qt.CursorShape.PointingHandCursor)
            shot.clicked.connect(lambda _c=False, n=number: self._open_shot(n))
            shot.hide()
            self.shot_buttons.append(shot)
            self.shot_grid.addWidget(shot, number // 3, number % 3)
        left.addLayout(self.shot_grid)
        left.addStretch(1)
        return box

    def _build_setup(self, service) -> QWidget:
        tr = self.tr_
        box = QWidget()
        box.setObjectName("libraryGameSide")
        box.setProperty("role", "clear")
        box.setMinimumWidth(RIGHT_MIN)
        self.side_box = box
        right = QVBoxLayout(box)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)
        title = QLabel(tr("page.setup"))
        title.setProperty("role", "section")
        right.addWidget(title)
        card, inner = _card("librarySetupCard")
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        self.values: dict[str, QLabel] = {}
        self._setup_names: dict[str, QLabel] = {}
        for index, key in enumerate(SETUP_KEYS):
            name = QLabel(tr(f"page.{key}") if key != "runtime" else tr("details.runtime"))
            name.setProperty("role", "muted")
            value = _value_label(f"detail_{key}")
            value.setStyleSheet(f"color: {t.TEXT};")
            grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, index, 1)
            self.values[key] = value
            self._setup_names[key] = name
        grid.setColumnStretch(1, 1)
        inner.addLayout(grid)
        right.addWidget(card)
        # #13 fills this with the game's runner, translation layers and prefix dependencies
        self.software = components_view.GameSoftwareSection(service, "", tr.language)
        right.addSpacing(6)
        right.addWidget(self.software)
        right.addStretch(1)
        return box

    def _build_files(self) -> QFrame:
        tr = self.tr_
        card, inner = _card("libraryFilesCard")
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel(tr("page.files"))
        title.setProperty("role", "section")
        head.addWidget(title)
        head.addStretch(1)
        self.open_folder = push(tr("action.open_folder"), "libraryOpenFolderButton",
                                icon_name="folder", tip=tr("tip.open_folder"), height=32)
        self.open_folder.clicked.connect(self.open_folder_requested)
        head.addWidget(self.open_folder)
        inner.addLayout(head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        for index, key in enumerate(FILE_KEYS):
            name = QLabel(tr(f"details.{key}"))
            name.setProperty("role", "muted")
            name.setFixedWidth(LABEL_W)
            value = _value_label(f"detail_{key}")
            grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, index, 1)
            self.values[key] = value
        grid.setColumnStretch(1, 1)
        inner.addLayout(grid)
        self.files_card = card
        return card

    def _build_error(self) -> QFrame:
        tr = self.tr_
        card, inner = _card("libraryErrorCard")
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel(tr("page.error"))
        title.setProperty("role", "section")
        head.addWidget(title)
        head.addStretch(1)
        self.error_repair = push(tr("action.repair"), "libraryErrorRepairButton", icon_name="repair",
                                 tip=tr("tip.repair"), height=32)
        self.error_repair.clicked.connect(self.repair_requested)
        head.addWidget(self.error_repair)
        inner.addLayout(head)
        value = _value_label("detail_error")
        value.setStyleSheet(f"color: {t.FAIL};")
        inner.addWidget(value)
        self.values["error"] = value
        self.error_card = card
        card.hide()
        return card

    def _chain_focus(self) -> None:
        chain = [self.back, self.play, self.prepare, self.repair, self.update_button, self.more,
                 *self.marks.buttons.values(),
                 self.read_more, *self.shot_buttons, self.open_folder, self.error_repair]
        for first, second in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(first, second)

    # --- layout ----------------------------------------------------------------------------

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            self._fit()
        elif watched is self.about_box and event.type() == QEvent.Type.Resize:
            self._layout_shots()
            self._sync_description()
        return super().eventFilter(watched, event)

    def _fit(self) -> None:
        width = self.viewport().width()
        height = self.height() or 700
        self.hero.setFixedHeight(max(300, min(420, round(height * 0.44))))
        wide = width >= 2 * PAD_X + 40 + RIGHT_MIN + 380
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if wide
                                  else QBoxLayout.Direction.TopToBottom)
        cover_h = min(300, self.hero.height() - 16 - 32 - 12 - 24)
        self.cover.setFixedSize(round(cover_h / t.COVER_RATIO), cover_h)
        self._render_logo()

    def _layout_shots(self) -> None:
        """Screenshots fill the left column in rows of three (two when narrow), 16:9."""
        count = len(self._shots)
        width = self.about_box.width()
        if width <= 0:
            return
        if count in (3, 6) and width >= 420:
            columns = 3
        else:
            columns = max(1, min(count or 1, 3 if width >= 560 else 2))
        thumb_w = max(120, (width - SHOT_GAP * (columns - 1)) // columns)
        size = QSize(thumb_w, round(thumb_w * 9 / 16))
        while self.shot_grid.count():
            self.shot_grid.takeAt(0)
        for index, button in enumerate(self.shot_buttons):
            self.shot_grid.addWidget(button, index // columns, index % columns)
            if button.size() != size:
                button.setFixedSize(size)
                button.setIconSize(size)
        if size != self._shot_size:
            self._shot_size = size
            self._render_shots()

    # --- filling ---------------------------------------------------------------------------

    def game_id(self) -> str:
        return str(self._game.get("id") or "")

    def open(self, game: dict) -> None:
        """Show ``game`` from the top; catalog details of another game are dropped."""
        if game.get("id") != self.game_id():
            self._info = {}
            self.read_more.setChecked(False)
            self.message.hide()
            self._show_marks("")
        self.set_game(game)
        self.verticalScrollBar().setValue(0)

    def set_game(self, game: dict, status: tuple[str, str] | None = None) -> None:
        """Fill the page from the record (called on every record change)."""
        tr = self.tr_
        self._game = dict(game)
        name = game.get("name", "")
        self.setAccessibleName(tr("page.name", name=name))
        self.title.setText(name)
        self.title.setAccessibleName(name)
        hero_path = game.get("hero_path", "")
        self.hero.set_art(hero_path, game.get("cover_path", ""), name)
        self.cover.set_cover(game.get("cover_path", ""), name)
        self.cover.setAccessibleName(tr("art.cover", name=name) if game.get("cover_path")
                                     else tr("art.monogram"))
        self._sync_cover()
        if status is not None:
            self.set_status(*status)
        windows = game.get("platform") == "windows"
        unreal = game.get("engine") == "unreal"
        renderer = game.get("renderer", "auto")
        setup = {
            "platform": tr(f"platform.{game.get('platform', 'linux')}"),
            "runtime": None if windows else tr("page.native"),
            "renderer": (tr("page.renderer.auto") if renderer in ("", "auto")
                         else tr(f"renderer.{renderer}")) if unreal else "",
            "screen": tr("screen.fullscreen" if game.get("fullscreen") else "screen.windowed")
            if unreal else "",
            "profile": tr(f"engine.{game.get('engine', 'generic')}"),
            "installed": game.get("installed_label", ""),
        }
        for key, value in setup.items():
            if value is None:
                continue  # the runtime comes from the window once list_runtimes() answered
            self._set_row(key, value)
        exe = game.get("exe", "")
        folder = game.get("install_dir") or game.get("working_dir") or (
            exe.rsplit("/", 1)[0] if "/" in exe else "")
        for key, value in (("exe", exe), ("folder", folder), ("prefix", game.get("prefix_path", "")),
                           ("userdata", game.get("userdata_path", ""))):
            self.values[key].setText(value or "-")
            self.values[key].setToolTip(value)
        self.open_folder.setEnabled(bool(folder))
        error = (game.get("last_error") or "").strip()
        self.values["error"].setText(error)
        self.values["error"].setAccessibleName(error)
        self.error_card.setVisible(bool(error))
        self.error_repair.setVisible("repair_sandbox" in (game.get("action"), game.get("last_action")))
        self.software.refresh(game)
        self._fill_facts()
        self._render_logo()

    def _set_row(self, key: str, value: str) -> None:
        self.values[key].setText(value)
        self.values[key].setAccessibleName(value)
        shown = bool(value)
        self.values[key].setVisible(shown)
        self._setup_names[key].setVisible(shown)

    def set_status(self, text: str, color: str) -> None:
        self.status.setText(text)
        self.status.setAccessibleName(text)
        self.status.setProperty("state", self._game.get("status", "new"))
        self.status_dot.set_color(color)

    def set_runtime(self, text: str) -> None:
        """The runtime by its real name (resolved by the window); Linux games keep "Nativo"."""
        if self._game.get("platform") == "windows":
            self._set_row("runtime", text)

    def runtime_text(self) -> str:
        return self.values["runtime"].text()

    def apply_info(self, game_id: str, info: dict) -> None:
        """Description, screenshots, genres and release date of the matched catalog game."""
        if game_id != self.game_id():
            return
        self._info = dict(info or {})
        self._show_marks(str(self._info.get("key") or ""))
        self._fill_facts()
        description = self._info.get("description", "")
        self.description.setText(description)
        self.description.setVisible(bool(description))
        self._shots = [p for p in self._info.get("screenshot_paths") or [] if p][:SHOTS]
        title = self._game.get("name", "")
        self.shots_title.setVisible(bool(self._shots))
        for index, button in enumerate(self.shot_buttons):
            button.setVisible(index < len(self._shots))
            if index < len(self._shots):
                button.setAccessibleName(self.tr_("page.shot.name", number=index + 1, title=title))
        self.about_box.setVisible(bool(description or self._shots))
        self._layout_shots()
        self._render_shots()
        self._sync_description()

    def info(self) -> dict:
        return dict(self._info)

    def _fill_facts(self) -> None:
        parts = []
        genres = self._info.get("genres") or []
        if genres:
            parts.append(", ".join(genres[:3]))
        release = release_text(self._info.get("release_date", ""), self.text)
        if release:
            parts.append(release)
        if self._game.get("installed_label"):
            parts.append(self._game["installed_label"])
        line = "  ·  ".join(parts)
        self.facts.setText(line)
        self.facts.setAccessibleName(line)
        self.facts.setVisible(bool(line))

    def set_actions(self, state: dict) -> None:
        """Mirror the library hero's action states (the window computes them in one place)."""
        self.play.setEnabled(bool(state.get("play")))
        self.prepare.setVisible(bool(state.get("prepare_visible")))
        self.prepare.setEnabled(bool(state.get("prepare")))
        self.repair.setVisible(bool(state.get("repair_visible")))
        self.repair.setEnabled(bool(state.get("repair")))
        self.error_repair.setEnabled(bool(state.get("repair")))
        self.error_repair.setVisible(bool(state.get("repair_visible")))
        label = state.get("update_text") or self.tr_("action.update")
        self.update_button.setText(label)
        self.update_button.setAccessibleName(label)
        self.update_button.setVisible(bool(state.get("update_visible")))
        self.update_button.setEnabled(bool(state.get("update")))
        self.more.setEnabled(bool(state.get("more")))

    def show_message(self, text: str, *, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setStyleSheet(f"color: {t.FAIL};" if error else f"color: {t.TEXT_2};")
        self.message.setAccessibleName(text)
        self.message.setVisible(bool(text))

    def hide_message(self) -> None:
        self.message.hide()

    # --- marks (#14) -----------------------------------------------------------------------

    def _catalog(self) -> Any:
        provider = self.catalog_provider or getattr(self.window(), "catalog_service", None)
        if provider is None:
            return None
        try:
            return provider()
        except Exception:  # noqa: BLE001 - no catalog: the page shows no marks
            return None

    def mark_key(self) -> str:
        return self._mark_key

    def _show_marks(self, key: str) -> None:
        """Marks for catalog game ``key`` ("" hides them); the stored mark is read in the worker."""
        if key == self._mark_key:
            return
        self._mark_key = key
        self._mark_token += 1
        self._marking = 0
        self._confirmed_mark = ""
        self.marks.set_mark("")
        catalog = self._catalog() if key else None
        usable = catalog is not None and supports(catalog, "marks") and supports(catalog, "set_mark")
        self.marks.setVisible(bool(key) and usable)
        if not (key and usable):
            return
        token = self._mark_token

        def done(result: object) -> None:
            if token == self._mark_token and not self._marking and isinstance(result, dict):
                self._confirmed_mark = str(result.get(key) or "")
                self.marks.set_mark(self._confirmed_mark)

        self._mark_runner.start(f"marks:{token}", guarded(catalog.marks), done, lambda _message: None)

    def _on_mark(self, mark: str) -> None:
        key, token, catalog = self._mark_key, self._mark_token, self._catalog()
        if not key or catalog is None:
            return
        self._marking += 1
        self._mark_seq += 1

        def finish(stored: str | None, message: str = "") -> None:
            if token != self._mark_token:
                return
            self._marking = max(0, self._marking - 1)
            if stored is None:
                self.marks.set_mark(self._confirmed_mark)
                self.show_message(self.text("mark.failed", message=message), error=True)
                return
            self._confirmed_mark = stored
            if not self._marking:
                self.marks.set_mark(stored)

        self._mark_runner.start(
            f"mark:{token}:{self._mark_seq}", guarded(lambda: catalog.set_mark(key, mark)),
            lambda result: finish(str(result.get("mark") or "") if isinstance(result, dict) else None),
            lambda message: finish(None, message))

    # --- description and art ---------------------------------------------------------------

    def _sync_description(self) -> None:
        metrics = self.description.fontMetrics()
        if self.read_more.isChecked():
            self.description.setMaximumHeight(16777215)
        else:
            self.description.setMaximumHeight(metrics.lineSpacing() * 3)
        width = max(1, self.description.width())
        needed = metrics.boundingRect(0, 0, width, 100000, Qt.TextFlag.TextWordWrap,
                                      self.description.text()).height()
        self.read_more.setVisible(bool(self.description.text()) and (
            needed > metrics.lineSpacing() * 3 + 2 or self.read_more.isChecked()))

    def _toggle_description(self, expanded: bool) -> None:
        self.read_more.setText(self.tr_("page.read_less" if expanded else "page.read_more"))
        self._sync_description()

    def _sync_cover(self) -> None:
        wide = bool(self._game.get("hero_path")) or self.images.is_landscape(
            self._game.get("cover_path", ""))
        self.cover.setVisible(bool(self._game) and not wide)

    def _render_logo(self) -> None:
        game = self._game
        path = game.get("logo_path", "") if (game.get("hero_path") or game.get("logo_path")) else ""
        if not path:
            self.logo.hide()
            self.title.show()
            return
        from gamedock.ui.window import logo_box

        column = self._info_box.width() or (self.width() - 2 * PAD_X - 220)
        box_w, box_h = logo_box(self.hero.height(), column)
        pixmap = self.images.request(path, box_w, box_h, images.LOGO, self.devicePixelRatioF())
        if pixmap is None:
            self.logo.hide()
            self.title.show()
            return
        self.logo.setPixmap(pixmap)
        self.logo.setFixedSize(pixmap.deviceIndependentSize().toSize())
        self.logo.setProperty("logoSource", path)
        self.logo.setAccessibleName(self.title.text())
        self.logo.show()
        self.title.hide()

    def _render_shots(self) -> None:
        for index, path in enumerate(self._shots):
            size = self._shot_size
            pixmap = self.images.request(path, size.width(), size.height(), images.FILL,
                                         self.devicePixelRatioF())
            if pixmap is not None:
                self.shot_buttons[index].setIcon(pixmap)
                self.shot_buttons[index].setProperty("shotSource", path)

    def _on_image(self, key: str) -> None:
        path = key.split("|", 2)[2]
        if path in self._shots:
            self._render_shots()
        if path == self._game.get("logo_path"):
            self._render_logo()
        if path == self._game.get("cover_path"):
            self._sync_cover()

    def _open_shot(self, index: int) -> None:
        if index < len(self._shots):
            from gamedock.ui.catalog_games import ShotDialog  # lazy: the catalog module is large

            key, loader = self._info.get("key"), self.full_loader
            full = (lambda i, done: loader(key, i, done)) if loader and key else None
            ShotDialog(self.text, self.images, self._shots, index, self._game.get("name", ""),
                       self, full).open()
