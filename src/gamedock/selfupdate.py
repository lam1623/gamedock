"""GameDock self-update (owner: updates child; docs/redesign-contract.md, "GameService additions").

The installed app is an editable install of a git checkout. ``check_app_update`` compares it with
its remote default branch; ``apply_app_update`` fast-forwards it, reinstalls dependencies when the
project's manifest changed and asks the GUI to restart through ``restart_argv``.
"""
from __future__ import annotations


def check_app_update(*, cancel=None) -> dict:
    raise NotImplementedError("selfupdate.check_app_update: owned by the updates child")


def apply_app_update(service, *, progress=None, cancel=None) -> dict:
    raise NotImplementedError("selfupdate.apply_app_update: owned by the updates child")


def restart_argv() -> list[str]:
    raise NotImplementedError("selfupdate.restart_argv: owned by the updates child")
