"""Flatpak sandbox health (owner: updates child, issue #7).

A dead document-portal FUSE mount (``stat`` of ``$XDG_RUNTIME_DIR/doc`` fails with ENOTCONN) makes
every ``flatpak run`` fail in bwrap before Proton starts. ``portal_health`` detects it;
``repair_portal`` lazily unmounts only such a stale mount and restarts the portal service.
"""
from __future__ import annotations


def portal_health() -> dict:
    raise NotImplementedError("sandbox.portal_health: owned by the updates child")


def repair_portal() -> dict:
    raise NotImplementedError("sandbox.repair_portal: owned by the updates child")
