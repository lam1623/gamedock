"""Offscreen tests for the visual library, catalog artwork and the Descargas destination.

Measured, not eyeballed: control bounds at the three target sizes, font floors, complete image
fit, long titles, keyboard navigation, artwork batching/staleness and prompt shutdown. Fakes
follow docs/visual-contract.md; nothing touches the network, real games or user data.
"""

from __future__ import annotations

import threading
import time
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
from test_catalog_ui import (
    ENTRIES,
    FakeCatalog,
    FakeError,
    FakeLibrary,
    child,
    click,
    make_entry,
    make_job,
    own,
    result_list,
    select_row,
)
from test_ui import FakeService, make_game

from gamedock.ui import catalog as catalog_module
from gamedock.ui import create_window
from gamedock.ui.catalog import CatalogPanel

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


class ArtCatalog(FakeCatalog):
    """FakeCatalog plus the frozen additive ``artwork`` API from visual-contract.md."""

    def __init__(self, entries: list[dict], image_dir: Path, **kwargs) -> None:
        super().__init__(entries, **kwargs)
        self.image_dir = image_dir
        self.art_calls: list[tuple[str, bool, bool]] = []
        self.art_gates: dict[str, threading.Event] = {}
        self.art_gate_all: threading.Event | None = None
        self.art_fail: set[str] = set()
        self.art_cancelled: list[str] = []
        self._lock = threading.Lock()
        self.in_flight = 0
        self.max_in_flight = 0
        self.covers: dict[str, str] = {}
        for index, entry in enumerate(entries):
            shade = QColor.fromHsv((index * 37) % 360, 160, 200).name()
            self.covers[entry["id"]] = write_image(image_dir / f"cover-{index}.png", 460, 215,
                                                   shade)
        self.shots = [write_image(image_dir / f"shot-{n}.png", 320, 180, color)
                      for n, color in enumerate(("#446688", "#668844", "#884466"))]

    def release_all(self) -> None:
        super().release_all()
        for gate in (*self.art_gates.values(), self.art_gate_all):
            if gate is not None:
                gate.set()

    def artwork(self, entry_id: str, *, screenshots: bool = False, cancel=None) -> dict:
        with self._lock:
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            self.art_calls.append((entry_id, screenshots,
                                   threading.current_thread() is threading.main_thread()))
            gates = [g for g in (self.art_gates.get(entry_id), self.art_gate_all) if g]
            for gate in gates:
                while not gate.is_set() and not (cancel and cancel.is_set()):
                    time.sleep(0.005)
            if cancel is not None and cancel.is_set():
                self.art_cancelled.append(entry_id)
                raise FakeError("cancelado")
            if entry_id in self.art_fail:
                raise FakeError("imagen rota")
            entry = dict(self.entries[entry_id])
            entry.setdefault("description", "")
            entry["description"] = "Resumen corto de la ficha."
            entry["cover_path"] = self.covers[entry_id]
            entry["screenshot_paths"] = list(self.shots) if screenshots else []
            return entry
        finally:
            with self._lock:
                self.in_flight -= 1


def many_entries(count: int) -> list[dict]:
    return [make_entry(f"juego-{n:03d}-free-download") for n in range(count)]


@pytest.fixture
def library(tmp_path: Path) -> FakeLibrary:
    lib = FakeLibrary(tmp_path)
    lib.add_game({"name": "Satisfactory", "exe": "/games/Satisfactory/Factory.exe"})
    return lib


def make_window(qtbot, service, size=(1440, 900), catalog=None):
    win = create_window(service)
    if catalog is not None:
        win.catalog_service_factory = lambda: catalog
        own(qtbot, win, catalog)
    else:
        qtbot.addWidget(win)
    win.resize(*size)
    win.show()
    qtbot.waitExposed(win)
    settle_layout()
    return win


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


