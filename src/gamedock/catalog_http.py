"""Public-only HTTP(S) access for the catalog. No Qt imports.

Every request, including each redirect hop, is validated: http/https only, no credentials in the
URL, and the host must resolve to globally routable addresses. The connection is made to the
address that was just validated, so a hostname cannot be re-resolved to a private target between
the check and the connect.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

from .errors import GameDockError

USER_AGENT = "GameDock/0.1 (+local catalog client)"
MAX_REDIRECTS = 5


class HTTPStatusError(GameDockError):
    """The server answered with an HTTP error status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def _is_public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def _public_addresses(host: str, port: int) -> list[tuple]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise GameDockError(f"No se pudo resolver {host}") from exc
    bad = [i for i in infos if not _is_public(i[4][0].split("%")[0])]
    if bad or not infos:
        raise GameDockError(f"Destino no público rechazado: {host}")
    return infos


def check_url(url: str) -> str:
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
    _public_addresses(parts.hostname, port or (443 if parts.scheme == "https" else 80))
    return url


def _safe_connect(address, timeout=None, source_address=None):
    host, port = address
    last: OSError | None = None
    for family, kind, proto, _name, sockaddr in _public_addresses(host, port):
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            sock.close()
            last = exc
    raise last or OSError(f"No se pudo conectar con {host}")


class _HTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _safe_connect


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _safe_connect


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req)


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        check_url(target)  # raises GameDockError for private/loopback/odd-scheme hops
        return super().redirect_request(req, fp, code, msg, headers, target)


_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _HTTPHandler, _HTTPSHandler, _Redirect
)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def open_url(url: str, *, timeout: float = 20.0, headers: dict[str, str] | None = None):
    """Open a validated public URL. The caller must close the response."""
    check_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        return _OPENER.open(request, timeout=timeout)
    except GameDockError:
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


def fetch_bytes(url: str, limit: int, *, timeout: float = 20.0) -> tuple[bytes, str]:
    """Return (body, final_url) for a bounded GET."""
    response = open_url(url, timeout=timeout)
    try:
        return read_limited(response, limit), response.geturl()
    except (OSError, http.client.HTTPException) as exc:
        raise GameDockError(f"No se pudo leer {host_of(url)}: {exc}") from exc
    finally:
        response.close()
