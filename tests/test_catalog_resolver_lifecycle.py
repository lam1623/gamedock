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

    def forbidden_start(*args):
        pytest.fail("pre-cancelled operation started a resolver process")

    monkeypatch.setattr(catalog_http, "_start_resolver", forbidden_start)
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


def test_successful_os_resolution_reaps_its_owned_process(monkeypatch):
    processes = []
    real_start = catalog_http._start_resolver

    def observed(host, port):
        process = real_start(host, port)
        processes.append(process)
        return process

    monkeypatch.setattr(catalog_http, "_start_resolver", observed)
    answers = catalog_http._resolve("127.0.0.1", 80, catalog_http.Budget(3.0))
    assert answers and all(isinstance(row[4], tuple) for row in answers)
    assert processes and all(process.poll() is not None for process in processes)


def test_expired_dns_budget_starts_no_process(monkeypatch):
    def forbidden(*args):
        pytest.fail("expired operation started DNS work")

    monkeypatch.setattr(catalog_http, "_start_resolver", forbidden)
    with pytest.raises(catalog_http.TimedOut):
        catalog_http._resolve("owned-dns.test", 80, catalog_http.Budget(-1.0))

