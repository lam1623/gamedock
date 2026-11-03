"""Mirror resolution and the streamed transfer of ONE selected payload. No Qt imports.

Supported automatically: public direct binary links, Pixeldrain's documented public file API and
MediaFire's real downloadButton. Every other host is a manual link; nothing here bypasses logins,
captchas, countdowns or any other gate.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup

from . import catalog_http
from .catalog_http import Cancelled, host_of
from .errors import GameDockError

CHUNK = 64 * 1024
MIN_FREE_MARGIN = 64 * 1024 * 1024
MAX_NAME = 120
MAX_PAGE_BYTES = 2 * 1024 * 1024
PIXELDRAIN_API = "https://pixeldrain.com/api/file"
MEDIAFIRE_HOSTS = {"mediafire.com"}
_HTML_START = (b"<!doctype", b"<html", b"<head", b"<body", b"<?xml")

# Wall-clock bounds for one payload. Name resolution, connect, TLS, redirects and the response
# headers share HEADER_BUDGET; the body then gets an explicit long budget of its own, and a host
# that sends nothing for IDLE_LIMIT seconds is treated as stalled. Cancel interrupts any phase.
HEADER_BUDGET = 30.0
TRANSFER_BUDGET = 24 * 3600.0
IDLE_LIMIT = 60.0

ARCHIVE_EXTENSIONS = (".zip", ".rar", ".7z", ".iso", ".tar", ".tgz", ".gz", ".xz")

# Hosted download pages seen on the source. They need a browser, a captcha, a login or a countdown,
# so the app shows them as manual links even when the URL ends in .zip or .rar.
MANUAL_HOSTS = frozenset(
    """1cloudfile.com 1fichier.com bowfile.com clicknupload.space cyberfile.me dailyuploads.net
    datanodes.to ddownload.com doodrive.com drop.download dropgalaxy.vip easyupload.io fastupload.io
    fikper.com files.dp.ua gofile.io hexload.com hitfile.net katfile.com krakenfiles.com mega.nz
    mega.io megaup.net mirrorace.org mixdrop.is multiup.io nitroflare.com qiwi.gg rapidgator.net
    send.cm transfert.free.fr turbobit.net uploadever.in uploadfile.pl uploadnow.io userscloud.com
    usersdrive.com filecad.com swisstransfer.com drive.google.com mediafire.com pixeldrain.com
    dropbox.com""".split()
)

_PIXELDRAIN_PATH = re.compile(r"^/u/([A-Za-z0-9]{4,32})/?$")


def classify(url: str) -> dict:
    """Return {host, kind}: kind is pixeldrain | mediafire | direct | manual."""
    parts = urlsplit(url)
    host = host_of(url)
    bare = host.removeprefix("www.")
    if bare == "pixeldrain.com" and _PIXELDRAIN_PATH.match(parts.path):
        return {"host": host, "kind": "pixeldrain"}
    if _is_mediafire(host) and parts.path.startswith("/file"):
        return {"host": host, "kind": "mediafire"}
    if any(bare == m or bare.endswith("." + m) for m in MANUAL_HOSTS):
        return {"host": host, "kind": "manual"}
    if parts.path.lower().endswith(ARCHIVE_EXTENSIONS):
        return {"host": host, "kind": "direct"}
    return {"host": host, "kind": "manual"}


@dataclass(frozen=True)
class Resolved:
    url: str
    name: str
    size: int | None


def _is_mediafire(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in MEDIAFIRE_HOSTS)


def _valid_name(raw: str) -> str | None:
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "_", name).strip(" .")
    if not name:
        return None
    if len(name) > MAX_NAME:
        stem, dot, ext = name.rpartition(".")
        ext = (dot + ext) if stem and len(ext) < 12 else ""
        name = name[: MAX_NAME - len(ext)] + ext
    return name


def safe_name(raw: str) -> str:
    """Basename only: no separators, control characters or dot-only names."""
    return _valid_name(raw) or "download.bin"


def new_part_file(directory: Path, name: str) -> tuple[Path, int]:
    """Create a unique exclusive .part file (never following a symlink); return (path, fd)."""
    part = Path(directory) / f"{safe_name(name)}.{secrets.token_hex(4)}.part"
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    return part, fd


def publish(part: Path, final: Path) -> Path:
    """Move the finished partial to its final name without ever replacing an existing file."""
    try:
        os.link(part, final, follow_symlinks=False)
    except FileExistsError as exc:
        raise GameDockError(f"Ya existe {Path(final).name}; no se sobrescribe") from exc
    except OSError:
        if os.path.lexists(final):
            raise GameDockError(f"Ya existe {Path(final).name}; no se sobrescribe") from None
        os.rename(part, final)
        return Path(final)
    os.unlink(part)
    return Path(final)


def process_start(pid: int) -> str:
    """Kernel start time of a process, to tell a live owner from a recycled PID. '' if unknown."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
        return stat.rpartition(")")[2].split()[19]
    except (OSError, IndexError, ValueError):
        return ""


