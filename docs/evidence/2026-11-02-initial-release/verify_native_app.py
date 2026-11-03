"""Open the installed CLI's real GUI without activating it, recording exact native state.

This changes only Qt's initial show-without-activation attribute. It does not replace the
service, data, network, widget actions or runner. It leaves the actual app open until closed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication

import gamedock
from gamedock import cli
from gamedock.ui.window import MainWindow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    original = MainWindow.show
    timers: list[QTimer] = []

    def show_without_activation(window: MainWindow) -> None:
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        original(window)

        def record() -> None:
            screen = window.screen()
            state = {
                "pid": os.getpid(),
                "module": gamedock.__file__,
                "version": gamedock.__version__,
                "platform": QGuiApplication.platformName(),
                "window_id": int(window.winId()),
                "visible": window.isVisible(),
                "title": window.windowTitle(),
                "workspace": "catalog" if window.views.currentWidget() is window.catalog_panel else "library",
                "geometry": window.geometry().getRect(),
                "device_pixel_ratio": window.devicePixelRatioF(),
                "screen": screen.name() if screen else None,
                "show_without_activation": window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating),
            }
            temporary = args.report.with_suffix(".pending")
            temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            temporary.replace(args.report)

        timer = QTimer(window)
        timer.timeout.connect(record)
        timer.start(1000)
        timers.append(timer)
        QTimer.singleShot(100, record)

    MainWindow.show = show_without_activation
    return cli.main(["gui"])


if __name__ == "__main__":
    raise SystemExit(main())
