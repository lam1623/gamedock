"""Selected-page artwork for the catalog: image discovery, bounded decode and the safe local cache.

Discovery reads only the already-fetched article (its own `<article>` element and `og:image`), never
the whole page, so sidebar recommendations, ads, avatars and logos are not game media. Candidates
must be plain http(s) URLs on the source site that name a raster file.

Everything downloaded is untrusted data. The caller fetches it through `catalog_http` (public
addresses only, pinned, redirects re-validated, cancellable); this module then refuses anything that
is not a real JPEG/PNG/WebP/GIF, reads the header size before decoding, scales the result down to a
desktop size and stores a re-encoded copy in a catalog-owned, non-symlink directory. The original
bytes are never written or executed. QImage/QImageReader are used (no QPixmap), so this is safe on
worker threads.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from .catalog_http import Cancelled
from .errors import GameDockError

MAX_BYTES = 4 * 1024 * 1024  # remote image response
MAX_PIXELS = 16_000_000  # decoded canvas, checked from the header before a full decode
MAX_SIDE = 16384
MAX_EDGE = 1600  # longest edge of the cached copy
MAX_DESCRIPTION = 400
MAX_IMAGES = 4  # cover + three screenshots
MAX_SHOTS = 3
MAX_URL_CHARS = 500
RETRY_SECONDS = 300.0  # a failed image is not requested again sooner than this
LANDSCAPE = 1.15  # wider than this is a header or a banner, not a 2:3 cover (ui.images.LANDSCAPE)

_RASTER_EXT = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
_FORMATS = {b"jpeg": "jpeg", b"png": "png", b"webp": "webp", b"gif": "gif"}
_SKIP = re.compile(
    r"(?:^|[/_.\-])(?:ads?|adv|banner|sponsors?|pixel|avatars?|gravatar|facebook|twitter|pinterest"
    r"|whatsapp|telegram|share|sprite|emoji|logo|histats)(?:[/_.\-\d]|$)",
    re.IGNORECASE,
)
_SIZE_SUFFIX = re.compile(r"-\d+x\d+(?=\.[A-Za-z]+$)")
_BOILERPLATE = re.compile(r"free download|direct link|torrent|repack|pre-?installed|crack", re.IGNORECASE)
_ENTRY_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ArtworkCancelled(GameDockError, Cancelled):
    """The caller's cancel Event stopped an artwork operation (both the app and the transport see it)."""


class MediaError(GameDockError):
    """A remote image was refused or could not be stored. Non-fatal for the catalog."""


# ---- discovery ----------------------------------------------------------------------------------


def _text(node) -> str:
    for junk in node(["script", "style", "noscript"]):
        junk.decompose()
    for br in node("br"):
        br.replace_with(" ")
    return " ".join(node.get_text().split())


def _description(article) -> str:
    """First real paragraph of the article as bounded plain text; the 'Free Download' blurb is skipped."""
    for paragraph in article.find_all("p", limit=40):
        link_text = "".join(a.get_text() for a in paragraph.find_all("a"))
        text = _text(paragraph)
        if len(text) < 40 or _BOILERPLATE.search(text) or len(link_text) * 2 > len(text):
            continue
        if len(text) <= MAX_DESCRIPTION:
            return text
        cut = text[: MAX_DESCRIPTION - 1].rsplit(" ", 1)[0].rstrip(",;:")
        return cut + "…"
    return ""


def _candidate(raw: str, base_url: str, allowed_hosts) -> str:
    """The absolute image URL if it is a safe raster URL on an allowed host, else ''."""
    raw = (raw or "").strip()
    if not raw or len(raw) > MAX_URL_CHARS or any(c in raw for c in ("\r", "\n", "\x00", " ", "\t")):
        return ""
    if not base_url or raw.lower().startswith(("data:", "blob:", "javascript:", "about:")):
        return ""
    try:
        parts = urlsplit(urljoin(base_url, raw))
        parts.port  # noqa: B018  (raises ValueError for a malformed port)
    except ValueError:
        return ""
    if (
        parts.scheme not in ("http", "https")
        or (parts.hostname or "").lower() not in allowed_hosts
        or parts.username is not None
        or parts.password is not None
        or os.path.splitext(parts.path)[1].lower() not in _RASTER_EXT
        or _SKIP.search(parts.path.rsplit("/", 1)[-1])
    ):
        return ""
    return parts._replace(fragment="").geturl()


def _img_source(img) -> str:
    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        value = str(img.get(attr) or "").strip()
        if value and not value.lower().startswith("data:"):
            return value
    return ""


def _is_decoration(img) -> bool:
    classes = " ".join(img.get("class") or []).casefold()
    if "logo" in str(img.get("alt") or "").casefold() or re.search(r"avatar|emoji|logo", classes):
        return True
    for attr in ("width", "height"):
        value = str(img.get(attr) or "")
        if value.isdigit() and int(value) < 120:
            return True
    return False


def _dedupe_key(url: str) -> str:
    return _SIZE_SUFFIX.sub("", urlsplit(url).path)


