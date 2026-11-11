"""Software: the runners and translation layers that run the games (#13). Owned by the #13 child.

Slots (base for #12 and #13): the window mounts ``SoftwarePage`` as its own page and shows the
Software entry in the sidebar only when ``SoftwarePage.READY`` is true; the game page (#12) mounts
``GameSoftwareSection`` and calls ``refresh(game)`` whenever the record changes. Both render nothing
until #13 fills them. Keep both constructor signatures and ``refresh``: the two children build on them.
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget


class SoftwarePage(QWidget):
    """Every runner (Proton, Wine) and translation layer (DXVK, VKD3D-Proton) installed, with versions."""

    READY = False  # #13 sets this when the page has content; the sidebar entry stays hidden until then

    def __init__(self, service, language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("softwarePage")
        self.service = service
        self.language = language

    def refresh(self) -> None:
        """Re-read what is installed (the window calls it each time the page is shown)."""


class GameSoftwareSection(QWidget):
    """One game's software on its page: runner, renderer, translation layers, prefix dependencies."""

    def __init__(self, service, game_id: str, language: str = "es", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("gameSoftwareSection")
        self.service = service
        self.game_id = game_id
        self.language = language
        self.hide()  # nothing to show until #13

    def refresh(self, game: dict) -> None:
        """The game page calls this with the current record whenever it changes."""
        self.game_id = str(game.get("id") or self.game_id)
