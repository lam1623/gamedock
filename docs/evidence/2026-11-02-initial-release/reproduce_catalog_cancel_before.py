import json, os, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from gamedock import catalog_http
from gamedock.catalog import CatalogService
from gamedock.service import GameService
from gamedock.ui.window import MainWindow

with tempfile.TemporaryDirectory(
    prefix='gamedock-review-slow-', dir=os.environ['TMPDIR']
) as owned:
    root = Path(owned)
    home = root/'home'; home.mkdir()
    run = root/'run'; run.mkdir(mode=0o700)
    os.environ.update(
        HOME=str(home), XDG_DATA_HOME=str(home/'data'),
        XDG_CONFIG_HOME=str(home/'config'), XDG_CACHE_HOME=str(home/'cache'),
        XDG_RUNTIME_DIR=str(run),
    )
    hits, starts, finished = {}, {}, {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            hits[self.path] = hits.get(self.path, 0) + 1
            if self.path == '/robots.txt':
                body = b'User-agent: *\nAllow: /\n'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers(); self.wfile.write(body)
                return
            if self.path not in ('/slow.zip', '/slow-free-download/'):
                self.send_error(404); return
            body = (b'PK' + b'x'*126 if self.path.endswith('.zip') else
                    b'<article><h1>Slow Fixture Free Download</h1>'
                    b'<p>metadata</p></article>')
            self.send_response(200)
            self.send_header('Content-Type',
                             'application/zip' if self.path.endswith('.zip') else 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body[:1]); self.wfile.flush()
            starts[self.path] = time.monotonic()
            try:
                for i in range(1, 65):
                    time.sleep(.05)
                    self.wfile.write(body[i:i+1]); self.wfile.flush()
                self.wfile.write(body[65:]); self.wfile.flush()
            except OSError:
                pass
            finished[self.path] = time.monotonic()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    srvthread = threading.Thread(target=server.serve_forever)
    srvthread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    app = QApplication([]); app.setQuitOnLastWindowClosed(False)
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start(20)

    def until(pred, limit):
        end = time.monotonic() + limit
        while not pred() and time.monotonic() < end:
            app.processEvents(); time.sleep(.005)
        assert pred(), 'finite fixture timeout'

    win = None
    try:
        real = catalog_http._is_public
        with patch.object(catalog_http, '_is_public',
                          lambda ip: ip == '127.0.0.1' or real(ip)):
            data = root/'app'; svc = CatalogService(data)
            svc.allowed_hosts = {'127.0.0.1'}
            svc._save_batch([(base+'/cached-free-download/', ''),
                             (base+'/slow-free-download/', '')])
            entry = svc.search('cached')['items'][0]
            slow = svc.search('slow')['items'][0]
            links = json.dumps([{
                'url': base+'/slow.zip', 'label': 'Controlled slow fixture',
                'host': '127.0.0.1', 'automatic': True,
            }])
            with svc.store.write() as conn:
                conn.execute(
                    'UPDATE entries SET details_loaded=1,title_verified=1,links=? WHERE id=?',
                    (links, entry['id']),
                )
            win = MainWindow(GameService(data))
            win.catalog_service_factory = lambda: svc
            win.show(); win.catalog_nav.click(); panel = win.catalog_panel
            until(lambda: not panel.is_busy() and panel.result_list.count() == 2, 5)
            for r in range(panel.result_list.count()):
                if panel.result_list.item(r).data(256)['id'] == entry['id']:
                    panel.result_list.setCurrentRow(r); break
            assert panel.download_button.isEnabled()
            panel.download_button.click()
            until(lambda: '/slow.zip' in starts, 5)
            for r in range(panel.result_list.count()):
                if panel.result_list.item(r).data(256)['id'] == slow['id']:
                    panel.result_list.setCurrentRow(r); break
            until(lambda: '/slow-free-download/' in starts, 5)
            closed_at = time.monotonic(); win.close()
            assert win.isVisible()
            assert all(op.thread.cancel.is_set() for op in panel._ops.values())
            until(lambda: time.monotonic()-closed_at > 1.5, 2.5)
            print(json.dumps({
                'at_seconds_after_close': round(time.monotonic()-closed_at, 3),
                'window_visible': win.isVisible(), 'catalog_busy': panel.is_busy(),
                'active_kinds': [op.kind for op in panel._ops.values()],
                'download_state': svc.list_jobs()[0]['status'],
                'ui_heartbeat_ticks': len(ticks),
            }))
            assert win.isVisible() and panel.is_busy()
            until(lambda: not win.isVisible(), 6)
            job = svc.list_jobs()[0]
            print(json.dumps({
                'closed_after_seconds': round(time.monotonic()-closed_at, 3),
                'final_download_status': job['status'],
                'partial_files': len(list(svc.root.rglob('*.part'))),
                'server_hits': hits,
            }))
            assert job['status'] == 'cancelled'
            assert not list(svc.root.rglob('*.part'))
    finally:
        if win is not None:
            until(lambda: not win.catalog_panel.is_busy(), 5)
            win.close(); app.processEvents()
        timer.stop()
        server.shutdown(); server.server_close()
        srvthread.join(timeout=3)
        assert not srvthread.is_alive()