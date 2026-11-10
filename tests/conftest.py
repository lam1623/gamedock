"""Suite-wide guard: the tests never reach the network beyond this machine.

Name lookups and TCP/UDP connections to anything but loopback fail at once (``socket.gaierror``,
``ConnectionRefusedError``), which the app handles like being offline. A test that needs a server
starts one on 127.0.0.1. Unix sockets (D-Bus, X11) are untouched. Blocked attempts are listed at
the end of the run, by test, so a test that reaches for a public host is visible.
"""
from __future__ import annotations

import errno
import ipaddress
import socket
from collections import Counter

_LOCAL_NAMES = {"", "localhost", "localhost.localdomain", socket.gethostname().lower()}
_REAL_GETADDRINFO = socket.getaddrinfo
_REAL_CONNECT = socket.socket.connect
_REAL_CONNECT_EX = socket.socket.connect_ex
_blocked: Counter[tuple[str, str]] = Counter()
_current = {"test": "(collection)"}


def _is_local(host: object) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    name = str(host).strip("[]").lower()
    if name in _LOCAL_NAMES:
        return True
    try:
        address = ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def _refuse(host: object) -> str:
    _blocked[(_current["test"], str(host))] += 1
    return f"network blocked in tests: {host}"


def _is_address(host: object) -> bool:
    try:
        ipaddress.ip_address(str(host).strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    return True


def _getaddrinfo(host, *args, **kwargs):
    # a numeric address needs no lookup: let it through, ``connect`` refuses it if it is remote
    if not _is_local(host) and not _is_address(host):
        raise socket.gaierror(socket.EAI_NONAME, _refuse(host))
    return _REAL_GETADDRINFO(host, *args, **kwargs)


def _remote_host(sock: socket.socket, address: object) -> object:
    if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
        return None
    return None if _is_local(address[0]) else address[0]


def _connect(self, address):
    host = _remote_host(self, address)
    if host is not None:
        raise ConnectionRefusedError(errno.ECONNREFUSED, _refuse(host))
    return _REAL_CONNECT(self, address)


def _connect_ex(self, address):
    host = _remote_host(self, address)
    if host is not None:
        _refuse(host)
        return errno.ECONNREFUSED
    return _REAL_CONNECT_EX(self, address)


def _guard_app_resolver() -> None:
    """GameDock resolves names in a fresh interpreter (``catalog_http._start_resolver``), out of
    reach of the socket patch: refuse there too a real lookup of a name that is not local. A test
    that swaps ``_RESOLVER_CODE`` for a fake (a sleeping child) runs no lookup and is let through."""
    try:
        from gamedock import catalog_http
    except ImportError:
        return
    real_start, real_code = catalog_http._start_resolver, catalog_http._RESOLVER_CODE

    def start_resolver(host, port):
        if catalog_http._RESOLVER_CODE == real_code and not _is_local(host) and not _is_address(host):
            raise OSError(errno.ECONNREFUSED, _refuse(host))
        return real_start(host, port)

    _restore.append((catalog_http, "_start_resolver", real_start))
    catalog_http._start_resolver = start_resolver


_restore: list[tuple[object, str, object]] = []


def pytest_configure(config):
    socket.getaddrinfo = _getaddrinfo
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    _guard_app_resolver()


def pytest_unconfigure(config):
    socket.getaddrinfo = _REAL_GETADDRINFO
    socket.socket.connect = _REAL_CONNECT
    socket.socket.connect_ex = _REAL_CONNECT_EX
    while _restore:
        owner, name, value = _restore.pop()
        setattr(owner, name, value)


def pytest_runtest_setup(item):
    _current["test"] = item.nodeid


def pytest_terminal_summary(terminalreporter):
    if not _blocked:
        return
    terminalreporter.section("network blocked (offline guard)")
    for (test, host), count in sorted(_blocked.items()):
        terminalreporter.write_line(f"{count:4d}  {host}  {test}")
