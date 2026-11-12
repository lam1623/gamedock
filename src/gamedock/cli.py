"""Stable command-line boundary for the desktop app and detached game workers."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from gamedock import __version__

if TYPE_CHECKING:
    from gamedock.service import GameService

# #20: worker threads (the "Para ti" ranking, Steam's answers, the catalog's page parsing) share the interpreter lock
# with the UI thread, which enters Python many times per repaint and may wait up to the switch interval each time.
# Measured on a copy of the owner's catalog while "Para ti" was ranked: the UI thread's longest gap 26-32 ms at
# Python's default 5 ms and 15-16 ms at 1 ms on the catalog page; in the second after a mark on a game page (Steam
# answering in the background too), median 38 ms and up to 113 ms at 1 ms, median 21 ms and up to 80 ms at 0.5 ms
# (8 runs each; 28 and 55 ms with no ranking at all), the ranking as fast.
UI_SWITCH_INTERVAL = 0.0005


def window_icon():
    """The window icon: the bundled PNG of every size, so Qt picks the tuned 16-32 px marks."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon

    from gamedock import desktop

    icon = QIcon()
    for size in desktop.APP_ICON_SIZES:
        png = desktop.app_icon_png(size)
        if png.is_file():
            icon.addFile(str(png), QSize(size, size))
    return icon


def _install_theme_icon() -> None:
    """Keep the hicolor theme icon current with this version; the dock falls back to Icon= paths."""
    from gamedock import desktop
    from gamedock.errors import GameDockError

    try:
        desktop.install_app_icon()
    except (OSError, GameDockError):
        pass


def open_gui(service: GameService) -> int:
    """Open the actual native product surface, not a browser or API preview."""
    from PySide6.QtWidgets import QApplication

    from gamedock.ui import create_window

    sys.setswitchinterval(UI_SWITCH_INTERVAL)
    application = QApplication.instance() or QApplication(["gamedock"])
    application.setApplicationName("GameDock")
    application.setApplicationDisplayName("GameDock")
    application.setApplicationVersion(__version__)
    application.setDesktopFileName("gamedock")
    application.setWindowIcon(window_icon())
    _install_theme_icon()
    window = create_window(service, language="es")
    window.show()
    return application.exec()


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gamedock", description="Biblioteca local de juegos y preparación con Proton."
    )
    parser.add_argument("--version", action="version", version=f"GameDock {__version__}")
    parser.add_argument("--data-dir", type=Path, help="Directorio privado de la biblioteca")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("gui", help="Abrir la aplicación")
    commands.add_parser("list", help="Mostrar juegos registrados")
    add = commands.add_parser("add", help="Registrar un ejecutable local")
    add.add_argument("--name", required=True)
    add.add_argument("--exe", required=True)
    add.add_argument("--platform", choices=("windows", "linux"))
    add.add_argument("--app-id")
    add.add_argument("--engine", choices=("unreal", "generic"))
    for name, help_text in (
        ("prepare", "Preparar el entorno privado"),
        ("launch", "Iniciar un juego"),
        ("status", "Consultar el estado real del proceso"),
        ("diagnose", "Consultar comprobaciones y registros"),
        ("_run", "Ejecutar el proceso supervisado interno"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("game_id")
    commands.add_parser("check-updates", help="Buscar actualizaciones de GameDock, el catálogo y los juegos")
    commands.add_parser("update", help="Actualizar GameDock a la última versión")
    desktop = commands.add_parser("desktop", help="Crear accesos de escritorio")
    desktop.add_argument("game_id")
    desktop.add_argument("--menu-only", action="store_true")
    imported = commands.add_parser("import-satisfactory", help="Importar la configuración existente")
    imported.add_argument("--workspace", required=True, type=Path)
    commands.add_parser("check-sandbox", help="Comprobar el portal de documentos de Flatpak")
    commands.add_parser("repair-sandbox", help="Reparar el portal de documentos de Flatpak")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    from gamedock.service import GameDockError, GameService

    try:
        service = GameService(args.data_dir)
        if args.command in (None, "gui"):
            return open_gui(service)
        if args.command == "_run":
            code = service.run_game(args.game_id)
            return code if code >= 0 else 128 - code
        if args.command == "list":
            result = service.list_games()
        elif args.command == "add":
            values = {"name": args.name, "exe": args.exe}
            for field in ("platform", "app_id", "engine"):
                value = getattr(args, field)
                if value is not None:
                    values[field] = value
            result = service.add_game(values)
        elif args.command == "check-updates":
            result = service.check_updates()
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            return 1 if result.get("errors") else 0
        elif args.command == "update":
            result = service.apply_app_update()
        elif args.command == "import-satisfactory":
            result = service.import_satisfactory(args.workspace)
        elif args.command == "desktop":
            result = service.create_desktop(args.game_id, desktop=not args.menu_only)
        elif args.command in ("check-sandbox", "repair-sandbox"):
            result = (service.sandbox_health() if args.command == "check-sandbox"
                      else service.repair_sandbox())
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            return 0 if result.get("ok") else 1
        else:
            methods = {
                "prepare": service.prepare_game,
                "launch": service.launch_game,
                "status": service.game_status,
                "diagnose": service.diagnose_game,
            }
            result = methods[args.command](args.game_id)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 1 if isinstance(result, dict) and result.get("status") == "failed" else 0
    except (GameDockError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
