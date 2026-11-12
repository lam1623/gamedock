"""The grouped catalog: a cover grid of games (not pages), the game page and the Descargas host.

``CatalogWorkspace`` is the catalog page the window mounts (``show_browse``, ``show_downloads``,
``is_busy``, ``cancel_all``, the ``game_added``, ``idle``, ``page_changed`` and ``activity_changed``
signals) over the contract's
``search_games`` / ``get_game`` / ``game_details`` / ``game_art`` API. Every backend call runs on
a private pool; answers for a search or a page the reader has left are dropped by generation.
"""

from __future__ import annotations

import threading
import unicodedata
from collections import deque
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QActionGroup,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionComboBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gamedock.ui import covers, fonts, icons, images
from gamedock.ui import tokens as t
from gamedock.ui.catalog_strings import CatalogText
from gamedock.ui.downloads_view import DownloadsView
from gamedock.ui.widgets import (
    CoverLabel,
    ElideLabel,
    HeroBanner,
    SearchField,
    icon_button,
    push,
)
from gamedock.ui.workers import UNSUPPORTED, TaskRunner, guarded, supports

PAGE = 60
SHOT_GAP = 10
VERSIONS_SHOWN = 5
RIGHT_MIN = 300
ART_QUEUE = 48  # the visible cards, then one more screen (prefetched)
ART_RUNNING = 4  # cards asked at once; Steam's store pace still bounds the searches
PAD_X = 40
SEARCH_DELAY_MS = 250
PAGE_POLL_MS = 400  # while a page's Steam art loads, cached pieces are shown at this pace
# #19: the classification starts this long after the first results of a session, so the grid comes first
CLASSIFY_DELAY_MS = 2000
# #20: "Para ti" is ranked in the background this long after the catalog's first screen (its covers go first)
FOR_YOU_PREPARE_MS = 3000
CLASSIFY_WATCH_MS = 1000  # how often the panel looks for a classification it did not start
FACET_SORTS = ("newest", "oldest", "rating", "developer")
# mirror labels that say nothing about the mirror (every link on the source's pages is "Download Here")
_GENERIC_LINK_TEXT = frozenset({"", "download", "download here", "descargar", "descarga", "click here", "here",
                                "link", "mirror"})


class ShotDialog(QDialog):
    """A larger view of one screenshot with previous / next.

    The strip's thumbnail shows at once; with ``full`` (``full(index, done)``, ``done(path)`` called
    later with the full-size file or "") the full-size picture replaces it as soon as it is cached.
    """

    def __init__(self, text: CatalogText, cache: images.ImageCache, paths: list[str], index: int,
                 title: str, parent: QWidget | None,
                 full: Callable[[int, Callable[[str], None]], Any] | None = None) -> None:
        super().__init__(parent)
        self._full_fetch = full
        self._full: dict[int, str] = {}
        self._full_asked: set[int] = set()
        self.setObjectName("shotDialog")
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(1040, 660)
        self._text, self._cache, self._paths, self._index, self._title = (
            text, cache, paths, index, title)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 16, 16, 16)
        self.view = QLabel()
        self.view.setObjectName("shotView")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setMinimumSize(320, 180)
        box.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.prev = icon_button("back", "shotPrevButton", text("game.shot.prev"))
        self.next = icon_button("next", "shotNextButton", text("game.shot.next"))
        self.caption = QLabel("")
        self.caption.setProperty("role", "secondary")
        self.caption.setFont(fonts.numeric_font(t.SECONDARY_PX))
        close = push("", "shotCloseButton", role="icon", icon_name="close", icon_color=t.TEXT_2,
                     accessible=title)
        close.setFixedSize(t.CONTROL_H, t.CONTROL_H)
        close.clicked.connect(self.accept)
        self.prev.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        row.addWidget(self.prev)
        row.addWidget(self.next)
        row.addSpacing(8)
        row.addWidget(self.caption, 1)
        row.addWidget(close)
        box.addLayout(row)
        cache.loaded.connect(self._on_loaded)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, lambda: self._step(-1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, lambda: self._step(1))
        self.finished.connect(lambda _r: self.setObjectName(""))
        self._show()

    def _step(self, delta: int) -> None:
        if self._paths:
            self._index = (self._index + delta) % len(self._paths)
            self._show()

    def _current(self) -> str:
        return self._full.get(self._index) or self._paths[self._index]

    def _on_loaded(self, key: str) -> None:
        if self._paths and key.endswith(f"|{self._current()}"):
            self._show()

    def _got_full(self, index: int, path: str) -> None:
        if not shiboken6.isValid(self) or not path:
            return
        self._full[index] = path
        if index == self._index:
            self._show()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._show()

    def _show(self) -> None:
        if not self._paths:
            return
        index = self._index
        if self._full_fetch is not None and index not in self._full_asked:
            self._full_asked.add(index)
            self._full_fetch(index, lambda found, i=index: self._got_full(i, found))
        path = self._current()
        size = self.view.size()
        pixmap = self._cache.request(path, max(1, size.width()), max(1, size.height()),
                                     images.CONTAIN, self.devicePixelRatioF())
        if pixmap is None and path != self._paths[index]:  # the full file is decoding: thumbnail meanwhile
            pixmap = self._cache.request(self._paths[index], max(1, size.width()), max(1, size.height()),
                                         images.CONTAIN, self.devicePixelRatioF())
            path = self._paths[index] if pixmap is not None else path
        if pixmap is not None:
            self.view.setPixmap(pixmap)
            self.view.setProperty("shotSource", path)
        name = self._text("game.shot.name", number=self._index + 1, title=self._title)
        self.view.setAccessibleName(name)
        self.caption.setText(f"{self._index + 1} / {len(self._paths)}")


