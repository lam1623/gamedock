"""Parent-owned real catalog/HTTP/archive/UI/process/desktop integration checks.

The HTTP content is an explicitly controlled fixture, not a repack-games payload.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.service import GameService
from gamedock.ui import create_window
from gamedock.ui.catalog_strings import CatalogText


def test_accessible_checked_navigation_changes_the_actual_workspace(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    service = GameService(tmp_path / "library")
    window = create_window(service)
    qtbot.addWidget(window)
    window.show()
    assert window.views.currentWidget() is window.pages
    # Qt's native accessibility toggle changes the checked state without emitting clicked.
    window.catalog_nav.toggle()
    assert window.catalog_nav.isChecked()
    assert window.views.currentWidget() is window.catalog_page
    assert window.catalog_panel is not None
    window.library_nav.toggle()
    assert window.views.currentWidget() is window.pages
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


NATIVE_SOURCE = r"""
#include <stdio.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if (argc != 3) return 11;
    FILE *f = fopen(argv[1], "a");
    if (!f) return 12;
    fprintf(f, "%ld\n", (long)getpid());
    fclose(f);
    for (int i=0; i<2000; ++i) {
        if (access(argv[2], F_OK) == 0) return 0;
        usleep(20000);
    }
    return 13;
}
"""


GUI_DRIVER = r"""
import json,sys,traceback
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton
from gamedock import catalog_http, steam_store
from gamedock.catalog import CatalogService
from gamedock.service import GameService
from gamedock.ui import create_window
base, data, receipt, release = sys.argv[1:]


class OfflineSteam:  # no public host in tests: Steam art is simply missing
    def __init__(self, **_kw): pass
    def search(self, *_a, **_k): raise steam_store.SteamUnavailable("offline")
    appdetails = image = image_at = search
    def usable_image_url(self, _url): return False


steam_store.SteamStore = OfflineSteam
original = catalog_http._is_public
catalog_http._is_public = lambda ip: ip == "127.0.0.1" or original(ip)
service = GameService(data)
catalog = CatalogService(data)
catalog.index_url = base + "/sitemap_index.xml"
catalog.allowed_hosts = {"127.0.0.1"}
app = QApplication(["gamedock-integration-fixture"])
window = create_window(service)
window.catalog_service_factory = lambda: catalog
window.show()
state = {"phase": "open", "game": None}

def tick():
    try:
        phase = state["phase"]
        if phase == "open":
            QTest.mouseClick(window.catalog_nav, Qt.MouseButton.LeftButton)
            state["phase"] = "card"
        elif phase == "card":
            panel = window.catalog_panel
            grid = panel.findChild(QListWidget, "catalogGrid") if panel else None
            # skeleton cards show while the first grouped query runs: wait for a real game card
            if grid is not None and grid.count() and grid.item(0).data(Qt.ItemDataRole.UserRole + 21) == "game":
                rect = grid.visualItemRect(grid.item(0))
                QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
                state["phase"] = "install"
        elif phase == "install":
            panel = window.catalog_panel
            button = panel.findChild(QPushButton, "catalogInstallButton")
            if button is not None and button.isVisible() and button.isEnabled():
                if Path(receipt).exists(): raise AssertionError("Downloaded code ran automatically")
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                state["phase"] = "installed"
        elif phase == "installed":
            if Path(receipt).exists(): raise AssertionError("The install pipeline ran the game")
            panel = window.catalog_panel
            rows = [r for r in panel.downloads.rows() if r.property("stage") in ("ready", "failed")]
            if rows:
                if rows[0].property("stage") != "ready":
                    raise AssertionError("install failed: " + panel.downloads._items[rows[0].install_id]["error"])
                games = service.list_games()
                game = games[0]
                state["game"] = game["id"]
                service.update_game(game["id"], {"args": [receipt, release]})
                QTest.mouseClick(window.downloads_nav, Qt.MouseButton.LeftButton)
                state["phase"] = "play"
        elif phase == "play":
            panel = window.catalog_panel
            row = next(r for r in panel.downloads.rows() if r.property("stage") == "ready")
            play = row.findChild(QPushButton, "installPlayButton")
            if service.get_game(state["game"])["status"] == "prepared" and play.isVisible():
                QTest.mouseClick(play, Qt.MouseButton.LeftButton)
                state["phase"] = "close"
        elif phase == "close" and Path(receipt).exists():
            window.close()
            state["phase"] = "closing"
    except Exception:
        traceback.print_exc()
        app.exit(1)
        return
    QTimer.singleShot(20, tick)
