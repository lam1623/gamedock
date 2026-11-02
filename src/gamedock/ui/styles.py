"""Design tokens and the Qt style sheet: neutral ink surfaces and one warm gold accent."""

from __future__ import annotations

INK = "#111315"  # window background
SURFACE = "#181b1e"  # panels, list
RAISED = "#20242a"  # inputs, cards, hover
LINE = "#30353c"  # hairlines and control edges
TEXT = "#ebe8e2"  # primary text, 15.6:1 on INK
TEXT_DIM = "#aaa59c"  # secondary text, 7.5:1 on INK
GOLD = "#d9a441"  # the only accent
GOLD_HOVER = "#e6b65c"
ON_GOLD = "#17120a"  # text on the gold button, 9:1
ERROR = "#e58f84"  # error text only, always with a word, never colour alone

BODY_PX = 16
SECONDARY_PX = 14
CONTROL_H = 38
PRIMARY_H = 44

STYLE_SHEET = f"""
QWidget {{
    background: {INK};
    color: {TEXT};
    font-size: {BODY_PX}px;
}}
QToolTip {{
    background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px;
    font-size: {SECONDARY_PX}px;
}}
QLabel {{ background: transparent; }}
QLabel[role="secondary"] {{ color: {TEXT_DIM}; font-size: {SECONDARY_PX}px; }}
QLabel[role="title"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 26px; font-weight: 600; }}
QLabel[role="section"] {{ color: {TEXT_DIM}; font-size: {SECONDARY_PX}px; font-weight: 600; }}
QLabel[role="error"] {{ color: {ERROR}; font-size: {SECONDARY_PX}px; }}
QLabel[role="pill"] {{
    border: 1px solid {LINE}; border-radius: 13px; padding: 2px 12px;
    color: {TEXT}; font-size: {SECONDARY_PX}px; font-weight: 600;
}}
QLabel[role="pill"][state="running"], QLabel[role="pill"][state="prepared"] {{
    border-color: {GOLD}; color: {GOLD};
}}
QLabel[role="pill"][state="failed"] {{ border-color: {ERROR}; color: {ERROR}; }}
QLabel[role="message"] {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 8px 12px;
    font-size: {SECONDARY_PX}px;
}}
QLabel[role="message"][tone="error"] {{ color: {ERROR}; }}
QFrame[role="panel"] {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 12px; }}
QFrame[role="panel"] QLabel, QFrame[role="panel"] QWidget#factsBox {{ background: transparent; }}
QFrame[role="card"] {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame[role="cardBar"] {{
    background: {RAISED}; border: none; border-bottom: 1px solid {LINE};
    border-top-left-radius: 10px; border-top-right-radius: 10px;
}}
QPushButton {{
    background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 8px;
    padding: 6px 16px;
}}
QPushButton:hover {{ border-color: {TEXT_DIM}; }}
QPushButton:focus {{ border: 2px solid {GOLD}; }}
QPushButton:disabled {{ color: #6f6b65; border-color: #262a2f; background: {SURFACE}; }}
QPushButton[role="primary"] {{
    background: {GOLD}; color: {ON_GOLD}; border: 1px solid {GOLD}; font-weight: 600;
}}
QPushButton[role="primary"]:hover {{ background: {GOLD_HOVER}; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {TEXT}; }}
QPushButton[role="primary"]:disabled {{
    background: #4a3f2a; color: #9b927f; border-color: #4a3f2a;
}}
QPushButton[role="quiet"] {{ background: transparent; border-color: transparent; }}
QPushButton[role="quiet"]:hover {{ border-color: {LINE}; }}
QPushButton[role="quiet"]:focus {{ border: 2px solid {GOLD}; }}
QPushButton[role="quiet"]:checked {{ border: 1px solid {TEXT_DIM}; }}
QLineEdit, QComboBox, QPlainTextEdit {{
    background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 8px;
    padding: 6px 10px; selection-background-color: {GOLD}; selection-color: {ON_GOLD};
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 2px solid {GOLD}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QLineEdit:disabled, QComboBox:disabled {{ color: #6f6b65; background: {SURFACE}; }}
QComboBox QAbstractItemView {{
    background: {RAISED}; color: {TEXT}; border: 1px solid {LINE};
    selection-background-color: {LINE}; selection-color: {TEXT};
}}
QPlainTextEdit#logView {{
    background: {INK}; border: none; border-radius: 0;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; font-size: {SECONDARY_PX}px;
}}
QCheckBox {{ background: transparent; spacing: 10px; }}
QCheckBox::indicator {{
    width: 20px; height: 20px; border: 1px solid {TEXT_DIM}; border-radius: 4px;
    background: {RAISED};
}}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; }}
QCheckBox:focus {{ color: {GOLD}; }}
QCheckBox:disabled {{ color: #6f6b65; }}
QListWidget#gameList {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 12px; padding: 6px;
    outline: none;
}}
QListWidget#gameList::item {{
    border-radius: 8px; padding: 8px; margin: 2px 0; color: {TEXT};
}}
QListWidget#gameList::item:hover {{ background: {RAISED}; }}
QListWidget#gameList::item:selected {{
    background: {RAISED}; color: {TEXT}; border-left: 3px solid {GOLD};
}}
QListWidget#gameList:focus {{ border: 2px solid {GOLD}; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 10px; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_DIM}; padding: 10px 18px; min-height: 20px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {GOLD}; }}
QTabBar::tab:focus {{ color: {TEXT}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: {SURFACE}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 6px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: {SURFACE}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {LINE}; border-radius: 6px; min-width: 30px; }}
"""