class VersionRow(QPushButton):
    """One release: label, date and group; checkable, the recommended one marked."""

    def __init__(self, text: CatalogText, version: dict, recommended: bool) -> None:
        super().__init__()
        self._text = text
        self.setObjectName("versionRow")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(48)
        self.entry_id = version.get("entry_id", "")
        self.setProperty("entryId", self.entry_id)
        self.setStyleSheet(
            f"QPushButton#versionRow {{ background: transparent; border: 1px solid transparent;"
            f" border-radius: {t.RADIUS_S}px; text-align: left; padding: 0; }}"
            f"QPushButton#versionRow:hover {{ background: {t.HOVER_FILL_RGBA}; }}"
            f"QPushButton#versionRow:checked {{ background: {t.SELECT_FILL_RGBA};"
            f" border-color: {t.LINE_STRONG_RGBA}; }}"
            f"QPushButton#versionRow:focus {{ border: 2px solid {t.FOCUS}; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(12)
        label = QLabel(version.get("label") or version.get("version") or "")
        label.setFont(fonts.numeric_font(t.BODY_PX, QFont.Weight.DemiBold))
        label.setObjectName("versionLabel")
        row.addWidget(label)
        meta = " · ".join(part for part in (
            version.get("edition", ""), version.get("group", "")) if part)
        if meta:
            extra = QLabel(meta)
            extra.setProperty("role", "secondary")
            row.addWidget(extra)
        # always built, shown only on the recommended release: moving it never rebuilds a row
        self.chip = QLabel(text("game.recommended"))
        self.chip.setObjectName("recommendedChip")
        self.chip.setProperty("role", "chip")
        row.addWidget(self.chip)
        row.addStretch(1)
        date = QLabel(text.short_date(version.get("date", "")))
        date.setProperty("role", "muted")
        date.setFont(fonts.numeric_font(t.SECONDARY_PX))
        row.addWidget(date)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._name = " ".join(filter(None, (label.text(), meta, text.short_date(
            version.get("date", "")))))
        self.set_recommended(recommended)

    def set_recommended(self, recommended: bool) -> None:
        self.chip.setVisible(recommended)
        self.setAccessibleName(" ".join(filter(None, (
            self._name, self._text("game.recommended") if recommended else ""))))


class MarkButtons(QWidget):
    """"Me gusta" and "Me encanta" (#14): one click sets the mark, one more clears it; one mark per game.

    Thumbs-up and heart in muted ink; the set mark takes the app's selected style (white fill, strong
    hairline) and its glyph turns solid white. ``mark_requested(mark)`` asks the owner to store the new
    mark ("" clears); the buttons show it at once and :meth:`set_mark` confirms or reverts it.
    """

    mark_requested = Signal(str)

    def __init__(self, text: CatalogText, prefix: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(f"{prefix}Marks")
        self.setProperty("role", "clear")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._mark = ""
        self.buttons: dict[str, QPushButton] = {}
        for mark, name in (("like", "Like"), ("love", "Love")):
            label = text(f"mark.{mark}")
            button = QPushButton()
            button.setObjectName(f"{prefix}{name}Button")
            button.setProperty("role", "mark")
            button.setCheckable(True)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(t.PRIMARY_H, t.PRIMARY_H)
            glyph = QIcon()
            off = icons.pixmap(mark, t.TEXT_2, 20)
            on = icons.pixmap(mark, t.TEXT, 20, True)
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
                glyph.addPixmap(off, mode, QIcon.State.Off)
                glyph.addPixmap(on, mode, QIcon.State.On)
            glyph.addPixmap(icons.pixmap(mark, t.TEXT_3, 20), QIcon.Mode.Disabled, QIcon.State.Off)
            button.setIcon(glyph)
            button.setIconSize(QSize(20, 20))
            button.clicked.connect(lambda _checked=False, m=mark: self._clicked(m))
            row.addWidget(button)
            self.buttons[mark] = button

    def mark(self) -> str:
        return self._mark

    def set_mark(self, mark: str) -> None:
        """Show ``mark`` ("", "like" or "love") without asking to store it."""
        self._mark = mark if mark in self.buttons else ""
        for name, button in self.buttons.items():
            button.setChecked(name == self._mark)

    def _clicked(self, mark: str) -> None:
        new = "" if self._mark == mark else mark
        self.set_mark(new)
        self.mark_requested.emit(new)


class GamePageView(QScrollArea):
    """The catalog game page: hero, facts, description, screenshots, versions, source, actions."""

    back_requested = Signal()

    def __init__(self, workspace: CatalogWorkspace) -> None:
        super().__init__()
        self.ws = workspace
        text = workspace.text
        self.setObjectName("catalogGamePage")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._page: dict = {}
        self._key = ""
        self._entry = ""
        self._link = ""
        self._shots: list[str] = []
        self._picked = False  # the reader chose a version: a late recommendation only moves the chip
        self._rec_entry: str | None = None  # recommend_version's answer for this page ("" = none)
        self._rec_state = ""  # "" | "checking" | "none"
        self._rec_checked = 0
        self.open_token = 0
        self._marking = 0
        body = QWidget()
        body.setProperty("role", "clear")
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 28)
        column.setSpacing(0)

        self.hero = HeroBanner(workspace.images)
        self.hero.setObjectName("catalogHero")
        self.hero.art_changed.connect(self._sync_cover)
        self.hero.setFixedHeight(340)
        hero_box = QVBoxLayout(self.hero)
        hero_box.setContentsMargins(PAD_X, 16, PAD_X, 24)
        hero_box.setSpacing(12)
        self.back = push(text("catalog.back"), "catalogBackButton", role="glass", icon_name="back",
                         height=32)
        self.back.clicked.connect(self.back_requested)
        hero_box.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        hero_box.addStretch(1)
        hero_row = QHBoxLayout()
        hero_row.setSpacing(28)
        hero_box.addLayout(hero_row)
        self.cover = CoverLabel(workspace.images, "catalogGameCover")
        self.cover.setFixedSize(160, 240)
        hero_row.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignBottom)
        info = QVBoxLayout()
        info.setSpacing(10)
        info.addStretch(1)
        self.logo = QLabel()
        self.logo.setObjectName("catalogGameLogo")
        self.logo.hide()
        info.addWidget(self.logo)
        self.title = QLabel("")
        self.title.setObjectName("catalogGameTitle")
        self.title.setWordWrap(True)
        self.title.setFont(fonts.px_font(36, QFont.Weight.Bold))
        info.addWidget(self.title)
        self.facts = ElideLabel("")
        self.facts.setObjectName("catalogGameFacts")
        self.facts.setProperty("role", "secondary")
        self.facts.setFont(fonts.numeric_font(t.SECONDARY_PX))
        info.addWidget(self.facts)
        info.addSpacing(6)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.install = push(text("game.install"), "catalogInstallButton", role="primary",
                            icon_name="download", icon_color=t.ON_ACCENT, height=t.PRIMARY_H,
                            tip=text("tip.install"))
        self.install.setMinimumWidth(148)
        self.install.clicked.connect(self._on_install)
        self.play = push(text("game.play"), "catalogPlayButton", role="primary", icon_name="play",
                         icon_color=t.ON_ACCENT, height=t.PRIMARY_H, filled_icon=True)
        self.play.setMinimumWidth(148)
        self.play.clicked.connect(self._on_play)
        self.update = push("", "catalogUpdateButton", role="glass", icon_name="update",
                           height=t.PRIMARY_H)
        self.update.clicked.connect(self._on_update)
        self.download_only = push(text("game.download_only"), "catalogDownloadOnlyButton",
                                  role="glass", height=t.PRIMARY_H, tip=text("tip.download_only"))
        self.download_only.clicked.connect(lambda: self._on_install(download_only=True))
        self.open_link = push(text("game.open_link"), "catalogOpenLinkButton", role="glass",
                              icon_name="external", height=t.PRIMARY_H)
        self.open_link.clicked.connect(self._on_open_link)
        for widget in (self.install, self.play, self.update, self.download_only, self.open_link):
            actions.addWidget(widget)
        self.marks = MarkButtons(text, "catalog")
        self.marks.mark_requested.connect(self._on_mark)
        actions.addWidget(self.marks)
        actions.addStretch(1)
        info.addLayout(actions)
        self.status = ElideLabel("")
        self.status.setObjectName("catalogGameStatus")
        self.status.setProperty("role", "secondary")
        self.status.hide()
        info.addWidget(self.status)
        self.recommend_note = ElideLabel("")
        self.recommend_note.setObjectName("catalogRecommendNote")
        self.recommend_note.setProperty("role", "secondary")
        self.recommend_note.hide()
        info.addWidget(self.recommend_note)
        hero_row.addLayout(info, 1)
        column.addWidget(self.hero)

        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setContentsMargins(PAD_X, 20, PAD_X, 0)
        self.columns.setSpacing(40)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        self.description = QLabel("")
        self.description.setObjectName("catalogGameDescription")
        self.description.setWordWrap(True)
        self.description.setProperty("role", "secondary")
        self.description.setStyleSheet(f"font-size: {t.BODY_L_PX}px; color: {t.TEXT_2};")
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        left.addWidget(self.description)
        self.read_more = push(text("game.read_more"), "catalogReadMore", role="link", height=22)
        self.read_more.setCheckable(True)
        self.read_more.toggled.connect(self._toggle_description)
        left.addWidget(self.read_more, 0, Qt.AlignmentFlag.AlignLeft)
        left.addSpacing(10)
        self.shots_title = QLabel(text("game.shots"))
        self.shots_title.setProperty("role", "section")
        left.addWidget(self.shots_title)
        self.shot_grid = QGridLayout()
        self.shot_grid.setHorizontalSpacing(SHOT_GAP)
        self.shot_grid.setVerticalSpacing(SHOT_GAP)
        self.shot_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.shot_buttons: list[QPushButton] = []
        self._shot_size = QSize(200, 113)
        for number in range(6):
            shot = QPushButton()
            shot.setObjectName(f"catalogShot{number}")
            shot.setAccessibleName(text("game.shots"))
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
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        source_title = QLabel(text("game.source"))
        source_title.setProperty("role", "section")
        right.addWidget(source_title)
        source_row = QHBoxLayout()
        source_row.setSpacing(8)
        self.source = ElideLabel("")
        self.source.setObjectName("catalogSourceLine")
        self.source_menu_button = icon_button("chevron", "catalogSourceButton",
                                              text("game.source.menu"))
        self.source_menu = QMenu(self)
        self.source_menu.setObjectName("catalogSourceMenu")
        self.source_menu_button.setMenu(self.source_menu)
        source_row.addWidget(self.source, 1)
        source_row.addWidget(self.source_menu_button)
        right.addLayout(source_row)
        self.source_note = QLabel(text("game.source.manual_only"))
        self.source_note.setObjectName("catalogSourceNote")
        self.source_note.setProperty("role", "muted")
        self.source_note.setWordWrap(True)
        self.source_note.hide()
        right.addWidget(self.source_note)
        right.addSpacing(14)
        versions_title = QLabel(text("game.versions"))
        versions_title.setProperty("role", "section")
        right.addWidget(versions_title)
        self.versions_box = QVBoxLayout()
        self.versions_box.setSpacing(2)
        right.addLayout(self.versions_box)
        self._version_group = QButtonGroup(self)
        self._version_group.setExclusive(True)
        self.more_versions = push("", "catalogMoreVersions", role="link", height=24)
        self.more_versions.setCheckable(True)
        self.more_versions.toggled.connect(self._sync_version_rows)
        self.more_versions.hide()
        right.addWidget(self.more_versions, 0, Qt.AlignmentFlag.AlignLeft)
        right.addStretch(1)
        self.left_box = QWidget()
        self.left_box.setProperty("role", "clear")
        self.left_box.setLayout(left)
        self.left_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.left_box.installEventFilter(self)
        self.right_box = QWidget()
        self.right_box.setProperty("role", "clear")
        self.right_box.setLayout(right)
        self.right_box.setMinimumWidth(RIGHT_MIN)
        self.columns.addWidget(self.left_box, 3)
        self.columns.addWidget(self.right_box, 2)
        column.addLayout(self.columns)
        column.addStretch(1)
        self.setWidget(body)
        self.viewport().installEventFilter(self)
        workspace.images.loaded.connect(self._on_image)
        for keys in (QKeySequence(Qt.Key.Key_Escape), QKeySequence(QKeySequence.StandardKey.Back)):
            shortcut = QShortcut(keys, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.back_requested)

    # --- layout ------------------------------------------------------------------------

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            self._fit()
        elif watched is self.left_box and event.type() == QEvent.Type.Resize:
            self._layout_shots()
        return super().eventFilter(watched, event)

    def _layout_shots(self) -> None:
        """Screenshots fill the left column in full rows of three (two when narrow), 16:9, scaled."""
        count = len(self._shots)
        width = self.left_box.width()
        if width <= 0:
            return
        if count in (3, 6) and width >= 420:
            columns = 3  # full rows: three or two rows of three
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

    def _fit(self) -> None:
        width = self.viewport().width()
        height = self.ws.height() or 700
        self.hero.setFixedHeight(max(300, min(420, round(height * 0.42))))
        wide = width >= 2 * PAD_X + 40 + RIGHT_MIN + 380
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if wide
                                  else QBoxLayout.Direction.TopToBottom)
        cover_h = min(300, self.hero.height() - 16 - 32 - 12 - 24)
        self.cover.setFixedSize(round(cover_h / t.COVER_RATIO), cover_h)
        self._render_logo()
        self._sync_description()

    # --- filling -----------------------------------------------------------------------

    def open(self, card: dict) -> None:
        text = self.ws.text
        self._key = card.get("key", "")
        self._page = dict(card)
        self._entry = ""
        self._link = ""
        self._shots = []
        self._picked = False
        self._rec_entry = None
        self._rec_state = ""
        self._rec_checked = 0
        self.open_token += 1
        self._marking = 0  # mark writes in flight: pages read meanwhile do not move the buttons
        self.marks.set_mark(card.get("mark", ""))
        self.recommend_note.hide()
        self.read_more.setChecked(False)
        self.status.hide()
        self.title.setText(card.get("title", ""))
        self.title.setAccessibleName(card.get("title", ""))
        self.description.setText("")
        self.facts.setText("")
        self.source.setText(text("game.source.loading"))
        self._clear_versions()
        self._fill(card)
        self.verticalScrollBar().setValue(0)

    def key(self) -> str:
        return self._key

    def rekey(self, key: str) -> None:
        self._key = key
        self._page["key"] = key

    def apply_page(self, page: dict) -> None:
        if page.get("key") != self._key:
            return
        self._page = {**self._page, **page}
        if "mark" in page and not self._marking:
            self.marks.set_mark(page.get("mark") or "")
        self._fill(self._page)

    def _on_mark(self, mark: str) -> None:
        """One click on Me gusta / Me encanta: stored in a worker; a refused write reverts the buttons."""
        key, token, before = self._key, self.open_token, self._page.get("mark", "")
        self._marking += 1

        def finished(stored: str | None, message: str = "") -> None:
            if token != self.open_token:
                return  # the reader left this page; the write itself still happened (or not)
            self._marking = max(0, self._marking - 1)
            if stored is None:
                self.marks.set_mark(before)
                self.status.setText(self.ws.text("mark.failed", message=message))
                self.status.setStyleSheet(f"color: {t.FAIL};")
                self.status.show()
                return
            self._page["mark"] = stored
            if not self._marking:
                self.marks.set_mark(stored)

        self.ws.set_mark(key, mark, finished)

    def _fill(self, page: dict) -> None:
        text = self.ws.text
        title = page.get("title", "")
        self.title.setText(title)
        hero_path = page.get("hero_path", "")
        self.hero.set_art(hero_path, page.get("cover_path", ""), title)
        self.cover.set_cover(page.get("cover_path", ""), title)
        self._sync_cover()
        facts = []
        genre_tags = page.get("genre_tags") or []  # #19: the stored facets, before the details are read
        genres = page.get("genres") or []
        if genre_tags:
            name = "en" if self.ws.language == "en" else "es"
            facts.append(", ".join(g.get(name) or g.get("es", "") for g in genre_tags[:3]))
        elif genres:
            facts.append(", ".join(genres[:3]))
        release = text.short_date(page.get("release_date", ""))
        if page.get("year"):
            facts.append(str(page["year"]))
        elif release:
            facts.append(f"{release} {page['release_date'][:4]}")
        developers = page.get("developers") or []
        if developers:
            facts.append(", ".join(developers[:2]))
        versions = page.get("versions")
        count = len(versions) if isinstance(versions, list) else int(versions or 0)
        if count:
            facts.append(text("game.versions.one" if count == 1 else "game.versions.many",
                              count=count))
        self.facts.setText("  ·  ".join(facts))
        self.description.setText(page.get("description", ""))
        self.read_more.setVisible(bool(page.get("description")))
        self._sync_description()
        self._shots = [p for p in page.get("screenshot_paths") or [] if p][:6]
        self.shots_title.setVisible(bool(self._shots))
        self._layout_shots()
        for index, button in enumerate(self.shot_buttons):
            button.setVisible(index < len(self._shots))
            if index < len(self._shots):
                button.setAccessibleName(text("game.shot.name", number=index + 1, title=title))
        self._render_shots()
        if isinstance(versions, list):
            self._fill_versions(versions)
        self._render_logo()
        self._sync_actions()

    def _sync_cover(self) -> None:
        wide = bool(self._page.get("hero_path")) or self.ws.images.is_landscape(
            self._page.get("cover_path", ""))
        self.cover.setVisible(not wide)

    def _sync_description(self) -> None:
        metrics = self.description.fontMetrics()
        if self.read_more.isChecked():
            self.description.setMaximumHeight(16777215)
        else:
            self.description.setMaximumHeight(metrics.lineSpacing() * 3)
        width = max(1, self.description.width())
        needed = metrics.boundingRect(0, 0, width, 100000, Qt.TextFlag.TextWordWrap,
                                      self.description.text()).height()
        self.read_more.setVisible(needed > metrics.lineSpacing() * 3 + 2
                                  or self.read_more.isChecked())

    def _toggle_description(self, expanded: bool) -> None:
        text = self.ws.text
        self.read_more.setText(text("game.read_less" if expanded else "game.read_more"))
        self._sync_description()

    def _clear_versions(self) -> None:
        self._version_shape = None
        for button in list(self._version_group.buttons()):
            self._version_group.removeButton(button)
            button.setParent(None)
            button.deleteLater()

    def _fill_versions(self, versions: list[dict]) -> None:
        shape = [(v.get("entry_id"), v.get("label"), v.get("date")) for v in versions]
        if shape != getattr(self, "_version_shape", None) or not self._version_group.buttons():
            self._clear_versions()
            self._version_shape = shape
            if not versions:
                return
            for version in versions:
                entry = version.get("entry_id", "")
                row = VersionRow(self.ws.text, version, False)
                row.clicked.connect(lambda _c=False, e=entry: self._choose(e))
                self._version_group.addButton(row)
                self.versions_box.addWidget(row)
            self.more_versions.setChecked(False)
        # same releases keep their rows (and focus); only the selection, the chip and the links move
        self._sync_recommendation(versions)

    @staticmethod
    def _known_recommendation(versions: list[dict]) -> str | None:
        """The newest version with an automatic link, judged from the pages already read; None
        while a version before it is still unread or when every read version is manual-only."""
        for version in versions:
            if not version.get("details_loaded"):
                return None
            if any(isinstance(link, dict) and link.get("kind") == "auto"
                   for link in version.get("links") or []):
                return version.get("entry_id", "") or None
        return None

    def recommended_entry(self) -> str:
        """The entry the "Recomendada" chip marks, "" for none (yet)."""
        versions = self._page.get("versions")
        if self._rec_entry is not None:
            return self._rec_entry
        return self._known_recommendation(versions if isinstance(versions, list) else []) or ""

    def _sync_recommendation(self, versions: list[dict]) -> None:
        ids = [v.get("entry_id", "") for v in versions]
        recommended = self.recommended_entry()
        if recommended in ids and not self._picked and recommended != self._entry:
            self._entry = recommended  # preselect it: its primary action is Instalar
            self._link = ""
        elif self._entry not in ids:
            self._entry = ids[0] if ids else ""
        for button in self._version_group.buttons():
            button.setChecked(button.property("entryId") == self._entry)
            if isinstance(button, VersionRow):
                button.set_recommended(bool(recommended) and button.entry_id == recommended)
        self._sync_version_rows()
        self._sync_recommend_note()
        self._fill_source()

    def needs_recommendation(self) -> bool:
        """True once the newest version is read and has no automatic link, before any check."""
        versions = self._page.get("versions")
        if not isinstance(versions, list) or not versions or self._rec_entry is not None:
            return False
        if self._rec_state == "checking" or not versions[0].get("details_loaded"):
            return False
        return self._known_recommendation(versions) is None

    def recommend_started(self) -> None:
        self._rec_state = "checking"
        self._sync_recommend_note()

    def recommend_failed(self) -> None:
        self._rec_state = ""
        self._sync_recommend_note()

    def apply_recommendation(self, result: dict) -> None:
        entry = result.get("entry_id")
        self._rec_entry = entry if isinstance(entry, str) else ""
        checked = result.get("checked")
        self._rec_checked = checked if isinstance(checked, int) else 0
        self._rec_state = "" if self._rec_entry else "none"
        page = result.get("page")
        if isinstance(page, dict) and page.get("key") == self._key:
            self.apply_page(page)  # its versions carry the links of every page just read
        else:
            versions = self._page.get("versions")
            self._sync_recommendation(versions if isinstance(versions, list) else [])

    def _sync_recommend_note(self) -> None:
        text = self.ws.text
        if self._rec_state == "checking":
            line = text("game.recommend.checking")
        elif self._rec_state == "none":
            line = (text("game.recommend.none.one") if self._rec_checked == 1
                    else text("game.recommend.none", count=self._rec_checked))
        else:
            line = ""
        self.recommend_note.setText(line)
        self.recommend_note.setAccessibleName(line)
        self.recommend_note.setVisible(bool(line))

    def _sync_version_rows(self) -> None:
        """Five releases by default (the chosen one always shown); the rest behind one link."""
        text = self.ws.text
        rows = list(self._version_group.buttons())
        expanded = self.more_versions.isChecked()
        for index, row in enumerate(rows):
            row.setVisible(expanded or index < VERSIONS_SHOWN or row.isChecked())
        hidden = len(rows) - VERSIONS_SHOWN
        self.more_versions.setVisible(hidden > 0)
        self.more_versions.setText(text("game.versions.less") if expanded
                                   else text("game.versions.all", count=len(rows)))

    def version(self) -> dict:
        versions = self._page.get("versions")
        for version in versions if isinstance(versions, list) else []:
            if isinstance(version, dict) and version.get("entry_id") == self._entry:
                return version
        return {}

    def _choose(self, entry_id: str) -> None:
        self._picked = True
        if entry_id == self._entry:
            return
        self._entry = entry_id
        self._link = ""
        self._fill_source()
        if not self.version().get("details_loaded"):
            self.source.setText(self.ws.text("game.source.loading"))
            self.ws.load_details(self._key, entry_id)
        self._sync_actions()

    def _links(self) -> list[dict]:
        return [link for link in self.version().get("links") or [] if isinstance(link, dict)]

    def _fill_source(self) -> None:
        text = self.ws.text
        version = self.version()
        links = self._links()
        self.source_menu.clear()
        if not links:
            loading = not version.get("details_loaded")
            self.source_note.hide()
            self.source.setText(text("game.source.loading" if loading else "game.source.none"))
            self.source_menu_button.setVisible(False)
            self._sync_actions()
            return
        urls = [link.get("url", "") for link in links]
        if self._link not in urls:
            recommended = version.get("recommended_link", "")
            self._link = recommended if recommended in urls else urls[0]
        for link in links:
            url = link.get("url", "")
            action = self.source_menu.addAction(self._link_text(link))
            action.setCheckable(True)
            action.setChecked(url == self._link)
            action.setObjectName("sourceLink")
            action.triggered.connect(lambda _c=False, u=url: self._pick_link(u))
        self.source_menu_button.setVisible(len(links) > 1)
        self.source.setText(self._link_text(self.link()))
        self.source_note.setVisible(all(link.get("kind") == "manual" for link in links))
        self._sync_actions()

    def _link_text(self, link: dict) -> str:
        text = self.ws.text
        label = (link.get("label") or "").strip()
        host = (link.get("host") or "").removeprefix("www.")
        # the source's pages name every mirror "Download Here": the host is what tells them apart
        name = host if (label.lower().rstrip(":.!") in _GENERIC_LINK_TEXT and host) else (label or host)
        manual = link.get("kind") == "manual"
        return text("game.source.manual" if manual else "game.source.auto", host=name)

    def link(self) -> dict:
        return next((link for link in self._links() if link.get("url") == self._link), {})

    def _pick_link(self, url: str) -> None:
        self._link = url
        self._fill_source()

    def _sync_actions(self) -> None:
        text = self.ws.text
        page = self._page
        installed = bool(page.get("installed_game_id"))
        can_install = self.ws.installs_available()
        link = self.link()
        manual = link.get("kind") == "manual"
        self.play.setVisible(installed)
        self.install.setVisible(not installed and not manual and can_install)
        self.install.setEnabled(bool(self._entry) and bool(link or not self._links()))
        self.download_only.setVisible(not installed and not manual and can_install)
        self.open_link.setVisible(manual and bool(link))
        update = installed and page.get("update_available")
        if update:
            label = text("game.update_to", label=page.get("latest_label", ""))
            self.update.setText(label)
            self.update.setAccessibleName(label)
        self.update.setVisible(bool(update) and can_install)
        if not can_install and not installed and not manual:
            self.status.setText(text("game.install.unavailable"))
            self.status.show()

    def show_error(self, message: str) -> None:
        self.status.setText(self.ws.text("game.load.error", message=message))
        self.status.setStyleSheet(f"color: {t.FAIL};")
        self.status.show()

    # --- art ---------------------------------------------------------------------------

    def _render_logo(self) -> None:
        path = self._page.get("logo_path", "") if self._page.get("hero_path") else ""
        if not path:
            self.logo.hide()
            self.title.show()
            return
        from gamedock.ui.window import logo_box

        box_w, box_h = logo_box(self.hero.height(), self.width() - 2 * PAD_X - 220)
        pixmap = self.ws.images.request(path, box_w, box_h, images.LOGO,
                                        self.devicePixelRatioF())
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
            pixmap = self.ws.images.request(path, size.width(), size.height(), images.FILL,
                                            self.devicePixelRatioF())
            if pixmap is not None:
                self.shot_buttons[index].setIcon(pixmap)
                self.shot_buttons[index].setProperty("shotSource", path)

    def _on_image(self, key: str) -> None:
        path = key.split("|", 2)[2]
        if path in self._shots:
            self._render_shots()
        if path == self._page.get("logo_path"):
            self._render_logo()

    def _open_shot(self, index: int) -> None:
        if index < len(self._shots):
            key, ws = self._key, self.ws
            full = ((lambda i, done: ws.load_full_shot(key, i, done))
                    if supports(ws.catalog, "game_screenshot") else None)
            ShotDialog(self.ws.text, self.ws.images, self._shots, index,
                       self._page.get("title", ""), self, full).open()

    # --- actions -----------------------------------------------------------------------

    def _on_install(self, download_only: bool = False) -> None:
        version = self.version()
        self.ws.start_install(self._key, self._entry, title=self._page.get("title", ""),
                              label=version.get("label", ""),
                              cover_path=self._page.get("cover_path", ""),
                              link_url=self._link or None, download_only=download_only)

    def _on_update(self) -> None:
        page = self._page
        latest = (page.get("versions") or [{}])[0] if isinstance(page.get("versions"), list) else {}
        self.ws.start_install(self._key, latest.get("entry_id", "") or self._entry,
                              title=page.get("title", ""), label=page.get("latest_label", ""),
                              cover_path=page.get("cover_path", ""),
                              update_game_id=page.get("installed_game_id") or None)

    def _on_play(self) -> None:
        if self._page.get("installed_game_id"):
            self.ws.play_requested.emit(self._page["installed_game_id"])

    def _on_open_link(self) -> None:
        url = self.link().get("url", "")
        if url:
            self.ws.open_url(QUrl(url))


