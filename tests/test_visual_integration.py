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


def test_source_artwork_is_visible_and_selected_download_stays_inside_app(qtbot, tmp_path, visual_source):
    catalog, archive, requests = visual_source
    assert callable(getattr(catalog, 'artwork', None)), 'The source artwork API is not implemented'
    library = GameService(tmp_path/'library')
    window = create_window(library)
    window.catalog_service_factory = lambda: catalog
    qtbot.addWidget(window)
    window.resize(1440, 900)
    window.show()
    QTest.mouseClick(window.catalog_nav, Qt.MouseButton.LeftButton)
    panel = window.catalog_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.result_list.count() == 1, timeout=5000)
    panel.result_list.setCurrentRow(0)
    entry_id = catalog.search()['items'][0]['id']
    qtbot.waitUntil(lambda: bool(catalog.get_entry(entry_id).get('cover_path')), timeout=10000)
    qtbot.waitUntil(lambda: not panel.is_busy(), timeout=10000)
    image = window.grab().toImage()
    colors = [image.pixelColor(x, y) for x in range(0, image.width(), 4)
              for y in range(0, image.height(), 4)]
    assert sum(c.red() > 220 and c.blue() > 130 and c.green() < 70 for c in colors) > 80, 'Real source cover is not visible'
    assert sum(c.red() < 70 and c.blue() > 160 and c.green() > 220 for c in colors) > 80, 'Wide image identifying edge was cropped'
    assert requests.count('/game.zip') == 0, 'Browsing art must not download a game'
    qtbot.waitUntil(panel.download_button.isEnabled, timeout=5000)
    assert panel.mirror_combo.currentData()['automatic'], 'Prefer a compatible in-app mirror initially'
    manual_index = next(index for index in range(panel.mirror_combo.count())
                        if not panel.mirror_combo.itemData(index)['automatic'])
    panel.mirror_combo.setCurrentIndex(manual_index)
    selected_url = panel.mirror_combo.currentData()['url']
    # A real artwork/details completion redraws this same selected entry.
    panel._show_entry(catalog.get_entry(entry_id))
    assert panel.mirror_combo.currentData()['url'] == selected_url, 'Artwork reset explicit mirror choice'
    assert not panel.download_button.isEnabled() and panel.open_link_button.isEnabled()
    automatic_index = next(index for index in range(panel.mirror_combo.count())
                           if panel.mirror_combo.itemData(index)['automatic'])
    panel.mirror_combo.setCurrentIndex(automatic_index)
    QTest.mouseClick(panel.download_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: bool(catalog.list_jobs()) and catalog.list_jobs()[0]['status'] == 'downloaded', timeout=10000)
    job = catalog.list_jobs()[0]
    assert Path(job['archive_path']).read_bytes() == archive
    assert job['sha256'] == hashlib.sha256(archive).hexdigest()
    assert requests.count('/game.zip') == 1
    assert not library.list_games(), 'A download must not register or execute automatically'
    navigation = window.findChild(QPushButton, 'downloadsNavButton')
    assert navigation is not None and navigation.isVisible()
    QTest.mouseClick(navigation, Qt.MouseButton.LeftButton)
    panel.job_list.setCurrentRow(0)
    qtbot.waitUntil(lambda: panel.extract_button.isVisible() and panel.extract_button.isEnabled(), timeout=5000)
    QTest.mouseClick(panel.extract_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: catalog.get_job(job['id'])['status'] == 'ready', timeout=5000)
    assert not library.list_games(), 'Extraction must not register or execute automatically'
    qtbot.waitUntil(lambda: panel.register_button.isVisible() and panel.register_button.isEnabled(), timeout=5000)
    QTest.mouseClick(panel.register_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: len(library.list_games()) == 1, timeout=5000)
    qtbot.waitUntil(lambda: window.views.currentWidget() is window.pages, timeout=5000)
    assert catalog.get_job(job['id'])['status'] == 'registered'
    assert library.list_games()[0]['platform'] == 'windows'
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
