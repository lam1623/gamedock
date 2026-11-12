"""The one Qt style sheet, built from :mod:`gamedock.ui.tokens`.

The legacy constant names (``INK``, ``GOLD``...) stay as aliases of the new tokens so the
dialogs written before the redesign pick up the new identity without a second palette: ``GOLD``
is now the violet accent.
"""

from __future__ import annotations

from gamedock.ui import tokens as t

# --- legacy aliases (read by dialogs.py, art.py) --------------------------------
INK = t.BG
SURFACE = t.PANEL
RAISED = t.SURFACE
LINE = t.LINE_STRONG
TEXT = t.TEXT
TEXT_DIM = t.TEXT_2
TEXT_FAINT = t.TEXT_3
GOLD = t.ACCENT
GOLD_HOVER = t.ACCENT
GOLD_MUTED = t.TEXT_2
ERROR = t.FAIL

SIDEBAR_W = t.SIDEBAR_W
CONTEXT_H = t.TOPBAR_H
BODY_PX = t.BODY_PX
SECONDARY_PX = t.SECONDARY_PX
CONTROL_H = t.CONTROL_H
PRIMARY_H = t.PRIMARY_H

STYLE_SHEET = f"""
QWidget {{
    background: {t.BG};
    color: {t.TEXT};
}}
QToolTip {{
    background: {t.ELEVATED}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG};
    border-radius: 6px; padding: 6px 8px; font-size: {t.SECONDARY_PX}px;
}}
QLabel {{ background: transparent; }}
QLabel[role="secondary"] {{ color: {t.TEXT_2}; font-size: {t.SECONDARY_PX}px; }}
QLabel[role="muted"] {{ color: {t.TEXT_3}; font-size: {t.SECONDARY_PX}px; }}
QLabel[role="caption"] {{ color: {t.TEXT_3}; font-size: {t.CAPTION_PX}px; }}
QLabel[role="title"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="heading"], QLabel[role="pageTitle"] {{ font-size: {t.TITLE_PX}px; font-weight: 600; }}
QLabel[role="section"] {{ color: {t.TEXT}; font-size: {t.SECTION_PX}px; font-weight: 600; }}
QLabel[role="error"] {{ color: {t.FAIL}; font-size: {t.SECONDARY_PX}px; }}
QLabel[role="pill"] {{
    border: 1px solid {t.LINE_STRONG}; border-radius: 11px; padding: 2px 10px;
    color: {t.TEXT_2}; font-size: {t.CAPTION_PX}px; font-weight: 600;
}}
QLabel[role="pill"][state="running"], QLabel[role="pill"][state="prepared"] {{
    color: {t.TEXT}; border-color: {t.TEXT_3};
}}
QLabel[role="pill"][state="failed"] {{ border-color: {t.FAIL}; color: {t.FAIL}; }}
QLabel[role="message"] {{
    background: {t.PANEL}; border: 1px solid {t.LINE_STRONG}; border-radius: {t.RADIUS_S}px;
    padding: 8px 12px; font-size: {t.SECONDARY_PX}px;
}}
QLabel[role="message"][tone="error"] {{ color: {t.FAIL}; }}
QLabel[role="chip"] {{
    color: {t.TEXT_2}; border: 1px solid {t.LINE_STRONG}; border-radius: 12px; padding: 2px 10px;
    font-size: {t.CAPTION_PX}px;
}}
QLabel[role="badgeAccent"] {{
    color: {t.ON_ACCENT}; background: {t.ACCENT}; border-radius: 9px; padding: 1px 8px;
    font-size: {t.CAPTION_PX}px; font-weight: 600;
}}
QFrame[role="panel"] {{ background: {t.PANEL}; border: 1px solid {t.LINE_RGBA}; border-radius: {t.RADIUS_M}px; }}
QFrame[role="panel"] QLabel, QFrame[role="panel"] QWidget#factsBox {{ background: transparent; }}
QFrame[role="card"] {{ background: {t.PANEL}; border: 1px solid {t.LINE_STRONG}; border-radius: {t.RADIUS_M}px; }}
QFrame[role="card"] QLabel {{ background: transparent; }}
QFrame[role="cardBar"] {{
    background: {t.SURFACE}; border: none; border-bottom: 1px solid {t.LINE_STRONG};
    border-top-left-radius: {t.RADIUS_M}px; border-top-right-radius: {t.RADIUS_M}px;
}}
QFrame[role="row"] {{ background: {t.PANEL}; border: 1px solid {t.LINE_RGBA}; border-radius: {t.RADIUS_M}px; }}
QFrame[role="row"] QLabel, QFrame[role="row"] QWidget[role="clear"] {{ background: transparent; }}
QWidget[role="clear"] {{ background: transparent; }}

QPushButton, QToolButton {{
    background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG};
    border-radius: {t.RADIUS_S}px; padding: 6px 14px; font-size: {t.BODY_PX}px; font-weight: 500;
}}
QPushButton:hover, QToolButton:hover {{ background: {t.ELEVATED}; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton:disabled, QToolButton:disabled {{
    color: {t.TEXT_3}; background: {t.PANEL}; border-color: {t.LINE};
}}
QPushButton::menu-indicator, QToolButton::menu-indicator {{ image: none; width: 0; }}
QPushButton[role="primary"] {{
    background: {t.GRADIENT_QSS}; color: {t.ON_ACCENT}; border: 1px solid transparent;
    font-weight: 600; padding: 6px 22px;
}}
QPushButton[role="primary"]:hover {{ background: {t.GRADIENT_HOVER_QSS}; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="primary"]:disabled {{
    background: {t.ELEVATED}; color: {t.TEXT_3}; border-color: transparent;
}}
QPushButton[role="glass"] {{
    background: rgba(26, 27, 31, 150); color: {t.TEXT}; border: 1px solid {t.LINE_STRONG_RGBA};
}}
QPushButton[role="glass"]:hover {{ background: rgba(46, 47, 54, 200); }}
QPushButton[role="glass"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="quiet"], QToolButton[role="quiet"] {{
    background: transparent; border-color: transparent; color: {t.TEXT_2};
}}
QPushButton[role="quiet"]:hover, QToolButton[role="quiet"]:hover {{
    background: {t.HOVER_FILL_RGBA}; color: {t.TEXT};
}}
QPushButton[role="quiet"]:focus, QToolButton[role="quiet"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="quiet"]:checked {{ color: {t.TEXT}; background: {t.SELECT_FILL_RGBA}; }}
QPushButton[role="link"] {{
    background: transparent; border: none; color: {t.ACCENT}; padding: 0 2px; font-weight: 500;
}}
QPushButton[role="link"]:hover {{ color: {t.TEXT}; }}
QPushButton[role="link"]:focus {{ border: 1px solid {t.FOCUS}; }}
QPushButton[role="chip"] {{
    background: transparent; color: {t.TEXT_2}; border: 1px solid {t.LINE_STRONG};
    border-radius: 16px; padding: 4px 14px; font-size: {t.SECONDARY_PX}px;
}}
QPushButton[role="chip"]:hover {{ color: {t.TEXT}; background: {t.HOVER_FILL_RGBA}; }}
QPushButton[role="chip"]:checked {{
    color: {t.TEXT}; background: {t.SELECT_FILL_RGBA}; border-color: {t.TEXT_3};
}}
QPushButton[role="chip"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="chip"]:disabled {{ color: {t.TEXT_3}; background: transparent; border-color: {t.LINE}; }}
QPushButton[role="icon"], QToolButton[role="icon"] {{
    background: transparent; border: 1px solid transparent; border-radius: {t.RADIUS_S}px; padding: 6px;
}}
QPushButton[role="icon"]:hover, QToolButton[role="icon"]:hover {{ background: {t.HOVER_FILL_RGBA}; }}
QPushButton[role="icon"]:focus, QToolButton[role="icon"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="pill"] {{
    background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG};
    border-radius: 16px; padding: 4px 12px; text-align: left; font-size: {t.SECONDARY_PX}px;
    font-weight: 600;
}}
QPushButton[role="pill"]:hover {{ background: {t.ELEVATED}; }}
QPushButton[role="pill"]:focus {{ border: 2px solid {t.FOCUS}; }}

QLineEdit, QComboBox, QPlainTextEdit, QSpinBox {{
    background: {t.SURFACE}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG};
    border-radius: {t.RADIUS_S}px; padding: 6px 10px;
    selection-background-color: {t.RAISED}; selection-color: {t.TEXT};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: {t.RAISED}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border: 2px solid {t.FOCUS}; }}
QLineEdit[role="search"] {{
    background: {t.PANEL}; border-radius: {t.RADIUS_M}px; padding: 6px 12px 6px 38px;
    font-size: {t.BODY_L_PX}px;
}}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: none; width: 0; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {t.TEXT_3}; background: {t.PANEL}; }}
QComboBox QAbstractItemView {{
    background: {t.ELEVATED}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG}; outline: none;
    selection-background-color: {t.RAISED}; selection-color: {t.TEXT}; padding: 4px;
}}
QPlainTextEdit#logView {{
    background: {t.BG}; border: none; border-radius: 0;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace; font-size: {t.SECONDARY_PX}px;
}}
QCheckBox {{ background: transparent; spacing: 10px; }}
QCheckBox::indicator {{
    width: 18px; height: 18px; border: 1px solid {t.TEXT_3}; border-radius: 5px;
    background: {t.SURFACE};
}}
QCheckBox::indicator:checked {{ background: {t.TEXT}; border-color: {t.TEXT}; }}
QTreeView::indicator {{
    width: 16px; height: 16px; border: 1px solid {t.TEXT_3}; border-radius: 4px;
    background: {t.SURFACE};
}}
QTreeView::indicator:checked {{ background: {t.TEXT}; border-color: {t.TEXT}; }}
QCheckBox:focus {{ color: {t.TEXT}; }}
QCheckBox:disabled {{ color: {t.TEXT_3}; }}
QTabWidget::pane {{ border: 1px solid {t.LINE_STRONG}; border-radius: {t.RADIUS_M}px; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {t.TEXT_2}; padding: 10px 18px; min-height: 20px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {t.TEXT}; border-bottom: 2px solid {t.TEXT}; }}
QTabBar::tab:focus {{ color: {t.TEXT}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QMenu {{
    background: {t.ELEVATED}; color: {t.TEXT}; border: 1px solid {t.LINE_STRONG};
    border-radius: 10px; padding: 6px;
}}
QMenu::item {{ padding: 8px 18px 8px 12px; border-radius: 6px; background: transparent; }}
QMenu::item:selected {{ background: {t.SELECT_FILL_RGBA}; }}
QMenu::item:disabled {{ color: {t.TEXT_3}; }}
QMenu::separator {{ height: 1px; background: {t.LINE_STRONG}; margin: 5px 6px; }}
QMenu::icon {{ padding-left: 6px; }}
QMessageBox, QDialog {{ background: {t.PANEL}; }}

QFrame#sideNav {{ background: {t.PANEL}; border: none; border-right: 1px solid {t.LINE_RGBA}; }}
QFrame#sideNav QLabel {{ background: transparent; }}
QLabel#brandName {{ font-size: 17px; font-weight: 700; color: {t.TEXT}; }}
QPushButton[role="nav"] {{
    background: transparent; color: {t.TEXT_2}; border: 2px solid transparent;
    border-radius: {t.RADIUS_S}px; text-align: left; padding: 6px 10px; font-size: {t.BODY_L_PX}px;
    font-weight: 500;
}}
QPushButton[role="nav"]:hover {{ background: {t.HOVER_FILL_RGBA}; color: {t.TEXT}; }}
QPushButton[role="nav"]:checked {{ background: {t.SELECT_FILL_RGBA}; color: {t.TEXT}; font-weight: 600; }}
QPushButton[role="nav"]:focus {{ border: 2px solid {t.FOCUS}; }}
QPushButton[role="navQuiet"] {{
    background: transparent; color: {t.TEXT_2}; border: 2px solid transparent;
    border-radius: {t.RADIUS_S}px; text-align: left; padding: 6px 10px;
}}
QPushButton[role="navQuiet"]:hover {{ background: {t.HOVER_FILL_RGBA}; color: {t.TEXT}; }}
QPushButton[role="navQuiet"]:focus {{ border: 2px solid {t.FOCUS}; }}
QLabel#downloadsBadge {{
    background: {t.RAISED}; color: {t.TEXT}; border-radius: 9px; padding: 0 6px;
    font-size: {t.CAPTION_PX}px; font-weight: 700;
}}
QFrame#contextBar {{ background: transparent; border: none; }}
QLabel#viewTitle {{ font-size: {t.TITLE_PX}px; font-weight: 600; }}
QLabel#detailName {{ font-size: {t.HERO_TITLE_PX}px; font-weight: 700; }}
QLabel#detailFacts {{ color: {t.TEXT_2}; font-size: {t.SECONDARY_PX}px; }}
QLabel#detailStatus {{ font-size: {t.BODY_PX}px; font-weight: 600; }}
QWidget#heroInfo {{ background: transparent; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget#gameList, QListWidget#catalogGrid {{
    background: transparent; border: none; padding: 0; outline: none;
}}
QListWidget#gameList:focus, QListWidget#catalogGrid:focus {{
    border: none;
}}
QProgressBar {{ background: {t.SURFACE}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {t.GRADIENT_QSS}; border-radius: 2px; }}
QProgressBar[role="thin"] {{ background: {t.SURFACE}; border: none; border-radius: 2px; }}
QProgressBar[role="thin"]::chunk {{ background: {t.GRADIENT_QSS}; border-radius: 2px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.RAISED}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t.TEXT_3}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.RAISED}; border-radius: 3px; min-width: 30px; }}

QFrame#settingsNav {{ background: {t.BG}; border: none; border-right: 1px solid {t.LINE_RGBA}; }}
QFrame[role="settingsCard"] {{
    background: {t.SURFACE}; border: 1px solid {t.LINE_RGBA}; border-radius: {t.RADIUS_M}px;
}}
QFrame[role="settingsCard"] QLabel, QFrame[role="settingsCard"] QWidget[role="clear"] {{
    background: transparent;
}}
QFrame[role="hairline"] {{ background: {t.LINE_RGBA}; border: none; max-height: 1px; min-height: 1px; }}
"""

# --- #14 ---
# Me gusta / Me encanta: muted glass squares; the set mark takes the selected style (white 8 % fill and the
# strong hairline), never the accent.
STYLE_SHEET += f"""
QPushButton[role="mark"] {{
    background: rgba(26, 27, 31, 150); border: 1px solid {t.LINE_STRONG_RGBA}; border-radius: {t.RADIUS_S}px;
    padding: 0;
}}
QPushButton[role="mark"]:hover {{ background: rgba(46, 47, 54, 200); }}
QPushButton[role="mark"]:checked {{ background: {t.SELECT_FILL_RGBA}; border-color: {t.TEXT_3}; }}
QPushButton[role="mark"]:focus {{ border: 2px solid {t.FOCUS}; }}
"""
