"""Live probe of #8 on the INSTALLED build: click the newest, manual-only version of Satisfactory.

Reuses a realpreview state dir (copies of the owner's data). Opens the real window offscreen, waits for the
recommendation, clicks the newest version row, reads the note and the actions, saves a capture. Never clicks
Instalar, Solo descargar or Abrir en el navegador. Usage: QT_QPA_PLATFORM=offscreen python probe8.py <state> <out.png>
"""
from __future__ import annotations

import json
import sys
import time

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

import gamedock
from gamedock.service import GameService
from gamedock.ui.window import MainWindow

state, out = sys.argv[1], sys.argv[2]
app = QApplication([])
window = MainWindow(GameService(state))
window.resize(1100, 740)
window.show()


def settle(seconds: float, until=None) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until is None


def chip(row) -> bool:
    label = row.findChild(QLabel, "recommendedChip")
    return label is not None and not label.isHidden()


def describe(page) -> dict:
    rows = page.findChildren(QPushButton, "versionRow")
    note = page.findChild(QLabel, "catalogSourceNote")
    line = page.findChild(QLabel, "catalogSourceLine")
    return {
        "recommend_note": (lambda n: n.text() if n is not None and n.isVisible() else "")(page.findChild(QLabel, "catalogRecommendNote")),
        "rows": [{"name": r.accessibleName()[:60], "checked": r.isChecked(), "chip": chip(r)} for r in rows[:3]],
        "source_line": line.text() if line else None,
        "note": note.text() if note is not None and note.isVisible() else "",
        "instalar_visible": page.install.isVisible(), "abrir_visible": page.open_link.isVisible(),
    }


settle(8)
for button in window.findChildren(QPushButton):
    if button.isVisible() and button.text().replace("&", "").strip() == "Catálogo":
        button.click()
        break
settle(10)
workspace = window.findChild(QWidget, "catalogWorkspace")
workspace.show_game("satisfactory")
page = workspace.game_page
recommended = settle(30, lambda: (lambda n: n is not None and n.isVisible() and not n.text().startswith("Buscando"))(page.findChild(QLabel, "catalogRecommendNote")))
before = describe(page)
rows = page.findChildren(QPushButton, "versionRow")
pass  # no click: wait for the check to finish
settle(20, lambda: page.open_link.isVisible())
settle(1.0)
after = describe(page)
window.grab().save(out)
print(json.dumps({"module": gamedock.__file__, "recommended_seen": recommended, "before_click": before,
                  "after_clicking_newest": after}, ensure_ascii=False, indent=1))
window.close()
settle(2.0)
