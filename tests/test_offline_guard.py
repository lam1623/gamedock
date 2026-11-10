"""The suite runs offline: public hosts are refused at once, loopback servers keep working."""
from __future__ import annotations

import socket
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def test_a_public_host_name_is_refused_before_any_lookup():
    with pytest.raises(socket.gaierror, match="network blocked in tests"):
        socket.getaddrinfo("store.steampowered.com", 443)


def test_a_public_address_is_refused_at_once():
    # TEST-NET-1 (RFC 5737): without the guard this waits for the timeout instead
    with pytest.raises(ConnectionRefusedError, match="network blocked in tests"):
        socket.create_connection(("192.0.2.1", 9), timeout=0.5)


def test_the_app_resolver_starts_no_lookup_of_a_public_name():
    # GameDock resolves in a fresh interpreter, which the socket patch cannot reach
    from gamedock import catalog_http
    from gamedock.errors import GameDockError

    with pytest.raises(GameDockError, match="consulta DNS"):
        catalog_http._resolve("store.steampowered.com", 443, catalog_http.Budget(5.0))
    assert catalog_http._resolve("127.0.0.1", 80, catalog_http.Budget(5.0))  # local: real lookup


def test_loopback_servers_still_work():
    class Hello(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server API)
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 (http.server API)
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hello)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        for host in ("127.0.0.1", "localhost"):
            with urllib.request.urlopen(f"http://{host}:{port}/", timeout=5) as response:
                assert response.read() == b"ok"
    finally:
        server.shutdown()
        server.server_close()
