"""Public-only HTTP(S) access for the catalog. No Qt imports.

Every request, including each redirect hop, is validated: http/https only, no credentials in the
URL, and the host must resolve to globally routable addresses. The connection is made to the
address that was just validated, so a hostname cannot be re-resolved to a private target between
the check and the connect.

Every request also runs under a :class:`Budget`: one wall-clock deadline and the caller's cancel
Event, shared by name resolution, connect, TLS handshake, redirects, headers and body. Socket
timeouts are only inactivity limits, so a host trickling one byte per second would defeat them;
here no blocking wait lasts longer than ``SLICE`` before the deadline and the Event are checked
again. The transport is still urllib/http.client with certificate and hostname verification.
"""

from __future__ import annotations

import errno
import functools
import http.client
import ipaddress
import json
import os
import selectors
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

from .errors import GameDockError

USER_AGENT = "GameDock/0.1 (+local catalog client)"
MAX_REDIRECTS = 5
METADATA_BUDGET = 30.0  # seconds for one whole metadata request (robots, article, resolver API)
SLICE = 0.2  # longest single blocking wait between two cancellation/deadline checks
ADDRESS_CONNECT_LIMIT = 10.0  # one silent address must not use the whole budget: try the next one
# Host allowlist for Steam store metadata and artwork (steam_store; docs/redesign-contract.md, "Artwork").
STEAM_HOSTS = frozenset({
    "store.steampowered.com",
    "shared.akamai.steamstatic.com",
    "cdn.akamai.steamstatic.com",
    "cdn.cloudflare.steamstatic.com",
    "shared.cloudflare.steamstatic.com",
    "shared.fastly.steamstatic.com",
    "steamcdn-a.akamaihd.net",
})


class HTTPStatusError(GameDockError):
    """The server answered with an HTTP error status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class Cancelled(Exception):
    """The caller's cancel Event was set. Deliberately not a GameDockError."""


class TimedOut(GameDockError):
    """The request's wall-clock budget or its idle limit ran out."""


class Budget:
    """Wall-clock deadline, optional idle limit and cancel Event for one logical request."""

    def __init__(self, seconds: float, cancel: threading.Event | None = None):
        self.cancel = cancel
        self.host = ""
        self.idle: float | None = None
        self.deadline = time.monotonic() + seconds

    def extend(self, seconds: float, *, idle: float | None = None) -> None:
        """Start a new phase (the payload body) with its own budget and idle limit."""
        self.deadline = time.monotonic() + seconds
        self.idle = idle

    def left(self, waiting_since: float | None = None) -> float:
        """Seconds left; raises Cancelled or TimedOut instead of returning a non-positive value.

        The idle limit counts only the current wait for the host (`waiting_since`), never time the
        caller spent writing or reporting what it had already received.
        """
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled
        now = time.monotonic()
        left = self.deadline - now
        if left <= 0:
            raise TimedOut(f"{self.host or 'El servidor'}: tiempo de espera agotado")
        if self.idle is not None and waiting_since is not None:
            idle_left = waiting_since + self.idle - now
            if idle_left <= 0:
                raise TimedOut(f"{self.host or 'El servidor'} dejó de enviar datos")
            left = min(left, idle_left)
        return left

    def wait(self, waiting_since: float | None = None) -> float:
        """The next blocking wait: never longer than SLICE, so cancel is seen promptly."""
        return min(self.left(waiting_since), SLICE)


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


_RESOLVER_CODE = (
    "import json,socket,sys; "
    "print(json.dumps(socket.getaddrinfo(sys.argv[1],int(sys.argv[2]),type=socket.SOCK_STREAM)))"
)