def test_downloads_destination_shows_the_same_catalog_panel(qtbot, tmp_path, library):
    catalog = FakeCatalog([dict(e) for e in ENTRIES])
    win = make_window(qtbot, library, catalog=catalog)
    click(qtbot, child(win, QPushButton, "downloadsNavButton"))
    qtbot.waitUntil(lambda: win.findChild(QWidget, "catalogPanel") is not None, timeout=3000)
    panel = win.findChild(QWidget, "catalogPanel")
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(jobs.isVisible, timeout=3000)
    assert child(win, QPushButton, "downloadsNavButton").isChecked()
    assert child(win, QLabel, "viewTitle").text() == "Descargas"
    assert not child(panel, QLineEdit, "catalogSearchInput").isVisible()
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    assert child(panel, QLineEdit, "catalogSearchInput").isVisible()
    assert win.findChildren(QWidget, "catalogPanel") == [panel]
    # Native accessibility toggles checked state without a click.
    child(win, QPushButton, "downloadsNavButton").setChecked(True)
    assert jobs.isVisible()
    child(win, QPushButton, "libraryNavButton").setChecked(True)
    assert child(win, QListWidget, "gameList").isVisible()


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


# --- catalog: cards, artwork, gallery --------------------------------------------------


@pytest.fixture
def art_catalog(tmp_path: Path) -> ArtCatalog:
    folder = tmp_path / "art"
    folder.mkdir()
    return ArtCatalog([dict(e) for e in ENTRIES], folder, indexed=81234)


def art_panel(qtbot, catalog, library, size=(1100, 700)) -> CatalogPanel:
    widget = CatalogPanel(catalog, library)
    own(qtbot, widget, catalog)
    widget.resize(*size)
    widget.show()
    qtbot.waitUntil(lambda: result_list(widget).count() > 0, timeout=3000)
    return widget


def test_no_artwork_before_catalog_opens(qtbot, tmp_path, library, art_catalog):
    built = []

    def factory():
        built.append(1)
        return art_catalog

    win = create_window(library)
    win.catalog_service_factory = factory
    own(qtbot, win, art_catalog)
    win.show()
    qtbot.wait(100)
    assert built == [] and art_catalog.art_calls == []


def visible_ids(listing: QListWidget) -> set[str]:
    view = listing.viewport().rect()
    return {listing.item(r).data(catalog_module.ROW_ROLE)["id"] for r in range(listing.count())
            if listing.visualItemRect(listing.item(r)).intersects(view)}


def settle_art(qtbot, panel: CatalogPanel, catalog: ArtCatalog) -> None:
    """Wait until image work is idle and stays idle (batches are chosen after a short delay)."""
    last = -1
    while len(catalog.art_calls) != last:
        last = len(catalog.art_calls)
        qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
        qtbot.wait(catalog_module.ART_DELAY_MS * 3)


def test_visible_cards_get_cover_art_in_bounded_batches(qtbot, tmp_path, library):
    folder = tmp_path / "art"
    folder.mkdir()
    catalog = ArtCatalog(many_entries(40), folder, indexed=40)
    panel = art_panel(qtbot, catalog, library)
    listing = result_list(panel)
    assert listing.viewMode() == QListView.ViewMode.IconMode
    qtbot.waitUntil(lambda: len(catalog.art_calls) > 0, timeout=3000)
    settle_art(qtbot, panel, catalog)
    on_screen = visible_ids(listing)
    first = {call[0] for call in catalog.art_calls}
    assert first and first <= on_screen  # only cards the reader can see
    assert catalog_module.ART_BATCH == 8 and catalog_module.ART_PARALLEL == 2
    assert 0 < panel.art_peak <= 8
    assert catalog.max_in_flight <= 2
    assert not any(call[2] for call in catalog.art_calls)  # never on the GUI thread
    from gamedock.ui import cards

    loaded = {listing.item(r).data(catalog_module.ROW_ROLE)["id"]
              for r in range(listing.count()) if listing.item(r).data(cards.SOURCE_ROLE)}
    assert loaded == first
    # Scrolling schedules only the newly visible cards; it is not a crawler.
    listing.scrollToBottom()
    qtbot.waitUntil(lambda: len({c[0] for c in catalog.art_calls}) > len(first), timeout=3000)
    settle_art(qtbot, panel, catalog)
    later = {call[0] for call in catalog.art_calls} - first
    assert later <= visible_ids(listing)
    seen = len(catalog.art_calls)
    qtbot.wait(400)
    assert len(catalog.art_calls) == seen
    assert len({c[0] for c in catalog.art_calls}) < 40
    assert panel.art_peak <= 8 and catalog.max_in_flight <= 2