QTimer.singleShot(0, tick)
QTimer.singleShot(20000, lambda: app.exit(2))
code = app.exec()
print(json.dumps({"phase":state["phase"],"game_id":state["game"],"exit":code}))
raise SystemExit(code)
"""


def test_controlled_catalog_download_to_real_ui_worker_and_desktop(tmp_path, monkeypatch):
    """Real bytes and processes; no commercial download, fake service or real user state."""
    home = tmp_path / "home"
    config = home / ".config"
    config.mkdir(parents=True)
    (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    real_public = catalog_http._is_public
    monkeypatch.setattr(catalog_http, "_is_public", lambda ip: ip == "127.0.0.1" or real_public(ip))
    source = tmp_path / "fixture.c"
    source.write_text(textwrap.dedent(NATIVE_SOURCE))
    executable = tmp_path / "compiled-fixture"
    subprocess.run(["cc", "-O2", str(source), "-o", str(executable)], check=True, capture_output=True)
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        info = zipfile.ZipInfo("Native Game/native % fixture")
        info.create_system = 3
        info.external_attr = 0o100755 << 16
        archive.writestr(info, executable.read_bytes())
    content = payload.getvalue()
    routes = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *_args):
            pass

        def do_GET(self):
            body, mime = routes.get(self.path, (b"not found", "text/plain"))
            self.send_response(200 if self.path in routes else 404)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{server.server_port}"
    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    routes.update({
        "/robots.txt": (b"User-Agent: *\nAllow: /\n", "text/plain"),
        "/sitemap_index.xml": (f'<sitemapindex xmlns="{ns}"><sitemap><loc>{base}/post-sitemap.xml</loc></sitemap></sitemapindex>'.encode(), "application/xml"),
        "/post-sitemap.xml": (f'<urlset xmlns="{ns}"><url><loc>{base}/native-fixture-free-download/</loc></url></urlset>'.encode(), "application/xml"),
        "/native-fixture-free-download/": (f'<div class="entry-top"><h1>Native pipeline fixture</h1></div><article><a class="gp-download-buttons" href="{base}/native.zip">Controlled ZIP fixture</a></article>'.encode(), "text/html"),
        "/native.zip": (content, "application/zip"),
    })
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    data = tmp_path / "Library with % literal"
    catalog = CatalogService(data)
    catalog.index_url, catalog.allowed_hosts = base + "/sitemap_index.xml", {"127.0.0.1"}
    receipt = tmp_path / "actual-processes.txt"
    release = tmp_path / "release-fixture"
    helper = tmp_path / "drive_actual_ui.py"
    helper.write_text(textwrap.dedent(GUI_DRIVER))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    process = None
    game = None
    service = GameService(data)
    try:
        assert catalog.sync_index()["complete"]
        process = subprocess.Popen([sys.executable, str(helper), base, str(data), str(receipt), str(release)],
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stdout, stderr = process.communicate(timeout=25)
        assert process.returncode == 0, stdout + stderr
        assert receipt.is_file(), stdout + stderr
        jobs = catalog.list_jobs()
        assert len(jobs) == 1 and jobs[0]["status"] in ("ready", "registered"), jobs
        assert jobs[0]["sha256"] == hashlib.sha256(content).hexdigest()
        from gamedock.install_pipeline import InstallService

        installs = InstallService(data, service, catalog).list()
        assert len(installs) == 1 and installs[0]["stage"] == "ready", installs
        assert Path(jobs[0]["archive_path"]).read_bytes() == content
        game = service.list_games()[0]
        # a GameDock-owned install root opts in to writes; it lives under the data dir, never elsewhere
        assert game["platform"] == "linux" and game["installed_by"] == "gamedock"
        assert game["writable_game_dir"] and Path(game["install_dir"]).is_relative_to(data)
        assert service.game_status(game["id"])["status"] == "running"
        # The entire Qt application process has exited, but its detached game is still alive.
        assert process.poll() == 0
        assert len(receipt.read_text().splitlines()) == 1
        result = service.create_desktop(game["id"], desktop=True)
        desktop = next(Path(p) for p in result["paths"] if Path(p).parent.name == "Escritorio")
        subprocess.run(["desktop-file-validate", str(desktop)], check=True, capture_output=True)
        launched = subprocess.run(["gio", "launch", str(desktop)], text=True, capture_output=True, timeout=10)
        assert launched.returncode == 0, launched.stderr
        assert len(receipt.read_text().splitlines()) == 1  # running game was reused, not duplicated
        trust = subprocess.run(["gio", "info", "-a", "metadata::trusted", str(desktop)],
                               text=True, capture_output=True, check=True)
        assert "metadata::trusted: true" in trust.stdout, trust.stdout
        release.write_text("finish")
        deadline = time.monotonic() + 8
        while service.game_status(game["id"])["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.03)
        status = service.game_status(game["id"])
        assert status["status"] == "exited" and status["exit_code"] == 0, status
        proof = {"scope": "Controlled HTTP ZIP -> real native Qt UI (catalog game page, Instalar, Descargas, Jugar) -> install pipeline -> bwrap worker -> trusted desktop, not commercial gameplay",
                 "archive_bytes": len(content), "archive_sha256": jobs[0]["sha256"],
                 "registered_jobs": len(jobs), "fixture_launches": len(receipt.read_text().splitlines()),
                 "ui_process_exit": process.returncode, "game_survived_ui_exit": True,
                 "desktop_trusted": True, "game_exit_code": status["exit_code"]}
        (tmp_path / "parent-catalog-pipeline-proof.json").write_text(json.dumps(proof, indent=2))
    finally:
        release.write_text("finish")
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=5)
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("language,loaded,indexed", [
    ("es", "Ficha consultada", "Solo índice"),
    ("en", "Page loaded", "Index only"),
])
def test_catalog_metadata_labels_do_not_claim_game_verification(language, loaded, indexed):
    text = CatalogText(language)
    assert text("catalog.verified") == loaded
    assert text("catalog.unverified") == indexed
