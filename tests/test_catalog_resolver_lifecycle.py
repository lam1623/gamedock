"""Cancellation must leave no unowned resolver work, even before lookup starts."""
from __future__ import annotations

import socket
import threading

import pytest

from gamedock import catalog_http


def test_precancelled_dns_does_not_start_any_lookup(monkeypatch):
    started, release = threading.Event(), threading.Event()

    def held_lookup(*args, **kwargs):
        started.set()
        release.wait(4.0)
        raise socket.gaierror(socket.EAI_NONAME, "owned fixture")

    monkeypatch.setattr(socket, "getaddrinfo", held_lookup)
    cancel = threading.Event()
    cancel.set()
    existing = set(threading.enumerate())
    try:
        with pytest.raises(catalog_http.Cancelled):
            catalog_http._resolve("owned-dns.test", 80, catalog_http.Budget(1.0, cancel))
        assert not started.wait(0.2), "pre-cancelled DNS still started unowned resolver work"
    finally:
        release.set()
        for thread in set(threading.enumerate()) - existing:
            if thread.name.startswith("gamedock-resolve"):
                thread.join(4.0)