class SortCombo(QComboBox):
    """The sort menu, as wide as its current entry: the longest («Lanzamiento: más antiguos») would take the
    search field's room at 1100 px. The popup lists every entry whole."""

    def __init__(self) -> None:
        super().__init__()
        self.currentIndexChanged.connect(self.updateGeometry)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().sizeHint()
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        icon = self.iconSize().width() + 6 if not self.itemIcon(self.currentIndex()).isNull() else 0
        content = QSize(self.fontMetrics().horizontalAdvance(self.currentText()) + icon, hint.height())
        width = self.style().sizeFromContents(QStyle.ContentsType.CT_ComboBox, option, content, self).width()
        return QSize(max(width, 80), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def showPopup(self) -> None:  # noqa: N802 - Qt override
        widest = max((self.fontMetrics().horizontalAdvance(self.itemText(i)) for i in range(self.count())),
                     default=0)
        self.view().setMinimumWidth(widest + self.iconSize().width() + 48)
        super().showPopup()


def _folded(text: str) -> str:
    """Casefolded text without accents, so «simulacion» finds «Simulación»."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


class TagPicker(QFrame):
    """«Etiquetas»: Steam's tags the catalog's games carry, the most frequent first with their counts, findable
    by name; checking several keeps the games that carry every one (as Steam's store does)."""

    changed = Signal(list)
    SHOWN = 300  # rows listed at once; the find field reaches the rest

    def __init__(self, text: CatalogText, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("catalogTagPicker")
        self.text = text
        self._tags: list[dict] = []
        self._chosen: list[str] = []
        self._names: dict[str, str] = {}
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(f"QFrame#catalogTagPicker {{ background: {t.ELEVATED}; border: 1px solid {t.LINE_STRONG};"
                           f" border-radius: {t.RADIUS_M}px; }}")
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(8)
        self.find = QLineEdit()
        self.find.setObjectName("catalogTagFind")
        self.find.setPlaceholderText(text("facet.tags.find"))
        self.find.setAccessibleName(text("facet.tags.find"))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._fill)
        box.addWidget(self.find)
        self.list = QTreeWidget()
        self.list.setObjectName("catalogTagList")
        self.list.setAccessibleName(text("facet.tags.name"))
        self.list.setHeaderHidden(True)
        self.list.setColumnCount(2)
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.list.itemChanged.connect(self._on_item)
        box.addWidget(self.list, 1)
        self.empty = QLabel(text("facet.tags.empty"))
        self.empty.setProperty("role", "secondary")
        self.empty.hide()
        box.addWidget(self.empty)
        self.clear = push(text("facet.tags.clear"), "catalogTagClear", role="link", height=24)
        self.clear.clicked.connect(lambda: self.set_chosen([], emit=True))
        box.addWidget(self.clear, 0, Qt.AlignmentFlag.AlignLeft)
        self.find.installEventFilter(self)
        self.resize(320, 420)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is self.find and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Down:
            self.list.setFocus()
            if self.list.topLevelItemCount() and self.list.currentItem() is None:
                self.list.setCurrentItem(self.list.topLevelItem(0))
            return True
        return super().eventFilter(watched, event)

    def chosen(self) -> list[str]:
        return list(self._chosen)

    def name(self, tag: str) -> str:
        return self._names.get(tag, "")

    def set_tags(self, tags: list[dict]) -> None:
        """The tags the current search offers, each {"id", "es", "en", "count"} (the catalog's facets)."""
        self._tags = [tag for tag in tags if isinstance(tag, dict) and tag.get("id")]
        for tag in self._tags:
            self._names[tag["id"]] = tag.get("en" if self.text.language == "en" else "es") or tag.get("es") or ""
        self._fill()

    def set_chosen(self, chosen: list[str], *, emit: bool = False) -> None:
        self._chosen = list(dict.fromkeys(chosen))
        self._fill()
        if emit:
            self.changed.emit(self.chosen())

    def _fill(self) -> None:
        wanted = _folded(self.find.text().strip())
        current = self.list.currentItem()
        current_id = current.data(0, Qt.ItemDataRole.UserRole) if current is not None else None
        counts = {tag["id"]: int(tag.get("count") or 0) for tag in self._tags}
        rows = [tag for tag in self._chosen if tag not in counts] + [tag["id"] for tag in self._tags]
        rows.sort(key=lambda tag: (tag not in self._chosen, -counts.get(tag, 0)))
        if wanted:
            rows = [tag for tag in rows if wanted in _folded(self._names.get(tag, ""))]
        self.list.blockSignals(True)
        self.list.clear()
        keep = None
        for tag in rows[:self.SHOWN]:
            name = self._names.get(tag, "")
            if not name:
                continue
            item = QTreeWidgetItem([name, self.text.number(counts.get(tag, 0))])
            item.setData(0, Qt.ItemDataRole.UserRole, tag)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked if tag in self._chosen else Qt.CheckState.Unchecked)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.list.addTopLevelItem(item)
            if tag == current_id:
                keep = item
        if keep is not None:
            self.list.setCurrentItem(keep)
        self.list.blockSignals(False)
        self.empty.setVisible(self.list.topLevelItemCount() == 0)
        self.clear.setVisible(bool(self._chosen))

    def _on_item(self, item: QTreeWidgetItem, _column: int) -> None:
        tag = item.data(0, Qt.ItemDataRole.UserRole)
        checked = item.checkState(0) == Qt.CheckState.Checked
        chosen = [t_ for t_ in self._chosen if t_ != tag] + ([tag] if checked else [])
        self._chosen = chosen
        self.clear.setVisible(bool(chosen))
        self.changed.emit(self.chosen())

    def open_below(self, anchor: QWidget) -> None:
        self.find.setText("")
        self._fill()
        point = anchor.mapToGlobal(anchor.rect().bottomLeft())
        self.move(point.x(), point.y() + 4)
        self.show()
        self.find.setFocus()


class CatalogWorkspace(QWidget):
    """Grouped catalog grid, game page and Descargas, behind the catalog panel interface."""

    game_added = Signal(str)
    sync_progress = Signal(object)
    library_changed = Signal(str)
    play_requested = Signal(str)
    install_started = Signal(str, bool)  # title, is an update
    idle = Signal()
    page_changed = Signal(str)
    activity_changed = Signal(int)

    def __init__(self, catalog: Any, library: Any, installs: Callable[[], Any],
                 cache: images.ImageCache, language: str = "es",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("catalogWorkspace")
        self.catalog = catalog
        self.library = library
        self.images = cache
        self.text = CatalogText(language)
        self.language = language
        self.open_url: Callable[[QUrl], Any] = QDesktopServices.openUrl
        self._runner = TaskRunner(self, max_threads=4)
        self._runner.idle.connect(self._maybe_idle)
        # card art has its own threads, so a page, a search or details never wait behind the grid
        self._art_runner = TaskRunner(self, max_threads=ART_RUNNING)
        self._art_runner.idle.connect(self._maybe_idle)
        self._cancel = threading.Event()
        self._card_cancel = threading.Event()  # the running card art; set when a game page opens
        self._rec_cancel = threading.Event()  # the open page's recommend_version run
        # #14: mark writes run one at a time, in click order; "Para ti" and its Steam enrichment
        self._mark_runner = TaskRunner(self, max_threads=1)
        self._mark_runner.idle.connect(self._maybe_idle)
        self._mark_seq = 0
        self._for_you = False
        self._for_you_dirty = True  # a mark changed since "Para ti" was last read
        self._for_you_prepare_asked = False  # the session's first preparation is scheduled
        self._for_you_prepare_again = False  # something changed while a preparation ran
        self._enrich_cancel = threading.Event()
        self._enriching = False
        # #19: «Género», «Año» and «Etiquetas», and the store classification behind them
        self._facets_supported = supports(catalog, "facets")
        self._genre = ""
        self._decade = ""
        self._genre_names: dict[str, str] = {}
        self._classify_asked = False  # the automatic classification runs once per session
        self._classifying = False
        # a classification another CatalogService runs (the update check's refresh): shown, then the games reread
        self._foreign_classify = False
        self._classify_watch = QTimer(self)
        self._classify_watch.setInterval(CLASSIFY_WATCH_MS)
        self._classify_watch.timeout.connect(self._watch_classify)
        self._classify_watch.start()
        self._search_gen = 0
        self._loaded = 0
        self._total = 0
        self._loading_more = False
        self._keep_message_once = False  # set when a refresh ends with errors: its reload keeps them shown
        self._cards: dict[str, dict] = {}
        self._library: list[dict] = []
        self._library_dirty = True
        self._art_asked: set[str] = set()
        self._art_queue: deque[str] = deque()
        self._art_running: set[str] = set()
        self._art_supported = supports(catalog, "game_art")
        self._closing = False
        self._sync_bridge = self.sync_progress
        self.sync_progress.connect(self._on_sync_progress)
        self._build(installs, language)
        self.downloads.activity_changed.connect(self.activity_changed)
        self.downloads.library_changed.connect(self.library_changed)
        self.downloads.play_requested.connect(self.play_requested)
        self.downloads.browse_requested.connect(lambda: self.page_changed.emit("catalog"))
        self.downloads.idle.connect(self._maybe_idle)
        cache.loaded.connect(self._on_image)
        self._show_skeleton()
        self.search()
        self._load_age()

    # --- building --------------------------------------------------------------------

    def _build(self, installs: Callable[[], Any], language: str) -> None:
        text = self.text
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.stack.setObjectName("catalogStack")
        outer.addWidget(self.stack)

        browse = QWidget()
        browse.setObjectName("catalogBrowsePage")
        column = QVBoxLayout(browse)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("catalogToolbar")
        # #19: the sort, Género, Año, Etiquetas and Para ti sit beside the search when they fit, else on a
        # second row under it (1100 px wide: the search keeps its 240 px)
        rows = QVBoxLayout(bar)
        rows.setContentsMargins(PAD_X, 4, PAD_X, 14)
        rows.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(10)
        rows.addLayout(row)
        self._filter_row = QHBoxLayout()
        self._filter_row.setSpacing(10)
        self._filter_row.addStretch(1)
        rows.addLayout(self._filter_row)
        self._toolbar = bar
        self._toolbar_row = row
        self._one_row = True
        self.search_input = SearchField("catalogSearchInput", text("catalog.games.search"),
                                        text("catalog.games.search.name"), height=t.SEARCH_H)
        self.search_input.setMaximumWidth(560)
        self.search_input.setMinimumWidth(240)
        self.search_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search_input.textChanged.connect(self._schedule_search)
        self.search_input.returnPressed.connect(self.search)
        self.sort = SortCombo()
        self.sort.setObjectName("catalogSort")
        self.sort.setAccessibleName(text("catalog.sort.name"))
        self.sort.setMinimumHeight(t.SEARCH_H)
        sorts = ("recent", "az") + (FACET_SORTS if self._facets_supported else ())
        for sort in sorts:
            self.sort.addItem(icons.icon("sort", t.TEXT_2, size=16), text(f"sort.{sort}"), sort)
        self.sort.currentIndexChanged.connect(self.search)
        self.sort.currentIndexChanged.connect(lambda _i: QTimer.singleShot(0, self, self._layout_toolbar))
        # #19: single choices with their counts (QMenu shows the text after a tab right-aligned), and the tags
        self.genre_button = self._facet_button(text("facet.genre"), "catalogGenreButton", text("facet.genre.name"))
        self.genre_menu = QMenu(self)
        self.genre_menu.setObjectName("catalogGenreMenu")
        self.genre_button.setMenu(self.genre_menu)
        self.decade_button = self._facet_button(text("facet.decade"), "catalogDecadeButton",
                                                text("facet.decade.name"))
        self.decade_menu = QMenu(self)
        self.decade_menu.setObjectName("catalogDecadeMenu")
        self.decade_button.setMenu(self.decade_menu)
        self.tags_button = self._facet_button(text("facet.tags"), "catalogTagsButton", text("facet.tags.name"))
        self.tag_picker = TagPicker(text, self)
        self.tag_picker.changed.connect(self._on_tags)
        self.tags_button.clicked.connect(lambda: self.tag_picker.open_below(self.tags_button))
        for button in (self.genre_button, self.decade_button, self.tags_button):
            button.setVisible(self._facets_supported)
        # #14: "Para ti" lists games like the ones marked Me gusta / Me encanta, each with its reason
        self.for_you = push(text("foryou.button"), "catalogForYouButton", role="chip", icon_name="love",
                            icon_color=t.TEXT_2, height=t.SEARCH_H, tip=text("foryou.name"))
        self.for_you.setCheckable(True)
        self.for_you.setFixedHeight(t.SEARCH_H)
        self.for_you.toggled.connect(self._toggle_for_you)
        self.filters = QWidget()
        self.filters.setObjectName("catalogFilters")
        self.filters.setProperty("role", "clear")
        filters = QHBoxLayout(self.filters)
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setSpacing(10)
        for widget in (self.sort, self.genre_button, self.decade_button, self.tags_button, self.for_you):
            filters.addWidget(widget)
        row.addWidget(self.search_input, 1)
        row.addWidget(self.filters)
        row.addStretch(0)
        row.addSpacing(8)
        self.count_label = QLabel("")
        self.count_label.setObjectName("catalogCount")
        self.count_label.setFont(fonts.numeric_font(t.SECONDARY_PX, QFont.Weight.DemiBold))
        self.age_label = QLabel("")
        self.age_label.setObjectName("catalogAge")
        self.age_label.setProperty("role", "muted")
        self.age_label.setFont(fonts.numeric_font(t.SECONDARY_PX))
        self.refresh_button = icon_button("refresh", "catalogRefreshButton",
                                          text("catalog.refresh"))
        self.refresh_button.clicked.connect(self.refresh_index)
        row.addWidget(self.count_label)
        row.addWidget(self.age_label)
        row.addWidget(self.refresh_button)
        bar.installEventFilter(self)
        column.addWidget(bar)
        self.sync_bar = QProgressBar()
        self.sync_bar.setObjectName("catalogSyncBar")
        self.sync_bar.setTextVisible(False)
        self.sync_bar.setFixedHeight(3)
        self.sync_bar.hide()
        column.addWidget(self.sync_bar)
        # #19: the store classification's progress, one line under the bar
        self.sync_note = ElideLabel("")
        self.sync_note.setObjectName("catalogSyncNote")
        self.sync_note.setProperty("role", "muted")
        self.sync_note.setFont(fonts.numeric_font(t.SECONDARY_PX))
        self.sync_note.setContentsMargins(PAD_X, 6, PAD_X, 10)
        self.sync_note.hide()
        column.addWidget(self.sync_note)
        self.message = ElideLabel("")
        self.message.setObjectName("catalogMessage")
        self.message.setProperty("role", "secondary")
        self.message.setContentsMargins(PAD_X, 0, PAD_X, 8)
        self.message.hide()
        column.addWidget(self.message)
        grid_box = QWidget()
        grid_row = QHBoxLayout(grid_box)
        grid_row.setContentsMargins(PAD_X - covers.RING, 0, PAD_X - covers.RING - 8, 0)
        self.grid = covers.CoverGrid("catalogGrid", text("catalog.grid.name"), language=language)
        self.grid.itemActivated.connect(self._open_item)
        self.grid.itemClicked.connect(self._open_item)
        self.grid.near_end.connect(self.load_more)
        self.grid.viewport_moved.connect(self._queue_art)
        self.grid.covers_resized.connect(self._refresh_art)
        grid_row.addWidget(self.grid)
        column.addWidget(grid_box, 1)
        self.empty_label = QLabel("")
        self.empty_label.setObjectName("catalogEmptyLabel")
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        column.addWidget(self.empty_label)
        column.addSpacing(12)
        self.browse_page = browse
        self.stack.addWidget(browse)

        self.game_page = GamePageView(self)
        self.game_page.back_requested.connect(self.show_browse)
        self.stack.addWidget(self.game_page)
        self.downloads = DownloadsView(installs, self.library, self.images, language)
        self.stack.addWidget(self.downloads)
        self.job_list = self.downloads.job_list

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if watched is getattr(self, "_toolbar", None) and event.type() == QEvent.Type.Resize:
            self._layout_toolbar()
        return super().eventFilter(watched, event)

    def _layout_toolbar(self) -> None:
        """One row when the search keeps its minimum beside the choices and the count, else two rows."""
        bar = self._toolbar
        spacing = self._toolbar_row.spacing()
        need = (self.search_input.minimumWidth() + self.filters.sizeHint().width() + 8
                + sum(w.sizeHint().width() for w in (self.count_label, self.age_label, self.refresh_button))
                + 5 * spacing)
        one_row = need <= bar.width() - 2 * PAD_X
        if one_row == self._one_row:
            return
        self._one_row = one_row
        if one_row:
            self._filter_row.removeWidget(self.filters)
            self._toolbar_row.insertWidget(1, self.filters)
        else:
            self._toolbar_row.removeWidget(self.filters)
            self._filter_row.insertWidget(0, self.filters)

    def toolbar_rows(self) -> int:
        return 1 if self._one_row else 2

    def _show_skeleton(self, count: int = 12) -> None:
        """Placeholder cards while the first grouped query runs (about 5 s once on real data)."""
        self.grid.clear()
        for index in range(count):
            item = QListWidgetItem()
            covers.set_card(item, title="", caption="", key=f"skeleton:{index}", kind="skeleton")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.grid.addItem(item)
        self.count_label.setText(self.text("catalog.loading"))

    # --- pages -----------------------------------------------------------------------

    def show_browse(self) -> None:
        self._stop_recommend()
        if self.stack.currentWidget() is self.downloads:
            self.stack.setCurrentWidget(self.browse_page)
        elif self.stack.currentWidget() is self.game_page:
            self.stack.setCurrentWidget(self.browse_page)
            self.grid.setFocus()
            self.page_changed.emit("catalog")
        if self._library_dirty or (self._for_you and self._for_you_dirty):
            self.search()
        else:
            QTimer.singleShot(0, self, self._queue_art)  # card art paused while the page was open

    def show_game(self, key: str) -> None:
        self._stop_recommend()
        self._pause_card_art()
        card = self._cards.get(key, {"key": key, "title": ""})
        self.game_page.open(card)
        self.stack.setCurrentWidget(self.game_page)
        self.page_changed.emit("game")
        self.game_page.back.setFocus()
        self._load_page(key)

    def show_downloads(self) -> None:
        self.stack.setCurrentWidget(self.downloads)
        self.downloads.load()

    def downloads_shown(self) -> bool:
        return self.stack.currentWidget() is self.downloads

    def game_page_shown(self) -> bool:
        return self.stack.currentWidget() is self.game_page

    # --- library badges --------------------------------------------------------------

    def set_library(self, games: list[dict]) -> None:
        self._library = [dict(g) for g in games]
        self._library_dirty = True
        if self.isVisible() and self.stack.currentWidget() is self.browse_page:
            self.search(keep=True)

    # --- search ----------------------------------------------------------------------

    def _schedule_search(self) -> None:
        if self._for_you and self.search_input.text().strip():
            self.for_you.setChecked(False)  # a search looks through every game
        if not hasattr(self, "_search_timer"):
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(SEARCH_DELAY_MS)
            self._search_timer.timeout.connect(self.search)
        self._search_timer.start()

    def search(self, *_args: object, keep: bool = False) -> None:
        if self._closing:
            return
        self._search_gen += 1
        gen = self._search_gen
        query = self.search_input.text().strip()
        sort = self.sort.currentData() or "recent"
        library = list(self._library) if self._library_dirty else None
        catalog = self.catalog
        for_you = self._for_you and supports(catalog, "recommend_games")
        choices = self._facet_args()
        cancel = self._cancel

        def work() -> object:
            if library is not None and supports(catalog, "set_library"):
                try:
                    catalog.set_library(library)
                except NotImplementedError:
                    pass
            if for_you:
                return catalog.recommend_games(limit=PAGE, cancel=cancel)
            result = catalog.search_games(query, sort=sort, offset=0, limit=PAGE, **choices)
            if self._facets_supported and isinstance(result, dict):
                result = {**result, "facets": catalog.facets(query, **choices)}
            return result

        self._runner.start(f"search:{gen}", guarded(work),
                           lambda result: self._on_results(gen, result, replace=True, keep=keep,
                                                           for_you=for_you, library_sent=library is not None),
                           lambda message: self._on_search_error(gen, message))

    def load_more(self) -> None:
        if self._loading_more or self._loaded >= self._total or self._closing or self._for_you:
            return
        self._loading_more = True
        gen = self._search_gen
        query = self.search_input.text().strip()
        sort = self.sort.currentData() or "recent"
        offset = self._loaded
        catalog = self.catalog
        choices = self._facet_args()
        self._runner.start(
            f"more:{gen}:{offset}",
            guarded(lambda: catalog.search_games(query, sort=sort, offset=offset, limit=PAGE, **choices)),
            lambda result: self._on_results(gen, result, replace=False),
            lambda message: self._on_search_error(gen, message))

    def _on_results(self, gen: int, result: object, *, replace: bool, keep: bool = False,
                    for_you: bool = False, library_sent: bool = False) -> None:
        if not replace:
            self._loading_more = False
        elif gen == self._search_gen:
            self._loading_more = False
        if gen != self._search_gen or self._closing:
            return
        if result is UNSUPPORTED or not isinstance(result, dict):
            self._show_message(self.text("game.install.unavailable"))
            return
        if replace:
            self._library_dirty = False
            if isinstance(result.get("facets"), dict):
                self._apply_facets(result["facets"])
        items = [card for card in result.get("items") or [] if isinstance(card, dict)]
        self._total = len(items) if for_you else int(result.get("total") or 0)
        current_key = None
        scroll = 0
        if replace:
            current = self.grid.currentItem()
            current_key = current.data(covers.KEY_ROLE) if (current and keep) else None
            scroll = self.grid.verticalScrollBar().value() if keep else 0
            self.grid.clear()
            self._loaded = 0
            if not keep:
                self._art_queue.clear()
        for card in items:
            self._cards[card["key"]] = {**self._cards.get(card["key"], {}), **card}
            item = QListWidgetItem()
            self._fill_card(item, self._cards[card["key"]])
            self.grid.addItem(item)
            if current_key == card["key"]:
                self.grid.setCurrentItem(item)
        self._loaded += len(items)
        if replace and keep:
            self.grid.verticalScrollBar().setValue(scroll)
        if for_you:
            self.count_label.setText(self.text("foryou.count.one" if self._total == 1 else "foryou.count.many",
                                               count=self.text.number(self._total)))
        else:
            self.count_label.setText(self.text("catalog.games.one" if self._total == 1
                                               else "catalog.games.many",
                                               count=self.text.number(self._total)))
        empty = self._total == 0
        query = self.search_input.text().strip()
        if for_you:
            self._for_you_marked = int(result.get("marked") or 0)
            self.empty_label.setText(self._for_you_empty_text())
        else:
            self.empty_label.setText(self.text("catalog.games.empty" if query
                                               else "catalog.games.empty_index"))
        self.empty_label.setVisible(empty)
        self.grid.setVisible(not empty)
        if replace and self._keep_message_once:
            self._keep_message_once = False  # a refresh's own reload keeps the refresh's error line
        else:
            self.message.hide()
        QTimer.singleShot(0, self, self._queue_art)
        QTimer.singleShot(0, self, self._fill_viewport)
        if for_you and replace and self._for_you_marked and self._for_you_dirty:
            self._enrich()
        if replace and not for_you and self._total and not self._classify_asked:
            self._classify_asked = True
            QTimer.singleShot(CLASSIFY_DELAY_MS, self, self._auto_classify)
        if replace and not for_you and (library_sent or not self._for_you_prepare_asked):
            first = not self._for_you_prepare_asked  # the session's first screen: its covers go first
            self._for_you_prepare_asked = True
            QTimer.singleShot(FOR_YOU_PREPARE_MS if first else 0, self, self._prepare_for_you)

    def _fill_viewport(self) -> None:
        """Infinite scroll also needs a next page when the first one does not fill the view."""
        if self._closing or self._loaded >= self._total or not self.grid.isVisible():
            return
        self.grid.doItemsLayout()
        bar = self.grid.verticalScrollBar()
        if bar.maximum() - bar.value() < self.grid.cell_height():
            self.load_more()

    def _on_search_error(self, gen: int, message: str) -> None:
        self._loading_more = False
        if gen == self._search_gen:
            self._show_message(self.text("catalog.error", message=message))

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.show()

    def _reason(self, card: dict) -> str:
        """«Porque te encanta Satisfactory»: why "Para ti" lists this card ("" outside "Para ti")."""
        if not (self._for_you and card.get("reason_title")):
            return ""
        mark = "love" if card.get("reason_mark") == "love" else "like"
        return self.text(f"foryou.reason.{mark}", title=card["reason_title"])

    def _caption(self, card: dict) -> str:
        reason = self._reason(card)
        if reason:
            # the card is narrow: when the whole reason does not fit, «Como Satisfactory» keeps the game's name
            # readable (the full reason stays in the tooltip and the accessible text)
            width = self.grid.cover_size().width()
            metrics = QFontMetrics(fonts.numeric_font(t.CAPTION_PX))
            if metrics.horizontalAdvance(reason) <= width:
                return reason
            return self.text("foryou.reason.short", title=card["reason_title"])
        sort = self.sort.currentData()
        if sort in ("newest", "oldest"):  # #19: the value the grid is sorted by, where the release reads
            return str(card["year"]) if card.get("year") else self.text("card.year.none")
        if sort == "rating":
            rating = card.get("rating") or {}
            if not rating.get("reviews"):
                return self.text("card.rating.none")
            return self.text("card.rating", percent=rating.get("percent", 0), count=self.text.number(rating["reviews"]))
        if sort == "developer":
            return card.get("developer") or self.text("card.developer.none")
        parts = [card.get("latest_label", "")]
        date = self.text.short_date(card.get("latest_date", ""))
        if date:
            parts.append(date)
        return " · ".join(part for part in parts if part)

    def _fill_card(self, item: QListWidgetItem, card: dict) -> None:
        badge = "update" if card.get("update_available") else (
            "installed" if card.get("installed_game_id") else "")
        covers.set_card(item, title=card.get("title", ""), caption=self._caption(card),
                        key=card["key"], badge=badge, language=self.language)
        reason = self._reason(card)
        if reason:
            item.setToolTip(f"{card.get('title', '')}\n{reason}")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{card.get('title', '')}, {reason}")
        self._set_art(item, card)

    def _set_art(self, item: QListWidgetItem, card: dict) -> None:
        size = self.grid.cover_size()
        path = card.get("cover_path", "")
        pixmap = (self.images.request(path, size.width(), size.height(), images.FILL,
                                      self.devicePixelRatioF()) if path else None)
        if pixmap is not None and self.images.is_landscape(path):
            pixmap = None  # an og/header image cropped to 2:3 says nothing: typographic cover
        item.setData(covers.ART_ROLE, pixmap)

    def _refresh_art(self) -> None:
        for row in range(self.grid.count()):
            item = self.grid.item(row)
            card = self._cards.get(item.data(covers.KEY_ROLE))
            if card is not None:
                if self._for_you:
                    self._fill_card(item, card)  # the reason's fit follows the card width
                else:
                    self._set_art(item, card)

    def _on_image(self, key: str) -> None:
        path = key.split("|", 2)[2]
        for row in self.grid.visible_rows():
            item = self.grid.item(row)
            card = self._cards.get(item.data(covers.KEY_ROLE))
            if card is not None and card.get("cover_path") == path:
                self._set_art(item, card)

    def _open_item(self, item: QListWidgetItem) -> None:
        key = item.data(covers.KEY_ROLE)
        if key and item.data(covers.KIND_ROLE) != "skeleton":
            self.show_game(key)

    # --- art for visible cards -------------------------------------------------------

    def _wants_art(self, key: str) -> bool:
        card = self._cards.get(key)
        if card is None or key in self._art_asked:
            return False  # skeleton placeholders, or asked once this session already
        cover = card.get("cover_path", "")
        if cover:
            return self.images.is_landscape(cover)  # a header, not a 2:3 cover: a portrait may exist now
        return card.get("art_state", "unknown") != "cached"

    def _queue_art(self) -> None:
        """Visible cards without a 2:3 cover first, then the cards of the next screen."""
        if self._closing:
            return
        rows = self.grid.visible_rows()
        for row in rows:  # cached covers decoded while off-screen: attach them now, no worker round trip
            item = self.grid.item(row)
            card = self._cards.get(item.data(covers.KEY_ROLE))
            if card is not None and card.get("cover_path") and item.data(covers.ART_ROLE) is None:
                self._set_art(item, card)
        if not self._art_supported:
            return
        following: list[int] = []
        row = (rows[-1] + 1) if rows else 0
        while rows and row < self.grid.count() and len(following) < len(rows):
            if not self.grid.item(row).isHidden():
                following.append(row)
            row += 1
        wanted = [key for key in (self.grid.item(r).data(covers.KEY_ROLE) for r in rows + following)
                  if self._wants_art(key)]
        self._art_queue = deque(wanted[:ART_QUEUE])
        self._pump_art()

    def _pump_art(self) -> None:
        if self.stack.currentWidget() is self.game_page:
            return  # the open page's own art goes first; the grid resumes on show_browse
        while self._art_queue and len(self._art_running) < ART_RUNNING and self._art_supported:
            key = self._art_queue.popleft()
            if key in self._art_asked:
                continue
            self._art_asked.add(key)
            self._art_running.add(key)
            stop = self._card_cancel
            self._art_runner.start(f"art:{key}",
                                   guarded(lambda k=key, c=self.catalog, s=stop: c.game_art(k, cancel=s)),
                                   lambda result, k=key: self._on_art(k, result),
                                   lambda _message, k=key, s=stop: self._on_art_failed(k, s))

    def _pause_card_art(self) -> None:
        """A game page opened: stop the running card art so the page's requests go first."""
        if self._art_running:
            self._card_cancel.set()
            self._card_cancel = threading.Event()

    def _on_art_failed(self, key: str, stop: threading.Event) -> None:
        if stop.is_set() and not self._closing:
            self._art_asked.discard(key)  # cancelled for a page, not failed: asked again on browse
        self._on_art(key, None)

    def art_queue(self) -> list[str]:
        return list(self._art_queue)

    def art_running(self) -> set[str]:
        return set(self._art_running)

    def _on_art(self, key: str, result: object) -> None:
        self._art_running.discard(key)
        if result is UNSUPPORTED:
            self._art_supported = False
            self._art_queue.clear()
            return
        if isinstance(result, dict) and not self._closing:
            card = self._cards.setdefault(key, {"key": key})
            for field in ("cover_path", "art_state", "hero_path", "logo_path"):
                if field in result:
                    card[field] = result[field]
            for row in range(self.grid.count()):
                item = self.grid.item(row)
                if item.data(covers.KEY_ROLE) == key:
                    self._set_art(item, card)
            if self.game_page.key() == key:
                self.game_page.apply_page(result)
        if not self._art_queue and not self._art_running:
            QTimer.singleShot(0, self, self._queue_art)  # the next visible cards still without art
        self._pump_art()

    # --- game page loading -------------------------------------------------------------

    def _load_page(self, key: str) -> None:
        catalog = self.catalog

        def page_done(result: object) -> None:
            if isinstance(result, dict) and self.game_page.key() == key:
                self.game_page.apply_page(result)
                self.load_details(key, None)

        self._runner.start(f"page:{key}:{self._search_gen}:{id(self.game_page)}",
                           guarded(lambda: catalog.get_game(key)), page_done,
                           lambda message: self._page_error(key, message))
        self._start_page_art(key)

    def _start_page_art(self, key: str) -> None:
        """The page's Steam art in a worker, and while it runs a local re-read every PAGE_POLL_MS that
        shows what is already cached (the catalog stores each image as it arrives)."""
        if not self._art_supported:
            return
        catalog, cancel = self.catalog, self._cancel
        self._runner.start(
            f"pageart:{key}",
            guarded(lambda: catalog.game_art(key, hero=True, screenshots=True, cancel=cancel)),
            lambda result: self._on_page_art(key, result), lambda _message: None)
        if not hasattr(self, "_page_poll"):
            self._page_poll = QTimer(self)
            self._page_poll.setInterval(PAGE_POLL_MS)
            self._page_poll.timeout.connect(self._poll_page_art)
        self._page_poll.start()

    def _poll_page_art(self) -> None:
        key = self.game_page.key()
        if self._closing or not self.game_page_shown() or not self._runner.is_busy(f"pageart:{key}"):
            self._page_poll.stop()
            return
        if self._runner.any_busy("pagepoll:"):
            return
        catalog = self.catalog

        def done(result: object) -> None:
            if isinstance(result, dict) and self.game_page.key() == key and self._runner.is_busy(f"pageart:{key}"):
                self.game_page.apply_page(result)

        self._runner.start(f"pagepoll:{key}", guarded(lambda: catalog.get_game(key)), done, lambda _m: None)

    def _follow(self, old: str, new: str) -> None:
        """Re-key the open page and its card after ``game_details`` moved the page."""
        self.game_page.rekey(new)
        card = self._cards.pop(old, None)
        if card is not None:
            self._cards[new] = {**card, "key": new}
        for row in range(self.grid.count()):
            item = self.grid.item(row)
            if item.data(covers.KEY_ROLE) == old:
                item.setData(covers.KEY_ROLE, new)
        self._library_dirty = True  # the next browse re-reads the grouped list
        self._start_page_art(new)

    def load_full_shot(self, key: str, index: int, done: Callable[[str], Any]) -> None:
        """The full-size screenshot ``index`` of ``key`` in a worker; ``done(path)`` ("" when none)."""
        if self._closing:
            return
        catalog, cancel = self.catalog, self._cancel

        def finished(result: object) -> None:
            done(result if isinstance(result, str) else "")

        self._runner.start(f"shotfull:{key}:{index}",
                           guarded(lambda: catalog.game_screenshot(key, index, cancel=cancel)),
                           finished, lambda _message: done(""))

    def _on_page_art(self, key: str, result: object) -> None:
        if result is UNSUPPORTED:
            self._art_supported = False
        elif isinstance(result, dict) and self.game_page.key() == key:
            self.game_page.apply_page(result)

    def load_details(self, key: str, entry_id: str | None) -> None:
        if not supports(self.catalog, "game_details"):
            return
        catalog, cancel = self.catalog, self._cancel

        def done(result: object) -> None:
            if not isinstance(result, dict) or self.game_page.key() != key:
                return
            moved = result.get("key") or key
            if moved != key:  # the page's real heading moved it to another game: follow it
                self._follow(key, moved)
            self.game_page.apply_page(result)
            if entry_id is None:  # the newest version is read: is it one that installs by itself?
                self._recommend(moved)

        self._runner.start(f"details:{key}:{entry_id}",
                           guarded(lambda: catalog.game_details(key, entry_id, cancel=cancel)),
                           done, lambda message: self._page_error(key, message))

    def _recommend(self, key: str) -> None:
        """Newest version manual-only: look for the newest automatic one in a worker (#8)."""
        page = self.game_page
        if self._closing or not supports(self.catalog, "recommend_version") \
                or not page.needs_recommendation():
            return
        self._stop_recommend()
        catalog, token = self.catalog, page.open_token
        cancel = self._rec_cancel = threading.Event()

        def done(result: object) -> None:
            if page.open_token != token or page.key() != key:
                return  # the reader left this page; its answer is dropped
            if isinstance(result, dict):
                page.apply_recommendation(result)
            else:
                page.recommend_failed()

        def failed(_message: str) -> None:
            if page.open_token == token:
                page.recommend_failed()

        if self._runner.start(f"recommend:{key}:{token}",
                              guarded(lambda: catalog.recommend_version(key, cancel=cancel)),
                              done, failed):
            page.recommend_started()

    def _stop_recommend(self) -> None:
        self._rec_cancel.set()

    # --- Para ti (#14) -----------------------------------------------------------------

    def _toggle_for_you(self, checked: bool) -> None:
        self._for_you = bool(checked)
        self.sort.setEnabled(not checked)
        # #19: "Para ti" ranks the games most like the marks (60 at most); filtering that short list would hide
        # what it recommends, so the choices wait while it is on (parent's decision, his to change)
        for button in (self.genre_button, self.decade_button, self.tags_button):
            button.setEnabled(not checked)
            button.setToolTip(self.text("facet.disabled") if checked else button.accessibleName())
        if checked and self.search_input.text().strip():
            self.search_input.blockSignals(True)
            self.search_input.setText("")
            self.search_input.blockSignals(False)
        self.grid.setAccessibleName(self.text("foryou.name") if checked else self.text("catalog.grid.name"))
        self.search()

    def for_you_shown(self) -> bool:
        return self._for_you

    def _for_you_empty_text(self) -> str:
        if not getattr(self, "_for_you_marked", 0):
            return self.text("foryou.empty")
        return self.text("foryou.searching" if self._enriching else "foryou.none")

    def _prepare_for_you(self) -> None:
        """#20: rank "Para ti" in a worker, so that opening it shows the list at once: the catalog keeps the
        ranking until a mark, the library or its Steam data changes. Nothing is ranked while nothing is marked;
        a change that arrives while a preparation runs prepares once more after it."""
        if self._closing or not supports(self.catalog, "recommend_games"):
            return
        catalog, cancel = self.catalog, self._cancel

        def work() -> object:
            if supports(catalog, "marks") and not catalog.marks():
                return None
            return catalog.recommend_games(limit=PAGE, cancel=cancel)

        def finished(*_args: object) -> None:
            if self._for_you_prepare_again and not self._closing:
                self._for_you_prepare_again = False
                self._prepare_for_you()

        if not self._runner.start("foryou-prepare", guarded(work), finished, finished):
            self._for_you_prepare_again = True

    def _enrich(self) -> None:
        """Steam data for the marks (store tags and look-alikes) in a worker, then "Para ti" again."""
        if self._closing or self._enriching or not supports(self.catalog, "enrich_recommendations"):
            return
        catalog = self.catalog
        cancel = self._enrich_cancel = threading.Event()
        self._for_you_dirty = False  # marks changed during the run set it again

        def finished(result: object, message: str = "") -> None:
            self._enriching = False
            if self._closing:
                return
            errors = result.get("errors") if isinstance(result, dict) else None
            if self._for_you:
                if message or errors:
                    self._show_message(self.text("foryou.failed", message=message or str(errors[0])))
                    self._keep_message_once = True
                self.search(keep=True)
            else:  # #20: left before Steam answered: what it answered is ranked before "Para ti" opens again
                self._prepare_for_you()

        if self._runner.start("enrich", guarded(lambda: catalog.enrich_recommendations(cancel=cancel)),
                              finished, lambda message: finished(None, message)):
            self._enriching = True
            if self._total == 0:
                self.empty_label.setText(self._for_you_empty_text())

    # --- marks (#14) -------------------------------------------------------------------

    def set_mark(self, key: str, mark: str, done: Callable[..., Any]) -> None:
        """Store a game's mark in a worker (writes run one at a time, in click order);
        ``done(stored_mark)``, or ``done(None, message)`` when the catalog refused it."""
        if self._closing or not supports(self.catalog, "set_mark"):
            done(None, self.text("game.install.unavailable"))
            return
        self._mark_seq += 1
        catalog = self.catalog

        def finished(result: object) -> None:
            if result is UNSUPPORTED or not isinstance(result, dict):
                done(None, self.text("game.install.unavailable"))
                return
            self._for_you_dirty = True
            self._prepare_for_you()
            done(str(result.get("mark") or ""))

        self._mark_runner.start(f"mark:{self._mark_seq}", guarded(lambda: catalog.set_mark(key, mark)),
                                finished, lambda message: done(None, message))

    def _page_error(self, key: str, message: str) -> None:
        if self.game_page.key() == key and not self._closing:
            self.game_page.show_error(message)

    # --- index age and refresh -------------------------------------------------------

    def _load_age(self) -> None:
        if not supports(self.catalog, "index_age"):
            self.age_label.hide()
            return

        def done(age: object) -> None:
            if age is UNSUPPORTED:
                self.age_label.hide()
            else:
                self.age_label.setText(self.text.age(age if isinstance(age, (int, float)) else None))
                self.age_label.show()

        self._runner.start("age", guarded(self.catalog.index_age), done, lambda _m: None)

    def refresh_index(self) -> None:
        if self._closing or not supports(self.catalog, "sync_index"):
            return
        catalog, cancel, bridge = self.catalog, self._cancel, self._sync_bridge

        def progress(info: object = None, *_args: object) -> None:
            if isinstance(info, dict):
                try:
                    bridge.emit(dict(info))
                except RuntimeError:
                    pass

        def done(result: object) -> None:
            self.sync_bar.hide()
            self.sync_note.hide()
            self.refresh_button.setEnabled(True)
            errors = result.get("errors") if isinstance(result, dict) else None
            facets = result.get("facets") if isinstance(result, dict) else None
            if not errors and isinstance(facets, dict) and facets.get("errors"):
                self._show_message(self.text("facets.failed", message=str(facets["errors"][0])))
                self._keep_message_once = True
            if errors:
                self._show_message(self.text("catalog.scan.errors", count=len(errors),
                                             first=str(errors[0])))
                self._keep_message_once = True
            self._load_age()
            self.search(keep=True)

        def failed(message: str) -> None:
            self.sync_bar.hide()
            self.sync_note.hide()
            self.refresh_button.setEnabled(True)
            self._show_message(self.text("catalog.refresh.failed", message=message))

        def work() -> object:
            result = catalog.sync_index(progress, cancel, incremental=True)
            if isinstance(result, dict) and "facets" not in result and supports(catalog, "classify"):
                # #19: never classified (the automatic start may be off): a manual refresh starts it
                result = {**result, "facets": catalog.classify(progress=progress, cancel=cancel)}
            return result

        if self._runner.start("sync", guarded(work), done, failed):
            self.refresh_button.setEnabled(False)
            self.sync_bar.setRange(0, 0)
            self.sync_bar.show()
            self.age_label.setText(self.text("catalog.refreshing"))

    # --- genre, year and tags (#19) ----------------------------------------------------

    def _facet_button(self, label: str, name: str, accessible: str) -> QPushButton:
        button = push(label, name, role="chip", height=t.SEARCH_H, tip=accessible, accessible=accessible)
        button.setCheckable(True)
        button.setFixedHeight(t.SEARCH_H)
        button.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
        return button

    def _facet_args(self) -> dict:
        if not self._facets_supported:
            return {}
        return {"genre": self._genre, "decade": self._decade, "tags": self.tag_picker.chosen()}

    def _menu_action(self, menu: QMenu, group: QActionGroup, label: str, count: int | None, value: str,
                     current: str, choose: Callable[[str], Any]) -> None:
        action = menu.addAction(label if count is None else f"{label}\t{self.text.number(count)}")
        action.setCheckable(True)
        action.setChecked(value == current)
        action.setData(value)
        group.addAction(action)
        action.triggered.connect(lambda _checked=False, v=value: choose(v))

    def _apply_facets(self, facets: dict) -> None:
        """The counts of the current search on each choice, and the active choice on its button."""
        name = "en" if self.language == "en" else "es"
        every = facets.get("any") if isinstance(facets.get("any"), dict) else {}
        loose = facets.get("unclassified") if isinstance(facets.get("unclassified"), dict) else {}
        self.genre_menu.clear()
        group = QActionGroup(self.genre_menu)
        self._menu_action(self.genre_menu, group, self.text("facet.all"), every.get("genre"), "", self._genre,
                          self._choose_genre)
        listed = set()
        for genre in facets.get("genres") or []:
            label = genre.get(name) or genre.get("es") or genre["id"]
            self._genre_names[genre["id"]] = label
            listed.add(genre["id"])
            self._menu_action(self.genre_menu, group, label, genre.get("count", 0), genre["id"], self._genre,
                              self._choose_genre)
        if self._genre and self._genre != "none" and self._genre not in listed:
            self._menu_action(self.genre_menu, group, self._genre_names.get(self._genre, self._genre), 0,
                              self._genre, self._genre, self._choose_genre)
        self.genre_menu.addSeparator()
        self._menu_action(self.genre_menu, group, self.text("facet.none"), loose.get("genre", 0), "none",
                          self._genre, self._choose_genre)
        self.decade_menu.clear()
        group = QActionGroup(self.decade_menu)
        self._menu_action(self.decade_menu, group, self.text("facet.all"), every.get("decade"), "", self._decade,
                          self._choose_decade)
        decades = [d for d in facets.get("decades") or [] if str(d.get("id", "")).isdigit()]
        if self._decade and self._decade != "none" and self._decade not in {d["id"] for d in decades}:
            decades.append({"id": self._decade, "count": 0})
        for decade in sorted(decades, key=lambda d: d["id"], reverse=True):
            self._menu_action(self.decade_menu, group, self._decade_label(decade["id"]), decade.get("count", 0),
                              decade["id"], self._decade, self._choose_decade)
        self.decade_menu.addSeparator()
        self._menu_action(self.decade_menu, group, self.text("facet.none"), loose.get("decade", 0), "none",
                          self._decade, self._choose_decade)
        self.tag_picker.set_tags(facets.get("tags") or [])
        self._sync_facet_buttons()

    def _decade_label(self, decade: str) -> str:
        return self.text("facet.decade.value", start=decade, end=int(decade) + 9)

    def _sync_facet_buttons(self) -> None:
        def label(value: str, default: str, named: str) -> str:
            return default if not value else (self.text("facet.none") if value == "none" else named)

        self.genre_button.setText(label(self._genre, self.text("facet.genre"),
                                        self._genre_names.get(self._genre, self._genre)))
        self.genre_button.setChecked(bool(self._genre))
        self.decade_button.setText(label(self._decade, self.text("facet.decade"),
                                         self._decade_label(self._decade) if self._decade.isdigit() else ""))
        self.decade_button.setChecked(bool(self._decade))
        chosen = self.tag_picker.chosen()
        single = self.tag_picker.name(chosen[0]) if len(chosen) == 1 else ""
        self.tags_button.setText(single or (self.text("facet.tags.many", count=len(chosen)) if chosen
                                            else self.text("facet.tags")))
        self.tags_button.setChecked(bool(chosen))
        QTimer.singleShot(0, self, self._layout_toolbar)  # a longer label may need the second row

    def _choose_genre(self, value: str) -> None:
        self._genre = value
        self._sync_facet_buttons()
        self.search()

    def _choose_decade(self, value: str) -> None:
        self._decade = value
        self._sync_facet_buttons()
        self.search()

    def _on_tags(self, _chosen: list) -> None:
        self._sync_facet_buttons()
        self._schedule_search()

    def genre(self) -> str:
        return self._genre

    def decade(self) -> str:
        return self._decade

    # --- the store classification (#19) ------------------------------------------------

    def _auto_classify(self) -> None:
        """The first catalog open of a session classifies the catalog (or resumes a cut pass, or matches new
        titles), honouring the automatic catalog refresh setting as the refresh does."""
        if self._closing or not supports(self.catalog, "classify"):
            return
        settings: Any = None
        if supports(self.library, "settings"):
            try:
                settings = self.library.settings()
            except Exception:  # noqa: BLE001 - unreadable settings: the defaults (refresh on) apply
                settings = None
        if isinstance(settings, dict) and not settings.get("auto_refresh_catalog", True):
            return
        self.classify()

    def classify(self) -> bool:
        """Run the catalog's classification in a worker, its progress on one line under the sync bar."""
        if self._closing or self._classifying or self._runner.is_busy("sync") or not supports(self.catalog, "classify"):
            return False
        catalog, cancel, bridge = self.catalog, self._cancel, self._sync_bridge

        def progress(info: object = None, *_args: object) -> None:
            if isinstance(info, dict):
                try:
                    bridge.emit(dict(info))
                except RuntimeError:
                    pass

        def finished(result: object, message: str = "") -> None:
            self._classifying = False
            if self._closing:
                return
            if not self._runner.is_busy("sync"):
                self.sync_bar.hide()
            self.sync_note.hide()
            errors = result.get("errors") if isinstance(result, dict) else None
            if message or errors:
                self._show_message(self.text("facets.failed", message=message or str(errors[0])))
                self._keep_message_once = True
            if not self._for_you:
                self.search(keep=True)
            self._prepare_for_you()  # #20: the classified games are compared too

        if self._runner.start("classify", guarded(lambda: catalog.classify(progress=progress, cancel=cancel)),
                              finished, lambda message: finished(None, message)):
            self._classifying = True
            return True
        return False

    def classifying(self) -> bool:
        return self._classifying

    def _watch_classify(self) -> None:
        """Show the progress of a classification this panel did not start (the update check's refresh runs one
        in its own CatalogService) on the same line, and read the games again when it ends."""
        if self._closing or self._classifying or not self.isVisible() or not supports(self.catalog, "classify_status"):
            return
        try:
            status = self.catalog.classify_status()
        except Exception:  # noqa: BLE001 - a status read never breaks the panel
            status = None
        if isinstance(status, dict):
            self._foreign_classify = True
            self._on_classify_progress(status)
        elif self._foreign_classify:
            self._foreign_classify = False
            if not self._runner.is_busy("sync"):
                self.sync_bar.hide()
            self.sync_note.hide()
            if not self._for_you:
                self.search(keep=True)
            self._prepare_for_you()

    def _on_classify_progress(self, info: dict) -> None:
        step, done, total = info.get("step"), info.get("done"), info.get("total")
        if step == "done":
            return
        counted = isinstance(done, int) and isinstance(total, int) and total > 0
        if step in ("store", "describe") and counted:
            self.sync_bar.setRange(0, total)
            self.sync_bar.setValue(min(done, total))
            self.sync_note.setText(self.text(f"facets.{step}", done=self.text.number(done),
                                             total=self.text.number(total)))
        else:  # matching locally, or the first page not answered yet
            self.sync_bar.setRange(0, 0)
            self.sync_note.setText(self.text("facets.match"))
        self.sync_bar.show()
        self.sync_note.show()

    # --- installs --------------------------------------------------------------------

    def _on_sync_progress(self, info: object) -> None:
        if not isinstance(info, dict) or self._closing:
            return
        if info.get("phase") == "facets":
            self._on_classify_progress(info)
            return
        done, total = info.get("done"), info.get("total")
        if isinstance(done, int) and isinstance(total, int) and total > 0:
            self.sync_bar.setRange(0, total)
            self.sync_bar.setValue(done)
            self.age_label.setText(self.text("catalog.scanning", done=done, total=total))

    def installs_available(self) -> bool:
        return self.downloads.available()

    def start_install(self, key: str, entry_id: str, *, title: str = "", label: str = "",
                      cover_path: str = "", link_url: str | None = None,
                      update_game_id: str | None = None, download_only: bool = False) -> bool:
        card = self._cards.get(key, {})
        started = self.downloads.start(key, entry_id, title=title or card.get("title", ""),
                                       label=label or card.get("latest_label", ""),
                                       cover_path=cover_path or card.get("cover_path", ""),
                                       link_url=link_url, update_game_id=update_game_id,
                                       download_only=download_only)
        if started:
            self.install_started.emit(title or card.get("title", ""), bool(update_game_id))
        return started

    def start_local(self, path: str, name: str | None = None) -> bool:
        started = self.downloads.start("", "", title=name or "", local_path=path, name=name)
        if started:
            from pathlib import Path

            self.install_started.emit(name or Path(path).stem, False)
        return started

    # --- lifecycle -------------------------------------------------------------------

    def is_busy(self) -> bool:
        return bool(self._runner.active_count or self._art_runner.active_count
                    or self._mark_runner.active_count) or self.downloads.is_busy()

    def cancel_all(self) -> None:
        self._closing = True
        self._classify_watch.stop()
        self._cancel.set()
        self._card_cancel.set()
        self._stop_recommend()
        self._enrich_cancel.set()
        self._art_queue.clear()
        self.downloads.cancel_all()

    def _maybe_idle(self) -> None:
        if not self.is_busy():
            self.idle.emit()

    def close_dialogs(self) -> None:
        for dialog in self.findChildren(QDialog):
            if shiboken6.isValid(dialog):
                dialog.reject()
