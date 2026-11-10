"""One-click install pipeline (owner: install child; docs/redesign-contract.md, "Install pipeline").

Stages: queued, resolving, downloading, extracting, installing, detecting, registering, preparing,
shortcut, then ready; or waiting / failed / cancelled. Every method runs synchronously (call it from
a worker) and reports ``Install`` snapshots through ``progress``.
"""
from __future__ import annotations

STAGES = (
    "queued", "resolving", "downloading", "extracting", "installing", "detecting",
    "registering", "preparing", "shortcut", "ready",
)
END_STATES = ("ready", "failed", "cancelled")


class InstallService:
    def __init__(self, data_dir, game_service, catalog_service, *, runner=None, settings=None) -> None:
        self.data_dir = data_dir
        self.games = game_service
        self.catalog = catalog_service
        self.runner = runner
        self.settings = settings

    def start(self, key, entry_id, *, link_url=None, mode=None, shortcut=None, update_game_id=None,
              progress=None, cancel=None) -> dict:
        raise NotImplementedError("InstallService.start: owned by the install child")

    def start_local(self, path, *, name=None, mode=None, shortcut=None, progress=None,
                    cancel=None) -> dict:
        raise NotImplementedError("InstallService.start_local: owned by the install child")

    def resume(self, install_id, *, choice=None, progress=None, cancel=None) -> dict:
        raise NotImplementedError("InstallService.resume: owned by the install child")

    def list(self) -> list[dict]:
        raise NotImplementedError("InstallService.list: owned by the install child")

    def get(self, install_id) -> dict:
        raise NotImplementedError("InstallService.get: owned by the install child")

    def dismiss(self, install_id) -> None:
        raise NotImplementedError("InstallService.dismiss: owned by the install child")