def test_selected_entry_shows_cover_gallery_and_description(qtbot, library, art_catalog):
    panel = art_panel(qtbot, art_catalog, library, (1440, 860))
    select_row(result_list(panel), "Pentacore")
    cover = child(panel, QLabel, "catalogCover")
    entry_id = "pentacore-free-download-vi1"
    qtbot.waitUntil(lambda: cover.property("coverSource") == art_catalog.covers[entry_id],
                    timeout=3000)
    shots = [child(panel, QLabel, f"catalogShot{n}") for n in range(3)]
    qtbot.waitUntil(lambda: all(s.isVisible() and s.property("imageSource") for s in shots),
                    timeout=3000)
    assert (entry_id, True, False) in art_catalog.art_calls
    assert "Resumen corto" in child(panel, QLabel, "catalogDescription").text()
    assert cover.width() > cover.height()


def test_selected_image_failure_keeps_mirrors_and_download(qtbot, library, art_catalog):
    art_catalog.art_fail.add("pentacore-free-download-vi1")
    panel = art_panel(qtbot, art_catalog, library)
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    qtbot.waitUntil(lambda: any(c[0] == "pentacore-free-download-vi1" and c[1]
                                for c in art_catalog.art_calls), timeout=3000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    mirrors.setCurrentIndex(0)
    download = child(panel, QPushButton, "catalogDownloadButton")
    cover = child(panel, QLabel, "catalogCover")
    assert mirrors.isVisible() and download.isVisible() and download.isEnabled()
    assert cover.isVisible() and cover.property("coverSource") == ""
    assert not cover.pixmap().isNull()  # an intentional placeholder, not a hole
    assert "imagen rota" not in child(panel, QLabel, "catalogMessage").text()


def test_stale_gallery_never_replaces_the_current_selection(qtbot, library, art_catalog):
    slow = threading.Event()
    art_catalog.art_gates["pentacore-free-download-vi1"] = slow
    panel = art_panel(qtbot, art_catalog, library)
    listing = result_list(panel)
    select_row(listing, "Pentacore")
    qtbot.waitUntil(lambda: any(c[0] == "pentacore-free-download-vi1" and c[1]
                                for c in art_catalog.art_calls), timeout=3000)
    select_row(listing, "Azure")
    cover = child(panel, QLabel, "catalogCover")
    azure = "azure-striker-gunvolt-free-download-vi1"
    qtbot.waitUntil(lambda: cover.property("coverSource") == art_catalog.covers[azure],
                    timeout=3000)
    slow.set()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=3000)
    assert cover.property("coverSource") == art_catalog.covers[azure]
    assert child(panel, QLabel, "catalogTitleLabel").text() == "Azure Striker Gunvolt"


def test_new_search_drops_stale_card_art(qtbot, library, art_catalog):
    gate = threading.Event()
    art_catalog.art_gate_all = gate
    panel = art_panel(qtbot, art_catalog, library)
    qtbot.waitUntil(lambda: art_catalog.in_flight > 0, timeout=3000)
    search = child(panel, QLineEdit, "catalogSearchInput")
    search.setText("orange")
    listing = result_list(panel)
    qtbot.waitUntil(lambda: listing.count() == 1, timeout=3000)
    gate.set()
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=5000)
    from gamedock.ui import cards

    item = listing.item(0)
    assert item.text().startswith("100 Percent Orange Juice")
    source = item.data(cards.SOURCE_ROLE) or ""
    assert source in ("", art_catalog.covers["100-percent-orange-juice-free-download"])


