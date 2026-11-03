"""Exercise the installed GUI's navigation without activating its native window.

This uses the real CLI/service/data. It never prepares or launches games. Captures come from the
actual native Qt window, not a root-window grab that can return black under Wayland.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

import gamedock
from gamedock import cli
from gamedock.ui.window import MainWindow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--leave-open', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    original = MainWindow.show
    timers: list[QTimer] = []

    def show(window: MainWindow) -> None:
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        window.resize(1440, 900)
        original(window)
        started = time.monotonic()
        state = {'phase': 'library', 'captures': [], 'checks': []}
        due = [started + 1.0]

        def save_report() -> None:
            record = {
                **state, 'pid': os.getpid(), 'module': gamedock.__file__,
                'platform': QGuiApplication.platformName(), 'visible': window.isVisible(),
                'geometry': window.geometry().getRect(), 'dpr': window.devicePixelRatioF(),
                'no_activation': window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating),
            }
            (args.output/'native-proof.json').write_text(json.dumps(record, indent=2))

        def capture(name: str) -> None:
            path = args.output/f'{name}.png'
            assert window.grab().save(str(path))
            state['captures'].append(str(path))

        def tick() -> None:
            try:
                now = time.monotonic()
                if now < due[0]:
                    return
                if state['phase'] == 'library':
                    assert window.isVisible()
                    capture('library-native')
                    state['checks'].append({'name': 'installed_library_visible', 'passed': True})
                    QTest.mouseClick(window.catalog_nav, Qt.MouseButton.LeftButton)
                    panel = window.catalog_panel
                    assert panel is not None
                    panel.search_input.setText('Satisfactory')
                    state['phase'] = 'catalog'
                    due[0] = now + 12.0
                elif state['phase'] == 'catalog':
                    panel = window.catalog_panel
                    assert window.views.currentWidget() is window.catalog_page
                    assert panel is not None and panel.result_list.count() > 0
                    capture('catalog-native')
                    state['checks'].append({'name': 'native_catalog_search', 'passed': True,
                                            'rows': panel.result_list.count()})
                    nav = window.findChild(QPushButton, 'downloadsNavButton')
                    assert nav is not None, 'Download destination is missing'
                    QTest.mouseClick(nav, Qt.MouseButton.LeftButton)
                    state['phase'] = 'downloads'
                    due[0] = now + 1.0
                elif state['phase'] == 'downloads':
                    capture('downloads-native')
                    state['checks'].append({'name': 'native_download_navigation', 'passed': True})
                    QTest.mouseClick(window.library_nav, Qt.MouseButton.LeftButton)
                    assert window.views.currentWidget() is window.pages
                    state['checks'].append({'name': 'return_to_library', 'passed': True})
                    state['phase'] = 'verified'
                    timer.stop()
                    if not args.leave_open:
                        window.close()
                save_report()
            except Exception as exc:
                state['phase'] = 'failed'
                state['error'] = f'{type(exc).__name__}: {exc}'
                timer.stop()
                save_report()
                if not args.leave_open:
                    window.close()
            if time.monotonic()-started > 60 and state['phase'] not in ('verified', 'failed'):
                state['phase'] = 'failed'
                state['error'] = 'Native verification exceeded its finite deadline'
                save_report()
                timer.stop()
                window.close()

        timer = QTimer(window)
        timer.timeout.connect(tick)
        timer.start(100)
        timers.append(timer)

    MainWindow.show = show
    return cli.main(['gui'])


if __name__ == '__main__':
    raise SystemExit(main())