def _mediafire_download(page_url: str, cancel) -> Resolved:
    body, final = catalog_http.fetch_bytes(page_url, MAX_PAGE_BYTES, cancel=cancel)
    if not _is_mediafire(host_of(final)):
        raise GameDockError("MediaFire redirigió fuera de su dominio")
    soup = BeautifulSoup(body.decode("utf-8", "replace"), "html.parser")
    button = soup.find("a", id="downloadButton")
    href = str(button.get("href") or "").strip() if button else ""
    parts = urlsplit(href)
    if parts.scheme not in ("http", "https") or not _is_mediafire(host_of(href)):
        raise GameDockError("MediaFire no ofrece descarga directa para este archivo (captcha, bloqueo o archivo borrado)")
    segments = urlsplit(page_url).path.split("/")
    name = unquote(segments[3]) if len(segments) > 3 else ""
    return Resolved(href, name or unquote(parts.path.rsplit("/", 1)[-1]), None)


def _pixeldrain_download(url: str, cancel) -> Resolved:
    file_id = _PIXELDRAIN_PATH.match(urlsplit(url).path).group(1)
    body, _ = catalog_http.fetch_bytes(f"{PIXELDRAIN_API}/{file_id}/info", 64 * 1024, cancel=cancel)
    try:
        info = json.loads(body)
        if not isinstance(info, dict):
            raise ValueError
    except ValueError as exc:
        raise GameDockError("Pixeldrain devolvió una respuesta no válida") from exc
    if info.get("success") is False:
        raise GameDockError(f"Pixeldrain: {info.get('value') or 'archivo no disponible'}")
    size = info.get("size")
    if not isinstance(info.get("name"), str) or not isinstance(size, int) or size < 0:
        raise GameDockError("Pixeldrain no informó nombre y tamaño del archivo")
    return Resolved(f"{PIXELDRAIN_API}/{file_id}?download", info["name"], size)


def resolve(url: str, cancel=None) -> Resolved:
    """Turn a selected mirror link into a binary URL (raises for manual hosts)."""
    kind = classify(url)["kind"]
    if kind == "pixeldrain":
        return _pixeldrain_download(url, cancel)
    if kind == "mediafire":
        return _mediafire_download(url, cancel)
    if kind == "direct":
        return Resolved(url, unquote(urlsplit(url).path.rsplit("/", 1)[-1]), None)
    raise GameDockError(f"{host_of(url)} es un enlace manual: ábrelo en el navegador")


def _check_space(directory: Path, needed: int) -> None:
    free = shutil.disk_usage(directory).free
    if needed + MIN_FREE_MARGIN > free:
        raise GameDockError(
            f"No hay espacio suficiente: se necesitan {needed // 2**20} MiB y quedan {free // 2**20} MiB libres"
        )


def transfer(source: Resolved, job_dir: Path, on_progress, cancel=None) -> tuple[Path, str, int]:
    """Stream the payload to job_dir. Returns (archive_path, sha256, bytes). Cleans up on failure."""
    budget = catalog_http.Budget(HEADER_BUDGET, cancel)
    response = catalog_http.open_url(source.url, budget=budget)
    budget.extend(TRANSFER_BUDGET, idle=IDLE_LIMIT)
    try:
        if response.headers.get_content_type() in ("text/html", "application/xhtml+xml"):
            raise GameDockError("El enlace devolvió una página HTML, no un archivo")
        declared = response.headers.get("Content-Length")
        length = int(declared) if declared and declared.isdigit() else None
        if length is not None and source.size is not None and length != source.size:
            raise GameDockError("El tamaño recibido no coincide con el anunciado por el host")
        total = length if length is not None else source.size
        name = _valid_name(response.headers.get_filename() or "") or safe_name(source.name)
        if total is not None:
            _check_space(job_dir, total)
        part, fd = new_part_file(job_dir, name)
        digest, done, first = hashlib.sha256(), 0, True
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    if first:
                        first = False
                        if chunk.lstrip()[:16].lower().startswith(_HTML_START):
                            raise GameDockError("El enlace devolvió una página HTML, no un archivo")
                    done += len(chunk)
                    if total is not None and done > total:
                        raise GameDockError("El host envió más datos de los anunciados")
                    if total is None and (done // CHUNK) % 256 == 0:
                        _check_space(job_dir, CHUNK)
                    out.write(chunk)
                    digest.update(chunk)
                    on_progress(done, total)
                out.flush()
                os.fsync(out.fileno())
            if done == 0:
                raise GameDockError("El host devolvió un archivo vacío")
            if total is not None and done != total:
                raise GameDockError(f"Descarga incompleta: {done} de {total} bytes")
            final = publish(part, Path(job_dir) / name)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        on_progress(done, done)
        return final, digest.hexdigest(), done
    except (http.client.HTTPException, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno == 28:
            raise GameDockError("Sin espacio en disco durante la descarga") from exc
        raise GameDockError(f"La descarga se interrumpió: {getattr(exc, 'strerror', None) or exc}") from exc
    finally:
        response.close()