def test_old_catalog_without_artwork_keeps_placeholders(qtbot, library):
    catalog = FakeCatalog([dict(e) for e in ENTRIES])
    assert not hasattr(catalog, "artwork")
    panel = art_panel(qtbot, catalog, library)
    from gamedock.ui import cards

    listing = result_list(panel)
    item = listing.item(0)
    assert not item.data(cards.ART_ROLE).isNull()
    assert item.data(cards.SOURCE_ROLE) in (None, "")
    select_row(listing, "Pentacore")
    assert child(panel, QLabel, "catalogCover").pixmap() is not None


@pytest.mark.parametrize("size", SIZES)
def test_catalog_controls_fit_at_target_sizes(qtbot, library, art_catalog, size):
    win = make_window(qtbot, library, size, catalog=art_catalog)
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    qtbot.waitUntil(lambda: win.findChild(QWidget, "catalogPanel") is not None, timeout=3000)
    panel = win.findChild(QWidget, "catalogPanel")
    qtbot.waitUntil(lambda: result_list(panel).count() > 0, timeout=3000)
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    settle_layout()
    assert_inside_and_apart(win, [win.findChild(QWidget, n) for n in (
        "catalogCover", "catalogTitleLabel", "catalogMirrorCombo", "catalogDownloadButton",
        "catalogOpenLinkButton")])
    assert_inside_and_apart(win, [win.findChild(QWidget, n) for n in (
        "catalogSearchInput", "catalogScanButton")])
    assert fully_visible_cards(result_list(panel)) >= 3


# --- downloads destination -------------------------------------------------------------


def jobs_fixture(catalog: FakeCatalog) -> None:
    entry = catalog.entries["pentacore-free-download-vi1"]
    catalog.jobs = [
        make_job(entry, "https://pixeldrain.com/u/a", status="downloaded", bytes_done=2048,
                 bytes_total=2048, archive_path="/owned/a.zip"),
        make_job(entry, "https://pixeldrain.com/u/b", status="cancelled", bytes_done=512,
                 bytes_total=2048),
        make_job(entry, "https://pixeldrain.com/u/c", status="failed", error="503 del host",
                 bytes_done=0, bytes_total=None, archive_path="/owned/c.zip"),
    ]


def test_downloads_page_shows_state_bytes_and_progress(qtbot, library, art_catalog):
    jobs_fixture(art_catalog)
    panel = art_panel(qtbot, art_catalog, library, (1100, 700))
    panel.show_downloads()
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 3, timeout=3000)
    assert jobs.isVisible()
    texts = [jobs.item(r).text() for r in range(3)]
    assert "Descargado" in texts[0] and "2,0 KB" in texts[0]
    assert "Cancelado" in texts[1] and "512 B" in texts[1]
    assert "Error" in texts[2] and "503 del host" in texts[2]
    fractions = [jobs.item(r).data(catalog_module.JOB_FRACTION_ROLE) for r in range(3)]
    assert fractions[0] == pytest.approx(1.0) and fractions[1] == pytest.approx(0.25)
    assert [jobs.item(r).data(catalog_module.JOB_STATE_ROLE) for r in range(3)] == [
        "downloaded", "cancelled", "failed"]
    jobs.setCurrentRow(2)
    assert child(panel, QPushButton, "downloadExtractButton").isEnabled()  # retry extraction
    for name in ("downloadCancelButton", "downloadExtractButton", "downloadRegisterButton"):
        assert child(panel, QPushButton, name).isVisible()


