"""Update coordination (owner: updates child; docs/redesign-contract.md, ``UpdateReport``).

``check_all`` refreshes the catalog index when it is older than the configured age, checks for a
newer GameDock and lists installed catalog games with a newer release, honouring the settings.
"""
from __future__ import annotations


def check_all(service, *, progress=None, cancel=None) -> dict:
    raise NotImplementedError("updates.check_all: owned by the updates child")
