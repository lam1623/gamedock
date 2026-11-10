"""Flatpak sandbox health (owner: updates child, issue #7).

A dead document-portal FUSE mount (``stat`` of ``$XDG_RUNTIME_DIR/doc`` fails with ENOTCONN) makes
every ``flatpak run`` fail in bwrap before Proton starts. ``portal_health`` detects it;
``repair_portal`` lazily unmounts only such a stale mount and restarts the portal service.

Every filesystem probe and command goes through an injectable seam (``stat``, ``run``, ``which``,
``sleep``, ``clock``), so tests never unmount or restart anything. Nothing here uses sudo.
"""
from __future__ import annotations

import errno
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from typing import Any

# A FUSE mount whose daemon died answers with one of these instead of a directory listing.
STALE_ERRNOS = frozenset({errno.ENOTCONN, errno.ECONNABORTED, errno.EIO})
PORTAL_SERVICE = "xdg-document-portal.service"
RECHECK_SECONDS = 5.0
_RECHECK_STEP = 0.25
_COMMAND_TIMEOUT = 20
_DETAIL_CHARS = 300

Stat = Callable[[str], Any]
Run = Callable[[list[str], float], tuple[int, str]]

_stat: Stat = os.stat  # module seam: tests replace it, production stats the real path


def portal_path() -> str:
    """``$XDG_RUNTIME_DIR/doc``, default ``/run/user/<uid>/doc``."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime, "doc")


def _run(argv: list[str], timeout: float) -> tuple[int, str]:
    """Default command seam: never raises, never uses a shell; returns (code, combined output)."""
    from .runner import session_env  # systemctl --user needs the session bus variables

    try:
        res = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False,
            stdin=subprocess.DEVNULL, env=session_env(os.environ),
        )
    except subprocess.TimeoutExpired:
        return 124, f"{os.path.basename(argv[0])}: sin respuesta tras {timeout:g} s"
    except OSError as exc:
        return 127, f"{os.path.basename(argv[0])}: {exc.strerror or exc}"
    return res.returncode, (res.stdout + res.stderr).strip()


def portal_health(*, path: str | None = None, stat: Stat | None = None) -> dict:
    """``{"ok", "portal_path", "error", "message"}`` for the document portal mount.

    Only a stale mount (ENOTCONN, ECONNABORTED, EIO) is unhealthy. A missing directory is fine:
    flatpak runs without the portal. Any other stat error is reported as unknown, not as dead.
    """
    path = path or portal_path()
    stat = stat or _stat
    try:
        stat(path)
    except FileNotFoundError:
        return {"ok": True, "portal_path": path, "error": "",
                "message": "No hay portal de documentos; Flatpak funciona sin el portal."}
    except OSError as exc:
        if exc.errno in STALE_ERRNOS:
            reason = f"{exc.strerror or os.strerror(exc.errno)} (errno {exc.errno})"
            return {
                "ok": False, "portal_path": path, "error": reason,
                "message": f"El portal de documentos de Flatpak no responde en {path}: {reason}. "
                           "Ningún juego de Flatpak puede iniciar hasta repararlo.",
            }
        return {"ok": True, "portal_path": path, "error": "",
                "message": f"No se pudo comprobar el portal de documentos ({exc.strerror or exc})."}
    return {"ok": True, "portal_path": path, "error": "", "message": ""}


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _DETAIL_CHARS else text[: _DETAIL_CHARS - 3] + "..."


def repair_portal(
    *, path: str | None = None, stat: Stat | None = None, run: Run | None = None,
    which: Callable[[str], str | None] | None = None, sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None, recheck_seconds: float = RECHECK_SECONDS,
) -> dict:
    """Revive a dead portal mount: lazy unmount, portal restart, re-check for up to 5 s.

    Returns ``{"ok", "steps": [{"name", "ok", "detail"}], "message"}``. A healthy or missing
    mount is never touched (no steps run).
    """
    path = path or portal_path()
    stat = stat or _stat
    run = run or _run
    which = which or shutil.which
    sleep = sleep or time.sleep
    clock = clock or time.monotonic

    before = portal_health(path=path, stat=stat)
    if before["ok"]:
        return {"ok": True, "steps": [],
                "message": "El portal de documentos funciona; no se ha tocado nada."}
    steps: list[dict] = []

    # 1. Lazy unmount of the dead mount: fusermount3, then fusermount as fallback.
    tried: list[str] = []
    unmounted = False
    for tool in ("fusermount3", "fusermount"):
        binary = which(tool)
        if not binary:
            continue
        code, out = run([binary, "-u", "-z", path], _COMMAND_TIMEOUT)
        if code == 0:
            unmounted = True
            steps.append({"name": "unmount", "ok": True, "detail": f"{tool} -u -z {path}"})
            break
        tried.append(f"{tool}: {_clip(out) or f'código {code}'}")
    if not unmounted:
        detail = "; ".join(tried) or "No se encontró fusermount3 ni fusermount"
        steps.append({"name": "unmount", "ok": False, "detail": _clip(detail)})

    # 2. Restart the user's portal service so it mounts a fresh FUSE filesystem.
    systemctl = which("systemctl")
    if systemctl:
        code, out = run([systemctl, "--user", "restart", PORTAL_SERVICE], _COMMAND_TIMEOUT)
        steps.append({"name": "restart", "ok": code == 0,
                      "detail": f"systemctl --user restart {PORTAL_SERVICE}" if code == 0
                      else _clip(out) or f"código {code}"})
    else:
        steps.append({"name": "restart", "ok": False, "detail": "No se encontró systemctl"})

    # 3. Re-check until the mount answers again, bounded.
    end = clock() + recheck_seconds
    after = portal_health(path=path, stat=stat)
    while not after["ok"] and clock() < end:
        sleep(_RECHECK_STEP)
        after = portal_health(path=path, stat=stat)
    steps.append({"name": "recheck", "ok": after["ok"],
                  "detail": after["error"] or after["message"] or f"{path} responde"})

    if after["ok"]:
        message = "El portal de documentos vuelve a funcionar; los juegos de Flatpak pueden iniciar."
    else:
        message = (
            f"No se pudo reparar el portal de documentos ({after['error']}). Repárelo a mano con "
            f"«fusermount3 -u -z {path}» y «systemctl --user restart {PORTAL_SERVICE}»."
        )
    return {"ok": after["ok"], "steps": steps, "message": message}
