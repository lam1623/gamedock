"""Parent integration: controlled artwork + real native UI + selected transfer.

All network content is served by this test. No commercial payload or user game is used.
"""
from __future__ import annotations

import hashlib
import io
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.service import GameService
from gamedock.ui import create_window


def _image_bytes() -> bytes:
    image = QImage(320, 180, QImage.Format.Format_RGB32)
    image.fill(QColor('#ff00cc'))
    for x in range(160, 320):
        for y in range(180):
            image.setPixelColor(x, y, QColor('#00ffee'))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    return bytes(buffer.data())


@pytest.fixture
def visual_source(tmp_path, monkeypatch):
    real_public = catalog_http._is_public
    monkeypatch.setattr(catalog_http, '_is_public', lambda ip: ip == '127.0.0.1' or real_public(ip))
    picture = _image_bytes()
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, 'w') as archive:
        info = zipfile.ZipInfo('Game/visual-fixture.exe')
        archive.writestr(info, b'MZ harmless fixture, never executed')
    binary = payload.getvalue()
    routes: dict[str, tuple[bytes, str]] = {}
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append(self.path)
            body, mime = routes.get(self.path, (b'not found', 'text/plain'))
            self.send_response(200 if self.path in routes else 404)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    base = f'http://127.0.0.1:{server.server_port}'
    namespace = 'http://www.sitemaps.org/schemas/sitemap/0.9'
    routes.update({
        '/robots.txt': (b'User-Agent: *\nAllow: /\n', 'text/plain'),
        '/sitemap_index.xml': (f'<sitemapindex xmlns="{namespace}"><sitemap><loc>{base}/post-sitemap.xml</loc></sitemap></sitemapindex>'.encode(), 'application/xml'),
        '/post-sitemap.xml': (f'<urlset xmlns="{namespace}"><url><loc>{base}/visual-fixture/</loc></url></urlset>'.encode(), 'application/xml'),
        '/visual-fixture/': ((f'<html><head><meta property="og:image" content="{base}/cover.png"></head>'
                             f'<body><article><h1>Visual integration fixture</h1>'
                             f'<p>A controlled source image and selected download.</p>'
                             f'<img src="{base}/cover.png" alt="Fixture art">'
                             '<a class="gp-download-buttons" href="https://gofile.io/d/manual-fixture">Manual fixture</a>'
                             f'<a class="gp-download-buttons" href="{base}/game.zip">Direct fixture</a>'
                             '</article></body></html>').encode(), 'text/html'),
        '/cover.png': (picture, 'image/png'),
        '/game.zip': (binary, 'application/zip'),
    })
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    catalog = CatalogService(tmp_path/'library')
    catalog.index_url = base+'/sitemap_index.xml'
    catalog.allowed_hosts = {'127.0.0.1'}
    assert catalog.sync_index()['complete']
    try:
        yield catalog, binary, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class OfflineSteam:
    """No public host in tests: Steam has no match, so the source's own image is the art."""

    def __init__(self, **_kw):
        pass

    def search(self, *_a, **_k):
        from gamedock.steam_store import SteamUnavailable

        raise SteamUnavailable("offline")

    appdetails = image = image_at = search


def _colors(image: QImage) -> list[QColor]:
    return [image.pixelColor(x, y) for x in range(0, image.width(), 4)
            for y in range(0, image.height(), 4)]