def test_active_download_is_unmistakable_from_the_catalog(qtbot, library, art_catalog):
    art_catalog.download_gate = threading.Event()
    win = make_window(qtbot, library, (1100, 740), catalog=art_catalog)
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    qtbot.waitUntil(lambda: win.findChild(QWidget, "catalogPanel") is not None, timeout=3000)
    panel = win.findChild(QWidget, "catalogPanel")
    qtbot.waitUntil(lambda: result_list(panel).count() > 0, timeout=3000)
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    mirrors.setCurrentIndex(0)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    bar = child(panel, QWidget, "downloadsBar")
    qtbot.waitUntil(lambda: bar.isVisible() and "512 B" in child(
        panel, QLabel, "downloadsBarLabel").text(), timeout=3000)
    badge = child(win, QLabel, "downloadsBadge")
    assert badge.isVisible() and badge.text() == "1"
    click(qtbot, child(panel, QPushButton, "catalogShowDownloadsButton"))
    assert child(win, QPushButton, "downloadsNavButton").isChecked()
    jobs = child(panel, QListWidget, "downloadJobList")
    assert jobs.isVisible() and jobs.count() == 1
    jobs.setCurrentRow(0)
    click(qtbot, child(panel, QPushButton, "downloadCancelButton"))
    qtbot.waitUntil(lambda: "Cancelado" in jobs.item(0).text(), timeout=3000)
    qtbot.waitUntil(lambda: not badge.isVisible(), timeout=3000)


@pytest.mark.parametrize("size", SIZES)
def test_downloads_controls_fit_at_target_sizes(qtbot, library, art_catalog, size):
    jobs_fixture(art_catalog)
    win = make_window(qtbot, library, size, catalog=art_catalog)
    click(qtbot, child(win, QPushButton, "downloadsNavButton"))
    qtbot.waitUntil(lambda: win.findChild(QWidget, "catalogPanel") is not None, timeout=3000)
    panel = win.findChild(QWidget, "catalogPanel")
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 3, timeout=3000)
    jobs.setCurrentRow(0)
    settle_layout()
    assert_inside_and_apart(win, [jobs, child(panel, QPushButton, "downloadCancelButton"),
                                  child(panel, QPushButton, "downloadExtractButton"),
                                  child(panel, QPushButton, "downloadRegisterButton")])


def test_photo_work_never_blocks_cancel_or_extraction_retry(qtbot, library, art_catalog):
    jobs_fixture(art_catalog)
    art_catalog.art_gate_all = threading.Event()  # images never finish on their own
    art_catalog.download_gate = threading.Event()
    panel = art_panel(qtbot, art_catalog, library)
    qtbot.waitUntil(lambda: art_catalog.in_flight > 0, timeout=3000)
    select_row(result_list(panel), "Pentacore")
    mirrors = child(panel, QComboBox, "catalogMirrorCombo")
    qtbot.waitUntil(lambda: mirrors.count() == 2, timeout=3000)
    mirrors.setCurrentIndex(0)
    click(qtbot, child(panel, QPushButton, "catalogDownloadButton"))
    panel.show_downloads()
    jobs = child(panel, QListWidget, "downloadJobList")
    qtbot.waitUntil(lambda: jobs.count() == 4 and "512 B" in jobs.item(0).text(), timeout=3000)
    jobs.setCurrentRow(3)  # the failed extraction with a kept archive
    assert child(panel, QPushButton, "downloadExtractButton").isEnabled()
    jobs.setCurrentRow(0)
    click(qtbot, child(panel, QPushButton, "downloadCancelButton"))
    qtbot.waitUntil(lambda: "Cancelado" in jobs.item(0).text(), timeout=3000)
    assert art_catalog.in_flight > 0  # photos still pending, transfer already settled


# --- shutdown --------------------------------------------------------------------------


def test_close_is_prompt_while_artwork_is_in_flight(qtbot, library, art_catalog):
    art_catalog.art_gate_all = threading.Event()  # only cancellation ends image work
    win = make_window(qtbot, library, (1100, 740), catalog=art_catalog)
    click(qtbot, child(win, QPushButton, "catalogNavButton"))
    qtbot.waitUntil(lambda: art_catalog.in_flight > 0, timeout=3000)
    panel = win.findChild(QWidget, "catalogPanel")
    select_row(result_list(panel), "Pentacore")
    started = time.monotonic()
    win.close()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=3000)
    assert time.monotonic() - started < 2.0
    assert art_catalog.art_cancelled
    assert not panel.is_busy()