def parse_media(soup, article, base_url: str, allowed_hosts) -> tuple[str, list[str]]:
    """(description, image_urls) from the selected article: cover first, at most MAX_IMAGES URLs."""
    if article is None:
        return "", []
    ordered: list[str] = []
    featured = ""
    og_url = ""
    meta = soup.find("meta", attrs={"property": "og:image"})
    if meta is not None:
        og_url = _candidate(str(meta.get("content") or ""), base_url, allowed_hosts)
    others: list[str] = []
    for img in article.find_all("img"):
        if _is_decoration(img):
            continue
        url = _candidate(_img_source(img), base_url, allowed_hosts)
        if not url:
            continue
        if not featured and "wp-post-image" in (img.get("class") or []):
            featured = url
        else:
            others.append(url)
    if featured:  # og:image is the full-size twin of the featured image when both name the same file
        ordered.append(og_url if og_url and _dedupe_key(og_url) == _dedupe_key(featured) else featured)
    elif og_url:
        ordered.append(og_url)
    seen = {_dedupe_key(u) for u in ordered}
    for url in others:
        key = _dedupe_key(url)
        if key not in seen:
            seen.add(key)
            ordered.append(url)
    return _description(article), ordered[:MAX_IMAGES]


def usable_url(url: str, allowed_hosts) -> bool:
    """Re-check a stored URL before fetching it: the database is not trusted either."""
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018
    except (ValueError, AttributeError):
        return False
    return (
        isinstance(url, str)
        and len(url) <= MAX_URL_CHARS
        and parts.scheme in ("http", "https")
        and (parts.hostname or "").lower() in allowed_hosts
        and parts.username is None
        and parts.password is None
        and not any(c in url for c in ("\r", "\n", "\x00"))
    )


# ---- validation and decode ----------------------------------------------------------------------


def sniff(data: bytes) -> str:
    """Raster format from the leading bytes (never from the URL or Content-Type), '' if not one."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def decode_bounded(data: bytes) -> tuple[QImage, str]:
    """Decode a remote image or raise MediaError. The header size is checked before the full decode."""
    kind = sniff(data)
    if not kind:
        raise MediaError("La respuesta no es una imagen raster compatible")
    payload = QByteArray(data)
    device = QBuffer(payload)
    device.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(device)
    reader.setAutoTransform(True)
    if _FORMATS.get(bytes(reader.format()).lower()) != kind:
        raise MediaError("El formato de la imagen no coincide con su contenido")
    size = reader.size()
    width, height = size.width(), size.height()
    if width <= 0 or height <= 0 or width > MAX_SIDE or height > MAX_SIDE or width * height > MAX_PIXELS:
        raise MediaError("La imagen es demasiado grande")
    if max(width, height) > MAX_EDGE:
        scale = MAX_EDGE / max(width, height)
        reader.setScaledSize(QSize(max(1, round(width * scale)), max(1, round(height * scale))))
    image = reader.read()
    if image.isNull():
        raise MediaError("La imagen está dañada")
    if max(image.width(), image.height()) > MAX_EDGE:
        image = image.scaled(MAX_EDGE, MAX_EDGE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return image, kind


def encode(image: QImage, kind: str) -> tuple[bytes, str]:
    """Re-encode the decoded pixels: PNG where it matters (alpha, flat art), JPEG for photos."""
    png = image.hasAlphaChannel() or kind in ("png", "gif")
    out = QByteArray()
    device = QBuffer(out)
    device.open(QIODevice.OpenModeFlag.WriteOnly)
    if png:
        ok = image.save(device, "PNG")
    else:
        ok = image.convertToFormat(QImage.Format.Format_RGB32).save(device, "JPEG", 90)
    if not ok or out.isEmpty():
        raise MediaError("No se pudo guardar la imagen")
    return bytes(out), "png" if png else "jpg"


def aspect(path) -> float | None:
    """Width / height of an image file read from its header (no decode), or None."""
    size = QImageReader(str(path)).size()
    return size.width() / size.height() if size.isValid() and size.height() > 0 else None


# ---- owned cache --------------------------------------------------------------------------------


def art_dir(root: Path, entry_id: str, *, create: bool = True) -> Path:
    """`<catalog root>/art/<entry id>`, created 0700 and proven not to be, or go through, a symlink."""
    if not _ENTRY_ID.match(str(entry_id)):
        raise MediaError("Identificador de entrada no válido")
    base_real = os.path.realpath(root)
    path = Path(root)
    for part in ("art", entry_id):
        path = path / part
        if path.is_symlink():
            raise MediaError("El caché de imágenes contiene un enlace simbólico")
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise MediaError("El caché de imágenes no es un directorio propio")
    if not create and not path.is_dir():
        raise MediaError("Sin caché")
    if os.path.realpath(path) != os.path.join(base_real, "art", entry_id):
        raise MediaError("El caché de imágenes no está dentro del catálogo")
    return path


def store(root: Path, entry_id: str, stem: str, data: bytes, ext: str) -> str:
    """Atomically publish `data` as art/<id>/<stem>.<ext>; return the path relative to `root`.

    The temporary file is created exclusively (O_EXCL|O_NOFOLLOW) and renamed over the target, so a
    planted symlink at the final name is replaced, never written through. A stale copy of the same
    stem with another extension is removed (as a link it is unlinked, not followed).
    """
    directory = art_dir(root, entry_id)
    temp = directory / f".{stem}.{uuid.uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(temp, flags, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, directory / f"{stem}.{ext}")
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise
    for other in ("jpg", "png"):
        if other != ext:
            with contextlib.suppress(OSError):
                (directory / f"{stem}.{other}").unlink()
    return f"art/{entry_id}/{stem}.{ext}"


def remove_cache(root: Path, entry_id: str) -> None:
    """Delete this entry's cached images (best effort, never through a symlink)."""
    try:
        directory = art_dir(root, entry_id, create=False)
    except GameDockError:
        return
    shutil.rmtree(directory, ignore_errors=True)