def test_source_artwork_is_visible_and_selected_download_stays_inside_app(qtbot, tmp_path, visual_source,
                                                                         monkeypatch):
    from gamedock import steam_store
    from gamedock.ui import images

    catalog, archive, requests = visual_source
    catalog.steam = OfflineSteam()
    monkeypatch.setattr(steam_store, "SteamStore", OfflineSteam)
    library = GameService(tmp_path/'library')
    window = create_window(library)
    window.catalog_service_factory = lambda: catalog
    qtbot.addWidget(window)
    window.resize(1440, 900)
    window.show()
    QTest.mouseClick(window.catalog_nav, Qt.MouseButton.LeftButton)
    panel = window.catalog_panel
    assert panel is not None and panel.objectName() == 'catalogWorkspace'
    qtbot.waitUntil(lambda: panel.grid.count() == 1, timeout=5000)
    key = panel.grid.item(0).data(Qt.ItemDataRole.UserRole + 25)
    QTest.mouseClick(panel.grid.viewport(), Qt.MouseButton.LeftButton,
                     pos=panel.grid.visualItemRect(panel.grid.item(0)).center())
    page = panel.game_page
    assert panel.game_page_shown()
    # the source's own wide image becomes the page's key art: both identifying halves stay whole
    qtbot.waitUntil(lambda: bool(page.hero.property('heroSource')), timeout=10000)
    source = page.hero.property('heroSource')
    assert Path(source).is_file()
    whole = images.decode(source, 320, 180, images.CONTAIN)
    assert whole.pixelColor(10, 90) == QColor('#ff00cc') and whole.pixelColor(310, 90) == QColor('#00ffee')
    hero = page.hero.grab().toImage()
    right = hero.copy(hero.width() // 2, 0, hero.width() // 2, hero.height())
    assert sum(c.red() < 70 and c.blue() > 160 and c.green() > 220 for c in _colors(right)) > 80, \
        'Real source image is not visible in the hero'
    assert requests.count('/game.zip') == 0, 'Browsing art must not download a game'
    # the automatic in-app link is preferred; an explicit manual choice survives a redraw
    qtbot.waitUntil(lambda: page.install.isVisible() and page.install.isEnabled(), timeout=5000)
    assert page.link().get('kind') == 'auto', 'Prefer a compatible in-app link initially'
    manual = next(a for a in page.source_menu.actions() if 'navegador' in a.text())
    manual.trigger()
    selected = page.link()['url']
    assert page.key() != key  # game_details moved the page to its real heading; the UI followed
    page.apply_page(catalog.game_details(page.key()))  # a real details completion redraws the page
    assert page.link()['url'] == selected, 'A redraw reset the explicit link choice'
    assert not page.install.isVisible() and page.open_link.isVisible()
    auto = next(a for a in page.source_menu.actions() if 'navegador' not in a.text())
    auto.trigger()
    # Solo descargar: the archive arrives and the install waits; nothing registers or runs
    QTest.mouseClick(page.download_only, Qt.MouseButton.LeftButton)
    downloads = panel.downloads
    qtbot.waitUntil(lambda: bool(downloads.rows()) and not downloads.is_busy()
                    and downloads.rows()[0].property('stage') == 'waiting', timeout=10000)
    job = catalog.list_jobs()[0]
    assert Path(job['archive_path']).read_bytes() == archive
    assert job['sha256'] == hashlib.sha256(archive).hexdigest()
    assert requests.count('/game.zip') == 1
    assert not library.list_games(), 'A download must not register or execute automatically'
    navigation = window.findChild(QPushButton, 'downloadsNavButton')
    assert navigation is not None and navigation.isVisible()
    QTest.mouseClick(navigation, Qt.MouseButton.LeftButton)
    row = downloads.rows()[0]
    proceed = row.findChild(QPushButton, 'installContinueButton')

    def step_to(stage: str) -> None:
        """One click per stage until the record waits before ``stage``."""
        for _ in range(8):
            record = downloads._items[row.install_id]
            if record.get('next_stage') == stage and not downloads.is_busy():
                return
            qtbot.waitUntil(lambda: proceed.isVisible() and not downloads.is_busy(), timeout=5000)
            if downloads._items[row.install_id].get('next_stage') == stage:
                return
            QTest.mouseClick(proceed, Qt.MouseButton.LeftButton)
            qtbot.waitUntil(lambda: not downloads.is_busy(), timeout=5000)
        raise AssertionError(downloads._items[row.install_id])

    step_to('detecting')
    assert not library.list_games(), 'Extraction must not register or execute automatically'
    step_to('preparing')  # stop before preparing: no Wine/Proton process in tests
    qtbot.waitUntil(lambda: len(library.list_games()) == 1, timeout=5000)
    game = library.list_games()[0]
    assert game['platform'] == 'windows' and game['installed_by'] == 'gamedock'
    assert requests.count('/game.zip') == 1
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
    assert not panel.is_busy()


def test_registered_download_retains_its_source_cover_without_moving_originals(tmp_path, visual_source):
    catalog, _archive, _requests = visual_source
    assert callable(getattr(catalog, 'artwork', None)), 'The source artwork API is not implemented'
    library = GameService(tmp_path/'library')
    original = tmp_path/'original.exe'
    original.write_bytes(b'MZ untouched local original')
    existing = library.add_game({'name': 'Existing local fixture', 'exe': str(original)})
    entry = catalog.search()['items'][0]
    entry = catalog.artwork(entry['id'])
    assert Path(entry['cover_path']).is_file()
    mirror = next(link for link in entry['links'] if link['automatic'])
    job = catalog.download(entry['id'], mirror['url'])
    job = catalog.extract(job['id'])
    registered = catalog.register(job['id'], job['executables'][0], library)
    assert registered['cover_path'] == entry['cover_path'], 'Registration discarded downloaded artwork'
    assert library.get_game(existing['id'])['exe'] == str(original)
    assert original.read_bytes() == b'MZ untouched local original'
    assert len(library.list_games()) == 2
