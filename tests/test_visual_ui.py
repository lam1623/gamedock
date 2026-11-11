"""Offscreen tests for the visual shell and library.

Measured, not eyeballed: control bounds at the three target sizes, font floors, complete image
fit, long titles and keyboard navigation. Fakes follow docs/visual-contract.md; nothing touches
the network, real games or user data. The catalog workspace and Descargas are measured in
test_redesign_ui.py and test_workspace_parity.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontInfo, QImage, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QPushButton,
    QWidget,
)
from test_ui import FakeService, make_game

from gamedock.ui import create_window

SIZES = [(1100, 740), (1440, 900), (1920, 1080)]


# --- fixtures --------------------------------------------------------------------------


def write_image(path: Path, width: int, height: int, fill: str, *, edges: bool = False) -> str:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(fill))
    if edges:  # a wide logo: red left edge, blue right edge must both stay visible
        painter = QPainter(image)
        painter.fillRect(0, 0, width // 10, height, QColor("red"))
        painter.fillRect(width - width // 10, 0, width // 10, height, QColor("blue"))
        painter.end()
    assert image.save(str(path))
    return str(path)


def make_window(qtbot, service, size=(1440, 900)):
    win = create_window(service)
    qtbot.addWidget(win)
    win.resize(*size)
    win.show()
    qtbot.waitExposed(win)
    settle_layout()
    return win


def child(parent, cls, name):
    widget = parent.findChild(cls, name)
    assert widget is not None, f"missing {cls.__name__} {name}"
    return widget


def settle_layout() -> None:
    for _ in range(3):
        QApplication.processEvents()


def rect_in(win: QWidget, widget: QWidget) -> QRect:
    top_left = widget.mapTo(win, widget.rect().topLeft())
    return QRect(top_left, widget.size())


def assert_inside_and_apart(win: QWidget, widgets: list[QWidget]) -> None:
    bounds = win.rect()
    rects = []
    for widget in widgets:
        assert widget.isVisible(), widget.objectName()
        rect = rect_in(win, widget)
        assert bounds.contains(rect), f"{widget.objectName()} {rect} outside {bounds}"
        assert rect.width() > 0 and rect.height() > 0
        rects.append((widget.objectName(), rect))
    for index, (name, rect) in enumerate(rects):
        for other, other_rect in rects[index + 1:]:
            assert not rect.intersects(other_rect), f"{name} {rect} overlaps {other} {other_rect}"


def library_service(tmp_path: Path, count: int, **extra) -> FakeService:
    games = [make_game(f"Juego {n:02d}", f"/games/g{n}/Game.exe", **extra) for n in range(count)]
    return FakeService(tmp_path, games)


def fully_visible_cards(listing: QListWidget) -> int:
    viewport = listing.viewport().rect()
    return sum(1 for row in range(listing.count())
               if not listing.item(row).isHidden()
               and viewport.contains(listing.visualItemRect(listing.item(row))))


# --- shell: sidebar, context bar, navigation ------------------------------------------


def test_sidebar_has_three_destinations_with_vector_icons(qtbot, tmp_path):
    win = make_window(qtbot, library_service(tmp_path, 2))
    rail = child(win, QWidget, "sideNav")
    assert 220 <= rail.width() <= 240
    for name in ("libraryNavButton", "catalogNavButton", "downloadsNavButton"):
        nav = child(win, QPushButton, name)
        assert nav.isCheckable() and nav.accessibleName()
        assert not nav.icon().isNull(), name
        assert nav.iconSize().width() >= 16
        assert rail.isAncestorOf(nav)
    for name in ("helpButton", "settingsButton"):
        assert not child(win, QPushButton, name).icon().isNull()
        assert child(win, QPushButton, name).accessibleName()
    # the library opens on its full-bleed hero; other views carry a title bar
    assert not child(win, QWidget, "contextBar").isVisible()
    assert child(win, QWidget, "detailPanel").mapTo(win, child(win, QWidget, "detailPanel").rect().topLeft()).y() == 0


# --- library: hero, cover grid, measured geometry --------------------------------------


def library_names(win) -> list[QWidget]:
    title = win.findChild(QWidget, "heroLogo")
    if title is None or not title.isVisible():
        title = win.findChild(QWidget, "detailName")
    return [title] + [win.findChild(QWidget, n) for n in ("playButton", "prepareButton",
                                                           "moreButton")]


@pytest.mark.parametrize("size", SIZES)
def test_library_controls_fit_without_overlap_at_target_sizes(qtbot, tmp_path, size):
    win = make_window(qtbot, library_service(tmp_path, 12), size)
    listing = child(win, QListWidget, "gameList")
    listing.setCurrentRow(0)
    settle_layout()
    assert_inside_and_apart(win, library_names(win) + [child(win, QLabel, "detailCover")])
    assert_inside_and_apart(win, [win.findChild(QWidget, n) for n in (
        "librarySection", "libraryFilter", "searchInput", "addGameButton")])
    assert_inside_and_apart(win, [win.findChild(QWidget, n) for n in (
        "libraryNavButton", "catalogNavButton", "downloadsNavButton", "helpButton",
        "settingsButton")])
    for chip in ("filterChip_all", "filterChip_installed", "filterChip_updates"):
        widget = child(win, QPushButton, chip)
        assert widget.width() >= widget.sizeHint().width(), f"{chip} clipped"
    hero = child(win, QWidget, "detailPanel")
    play = child(win, QPushButton, "playButton")
    assert hero.isAncestorOf(play)
    assert rect_in(win, play).bottom() <= rect_in(win, hero).bottom()
    # the hero takes about 40 % of the height, clamped
    assert 300 <= hero.height() <= 460
    assert hero.width() == child(win, QWidget, "libraryPage").width(), "hero is full-bleed"
    cover = child(win, QLabel, "detailCover")
    assert cover.height() > cover.width(), "the cover beside the title is a 2:3 portrait"
    assert listing.viewMode() == QListView.ViewMode.IconMode
    assert fully_visible_cards(listing) >= 3
    assert rect_in(win, listing).bottom() <= win.height()


def test_composition_at_1100x740_shows_readable_cards_and_large_art(qtbot, tmp_path):
    win = make_window(qtbot, library_service(tmp_path, 12), (1100, 740))
    listing = child(win, QListWidget, "gameList")
    listing.setCurrentRow(0)
    settle_layout()
    cover = child(win, QLabel, "detailCover")
    assert cover.width() * cover.height() >= 140 * 210
    size = listing.cover_size()
    assert size.width() >= 150 and abs(size.height() - size.width() * 1.5) <= 1
    assert fully_visible_cards(listing) >= 3


def test_cover_cards_are_about_176_by_264_at_1440(qtbot, tmp_path):
    win = make_window(qtbot, library_service(tmp_path, 12), (1440, 900))
    size = child(win, QListWidget, "gameList").cover_size()
    assert 160 <= size.width() <= 196 and abs(size.height() - size.width() * 1.5) <= 1


def test_single_game_library_gets_composed_cards_not_a_vacant_table(qtbot, tmp_path):
    from gamedock.ui.covers import KEY_ROLE, KIND_ROLE

    single = make_window(qtbot, library_service(tmp_path, 1), (1440, 900))
    listing = child(single, QListWidget, "gameList")
    kinds = [(listing.item(r).data(KIND_ROLE), listing.item(r).data(KEY_ROLE))
             for r in range(listing.count())]
    assert kinds[0][0] == "game"
    assert [k for k, _ in kinds[1:]] == ["action", "action"]
    assert fully_visible_cards(listing) == 3
    # Enter on the Añadir juego card opens the add dialog; on Explorar it opens the catalog
    listing.setCurrentRow(1)
    listing.itemActivated.emit(listing.item(1))
    qtbot.waitUntil(lambda: single.findChild(QWidget, "gameDialog") is not None, timeout=2000)
    single.findChild(QWidget, "gameDialog").reject()
    many = make_window(qtbot, library_service(tmp_path / "m", 3), (1440, 900))
    many_list = child(many, QListWidget, "gameList")
    assert all(many_list.item(r).data(KIND_ROLE) == "game" for r in range(many_list.count()))


def test_readable_font_floors(qtbot, tmp_path):
    win = make_window(qtbot, library_service(tmp_path, 3), (1100, 740))
    child(win, QListWidget, "gameList").setCurrentRow(0)
    settle_layout()
    for widget in win.findChildren(QWidget):
        if not widget.isVisible() or not isinstance(widget, (QLabel, QAbstractButton,
                                                             QLineEdit, QComboBox)):
            continue
        if isinstance(widget, QLabel) and not widget.text():
            continue
        px = QFontInfo(widget.font()).pixelSize()
        assert px >= 12, f"{widget.objectName() or type(widget).__name__} {px}px"
    assert QFontInfo(child(win, QLabel, "detailName").font()).pixelSize() >= 26
    assert QFontInfo(child(win, QPushButton, "playButton").font()).pixelSize() >= 14


def test_inter_is_the_interface_font(qtbot, tmp_path):
    win = make_window(qtbot, library_service(tmp_path, 1), (1100, 740))
    assert QFontInfo(child(win, QPushButton, "playButton").font()).family().startswith("Inter")
    assert QFontInfo(child(win, QLabel, "detailName").font()).family().startswith("Inter")


def test_wide_logo_stays_whole_and_covers_fill_their_card(qtbot, tmp_path):
    from gamedock.ui.covers import ART_ROLE

    logo = write_image(tmp_path / "wide.png", 800, 120, "white", edges=True)
    hero = write_image(tmp_path / "hero.png", 1920, 620, "#334455")
    wide_cover = write_image(tmp_path / "cover.png", 320, 440, "#22aa66")
    service = FakeService(tmp_path, [make_game("Wide", "/g/w.exe", cover_path=wide_cover,
                                               hero_path=hero, logo_path=logo)])
    win = make_window(qtbot, service, (1100, 740))
    logo_label = child(win, QLabel, "heroLogo")
    qtbot.waitUntil(lambda: logo_label.isVisible() and logo_label.pixmap() is not None
                    and not logo_label.pixmap().isNull(), timeout=3000)
    image = logo_label.pixmap().toImage()
    middle = image.height() // 2
    row = [image.pixelColor(x, middle) for x in range(image.width())]
    assert QColor("red") in row[: image.width() // 4]
    assert QColor("blue") in row[-image.width() // 4:]
    assert not child(win, QLabel, "detailName").isVisible()  # the logo replaces the title
    item = child(win, QListWidget, "gameList").item(0)
    qtbot.waitUntil(lambda: item.data(ART_ROLE) is not None, timeout=3000)
    art = item.data(ART_ROLE).toImage()
    size = child(win, QListWidget, "gameList").cover_size()
    assert (art.width(), art.height()) == (size.width(), size.height())
    for x, y in ((1, 1), (art.width() - 2, 1), (1, art.height() - 2),
                 (art.width() - 2, art.height() - 2)):
        assert art.pixelColor(x, y) == QColor("#22aa66"), "2:3 cover is cropped, not letterboxed"
    hero_panel = child(win, QWidget, "detailPanel")
    qtbot.waitUntil(lambda: hero_panel.property("heroSource") == hero, timeout=3000)
    assert not child(win, QLabel, "detailCover").isVisible()


def test_a_landscape_cover_becomes_hero_art_never_a_cropped_card(qtbot, tmp_path):
    from gamedock.ui.covers import ART_ROLE

    header = write_image(tmp_path / "header.png", 920, 430, "#aa3355", edges=True)
    service = FakeService(tmp_path, [make_game("Header", "/g/h.exe", cover_path=header)])
    win = make_window(qtbot, service, (1440, 900))
    hero_panel = child(win, QWidget, "detailPanel")
    qtbot.waitUntil(lambda: hero_panel.property("heroSource") == header, timeout=3000)
    qtbot.waitUntil(lambda: not child(win, QLabel, "detailCover").isVisible(), timeout=3000)
    item = child(win, QListWidget, "gameList").item(0)
    settle_layout()
    assert item.data(ART_ROLE) is None  # the card shows the title, not a 2:3 slice of a logo


def test_long_title_never_overlaps_art_or_actions(qtbot, tmp_path):
    name = "Un juego con un titulo larguisimo " * 5
    service = FakeService(tmp_path, [make_game(name.strip(), "/g/l.exe"),
                                     make_game("Corto", "/g/c.exe")])
    for size in SIZES:
        win = make_window(qtbot, service, size)
        listing = child(win, QListWidget, "gameList")
        for row in range(listing.count()):
            if listing.item(row).text().startswith("Un juego"):
                listing.setCurrentRow(row)
        settle_layout()
        title = child(win, QLabel, "detailName")
        assert title.text().startswith("Un juego")
        assert title.accessibleName() == name.strip()
        assert_inside_and_apart(win, [title, child(win, QLabel, "detailCover"),
                                      child(win, QPushButton, "playButton"),
                                      child(win, QPushButton, "prepareButton")])
        assert rect_in(win, title).top() >= rect_in(win, child(win, QWidget, "detailPanel")).top()
        win.close()


def test_keyboard_moves_through_the_grid_and_updates_the_feature(qtbot, tmp_path):
    from PySide6.QtTest import QTest

    win = make_window(qtbot, library_service(tmp_path, 6), (1440, 900))
    listing = child(win, QListWidget, "gameList")
    listing.setFocus()
    listing.setCurrentRow(0)
    first = child(win, QLabel, "detailName").text()
    QTest.keyClick(listing, Qt.Key.Key_Right)
    assert listing.currentRow() == 1
    assert child(win, QLabel, "detailName").text() != first
    QTest.keyClick(listing, Qt.Key.Key_End)
    assert listing.currentRow() == listing.count() - 1
    for name in ("playButton", "prepareButton", "moreButton", "downloadsNavButton"):
        assert child(win, QPushButton, name).focusPolicy() & Qt.FocusPolicy.TabFocus