def _start_resolver(host: str, port: int) -> subprocess.Popen:
    """Fresh interpreter: no forked Qt/NSS locks and no shell or untrusted executable path."""
    return subprocess.Popen(
        [sys.executable, "-c", _RESOLVER_CODE, host, str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True,
    )


def _resolve(host: str, port: int, budget: Budget) -> list[tuple]:
    """Own, cancel and reap the blocking OS resolver instead of abandoning a daemon thread."""
    budget.left()  # An already-cancelled/expired operation must start no helper.
    try:
        process = _start_resolver(host, port)
    except OSError as exc:
        raise GameDockError("No se pudo iniciar la consulta DNS") from exc
    try:
        while True:
            try:
                output, _ = process.communicate(timeout=budget.wait())
                break
            except subprocess.TimeoutExpired:
                continue
        budget.left()
        if process.returncode:
            raise GameDockError(f"No se pudo resolver {host}")
        try:
            return [tuple(row[:4]) + (tuple(row[4]),) for row in json.loads(output)]
        except (ValueError, TypeError, IndexError) as exc:
            raise GameDockError("La consulta DNS devolvió una respuesta no válida") from exc
    finally:
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
        try:
            process.communicate(timeout=0.3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=0.5)


def _public_addresses(host: str, port: int, budget: Budget) -> list[tuple]:
    infos = _resolve(host, port, budget)
    bad = [i for i in infos if not _is_public(i[4][0].split("%")[0])]
    if bad or not infos:
        raise GameDockError(f"Destino no público rechazado: {host}")
    return infos


def check_url(url: str, budget: Budget | None = None) -> str:
    """Return the URL if it is a plain public http(s) URL, else raise GameDockError."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise GameDockError("URL no válida") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise GameDockError("Solo se permiten enlaces http o https")
    if parts.username is not None or parts.password is not None:
        raise GameDockError("Enlace con credenciales rechazado")
    if any(c in url for c in ("\r", "\n", "\x00")):
        raise GameDockError("URL no válida")
    _public_addresses(parts.hostname, port or (443 if parts.scheme == "https" else 80),
                      budget or Budget(METADATA_BUDGET))
    return url


def _guarded(sock, call, *args):
    """Run one socket read/handshake in SLICE-long waits until it returns, checking the budget."""
    since = time.monotonic()
    while True:
        sock.settimeout(sock.budget.wait(since))
        try:
            return call(*args)
        except TimeoutError:  # only this slice expired; the operation is safe to repeat
            continue


def _sendall(sock, send, data, flags=0) -> None:
    """Bound each partial write, including TLS retries, by the same cancel/deadline checks."""
    remaining = memoryview(data)
    while remaining:
        count = _guarded(sock, send, remaining[:64 * 1024], flags)
        if count <= 0:
            raise OSError(errno.EPIPE, os.strerror(errno.EPIPE))
        remaining = remaining[count:]


class _GuardedSocket(socket.socket):
    budget: Budget

    def recv_into(self, buffer, nbytes=0, flags=0):
        return _guarded(self, super().recv_into, buffer, nbytes, flags)

    def recv(self, bufsize, flags=0):
        return _guarded(self, super().recv, bufsize, flags)

    def sendall(self, data, flags=0):
        return _sendall(self, super().send, data, flags)


class _GuardedSSLSocket(ssl.SSLSocket):
    budget: Budget

    def recv_into(self, buffer, nbytes=None, flags=0):
        return _guarded(self, super().recv_into, buffer, nbytes, flags)

    def recv(self, buflen=1024, flags=0):
        return _guarded(self, super().recv, buflen, flags)

    def sendall(self, data, flags=0):
        return _sendall(self, super().send, data, flags)


def _connect(sock: socket.socket, sockaddr, budget: Budget) -> None:
    """Non-blocking connect, polled in slices so cancel and the deadline interrupt it.

    One address gets at most ADDRESS_CONNECT_LIMIT; an OSError then lets the caller try the next
    validated address, as a blocking connect timeout would have.
    """
    sock.setblocking(False)
    code = sock.connect_ex(sockaddr)
    if code not in (0, errno.EINPROGRESS, errno.EAGAIN, errno.EWOULDBLOCK):
        raise OSError(code, os.strerror(code))
    if code:
        with selectors.DefaultSelector() as selector:
            selector.register(sock, selectors.EVENT_WRITE)
            give_up = time.monotonic() + ADDRESS_CONNECT_LIMIT
            while not selector.select(budget.wait()):
                if time.monotonic() >= give_up:
                    raise OSError(errno.ETIMEDOUT, os.strerror(errno.ETIMEDOUT))
        code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if code:
            raise OSError(code, os.strerror(code))


def _safe_connect(address, budget: Budget):
    host, port = address
    last: OSError | None = None
    for family, kind, proto, _name, sockaddr in _public_addresses(host, port, budget):
        sock = _GuardedSocket(family, kind, proto)
        sock.budget = budget
        try:
            _connect(sock, sockaddr, budget)
            return sock
        except BaseException as exc:
            sock.close()
            if not isinstance(exc, OSError):
                raise
            last = exc
    raise last or OSError(f"No se pudo conectar con {host}")


@functools.cache
def _tls_context() -> ssl.SSLContext:
    """The default verifying context (CERT_REQUIRED + hostname check) with guarded sockets."""
    context = ssl.create_default_context()
    context.sslsocket_class = _GuardedSSLSocket
    return context


class _HTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, budget: Budget, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = lambda address, *_rest: _safe_connect(address, budget)


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, budget: Budget, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = lambda address, *_rest: _safe_connect(address, budget)

    def connect(self) -> None:
        http.client.HTTPConnection.connect(self)  # validated, pinned, guarded TCP socket
        budget = self.sock.budget
        tls = self._context.wrap_socket(self.sock, server_hostname=self.host, do_handshake_on_connect=False)
        tls.budget = budget
        self.sock = tls
        _guarded(tls, tls.do_handshake)


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(functools.partial(_HTTPConnection, budget=req.budget), req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(functools.partial(_HTTPSConnection, budget=req.budget), req,
                            context=_tls_context())


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()  # urllib would otherwise read the whole hop body into memory before following
        target = urljoin(req.full_url, newurl)
        check_url(target, req.budget)  # raises GameDockError for private/loopback/odd-scheme hops
        new = super().redirect_request(req, fp, code, msg, headers, target)
        if new is not None:
            new.budget = req.budget  # every hop shares the request's one deadline and Event
        return new


_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _HTTPHandler, _HTTPSHandler, _Redirect
)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def open_url(url: str, *, budget: Budget | None = None, headers: dict[str, str] | None = None):
    """Open a validated public URL under `budget`. The caller must close the response.

    Raises Cancelled when the budget's Event is set, GameDockError (TimedOut included) otherwise.
    """
    budget = budget or Budget(METADATA_BUDGET)
    budget.host = budget.host or host_of(url)
    check_url(url, budget)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    request.budget = budget
    try:
        return _OPENER.open(request, timeout=SLICE)
    except (GameDockError, Cancelled):
        raise
    except urllib.error.HTTPError as exc:
        exc.close()
        raise HTTPStatusError(f"{host_of(url)} respondió HTTP {exc.code}", exc.code) from exc
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        raise GameDockError(f"No se pudo leer {host_of(url)}: {reason}") from exc


def read_limited(response, limit: int) -> bytes:
    """Read the whole body but refuse anything larger than `limit` bytes."""
    declared = response.headers.get("Content-Length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise GameDockError("La respuesta supera el tamaño permitido")
    data = response.read(limit + 1)
    if len(data) > limit:
        raise GameDockError("La respuesta supera el tamaño permitido")
    return data


def fetch_bytes(url: str, limit: int, *, cancel: threading.Event | None = None,
                seconds: float | None = None) -> tuple[bytes, str]:
    """Return (body, final_url) for a bounded GET that ends within `seconds` (METADATA_BUDGET)."""
    response = open_url(url, budget=Budget(METADATA_BUDGET if seconds is None else seconds, cancel))
    try:
        return read_limited(response, limit), response.geturl()
    except (OSError, http.client.HTTPException) as exc:
        raise GameDockError(f"No se pudo leer {host_of(url)}: {exc}") from exc
    finally:
        response.close()
