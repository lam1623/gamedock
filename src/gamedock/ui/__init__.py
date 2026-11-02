"""Native PySide6 interface for GameDock.

``create_window(service, language)`` builds the main window; the caller owns the
QApplication and calls ``show()``. The service is typed against
``gamedock.service.GameService`` only for type checkers, so the UI imports and tests run
with any object that follows docs/contract.md.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMainWindow

if TYPE_CHECKING:
    from gamedock.service import GameService

__all__ = ["create_window"]


def create_window(service: GameService, language: str = "es") -> QMainWindow:
    """Build the GameDock main window for ``service`` in ``language`` ('es' or 'en')."""
    from gamedock.ui.window import MainWindow

    return MainWindow(service, language)
