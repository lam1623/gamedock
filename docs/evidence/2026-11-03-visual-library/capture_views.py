"""Capture real GameDock widgets with a snapshot of user metadata, never game execution."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from gamedock.service import GameService
from gamedock.ui.window import MainWindow

parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--source', type=Path, default=Path.home()/'.local/share/gamedock')
parser.add_argument('--width', type=int, default=1440)
parser.add_argument('--height', type=int, default=900)
parser.add_argument('--catalog', action='store_true')
parser.add_argument('--query', default='')
parser.add_argument('--entry-url', default='')
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
state = args.output/'state'
state.mkdir(exist_ok=True)
for rel in ('gamedock.db', 'catalog/catalog.sqlite3'):
    source = args.source/rel
    target = state/rel
    if not source.exists() or target.exists():
        continue
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source.as_uri()+'?mode=ro', uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
app = QApplication([])
window = MainWindow(GameService(state))
window.resize(args.width, args.height)
window.show()
if args.catalog:
    window.catalog_nav.click()
    if args.query:
        window.catalog_panel.search_input.setText(args.query)
end = time.monotonic()+2
while time.monotonic()<end:
    app.processEvents()
    if args.catalog and args.entry_url:
        panel = window.catalog_panel
        if panel is not None:
            for row in range(panel.result_list.count()):
                item = panel.result_list.item(row)
                if (item.data(Qt.ItemDataRole.UserRole) or {}).get('url') == args.entry_url:
                    panel.result_list.setCurrentItem(item)
                    args.entry_url = ''
                    break
    time.sleep(.01)
path = args.output/('catalog.png' if args.catalog else 'library.png')
assert window.grab().save(str(path))
rows=[]
for widget in window.findChildren(QWidget):
    if widget.objectName() and widget.isVisible():
        pos=widget.mapTo(window, widget.rect().topLeft())
        rows.append({'name':widget.objectName(),'class':type(widget).__name__,
                     'rect':[pos.x(),pos.y(),widget.width(),widget.height()],
                     'font_px':widget.font().pixelSize(),
                     'text':widget.text() if isinstance(widget,(QLabel,QPushButton)) else ''})
report={'pid':os.getpid(),'size':[window.width(),window.height()],
        'platform':app.platformName(),'capture':str(path),'widgets':rows}
(args.output/'geometry.json').write_text(json.dumps(report,indent=2,ensure_ascii=False))
window.close()
end=time.monotonic()+8
while window.isVisible() and time.monotonic()<end:
    app.processEvents()
    time.sleep(.01)
assert not window.isVisible(), 'owned work did not close promptly'
print(json.dumps({'capture':str(path),'geometry':str(args.output/'geometry.json')}))
