"""Mirror classification and (later) the transfer of one selected payload."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from .catalog_http import host_of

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
    if bare == "mediafire.com" and parts.path.startswith("/file"):
        return {"host": host, "kind": "mediafire"}
    if any(bare == m or bare.endswith("." + m) for m in MANUAL_HOSTS):
        return {"host": host, "kind": "manual"}
    if parts.path.lower().endswith(ARCHIVE_EXTENSIONS):
        return {"host": host, "kind": "direct"}
    return {"host": host, "kind": "manual"}
