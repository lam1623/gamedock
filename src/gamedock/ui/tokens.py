"""Design tokens for the redesign (docs/redesign-contract.md, "Visual identity").

Graphite surfaces, one violet accent, white selection and focus, state colours for dots and
failure text only. Spacing sits on a 4 px grid; radii are 8/12/16. Every colour, size and
radius used by the interface comes from here, so the style sheet and the painters agree.
"""

from __future__ import annotations

# surfaces, darkest to lightest
BG = "#1a1b1f"
PANEL = "#1f2025"
SURFACE = "#26272d"
ELEVATED = "#2e2f36"
RAISED = "#3b3c44"

# hairlines: white at 7 % (default) and 12 % (strong); opaque twins for painting on BG
LINE_RGBA = "rgba(255, 255, 255, 18)"
LINE_STRONG_RGBA = "rgba(255, 255, 255, 31)"
LINE = "#2b2c30"
LINE_STRONG = "#36373b"

# text
TEXT = "#f2f2f5"
TEXT_2 = "#a9aab3"
TEXT_3 = "#70717b"

# the one accent, and the gradient reserved for the primary action and progress fills
ACCENT = "#958bff"
GRAD_A = "#6f63e8"
GRAD_B = "#9f58d0"
GRAD_A_HOVER = "#7d72ee"
GRAD_B_HOVER = "#ab68da"
ON_ACCENT = "#ffffff"

# selection and focus are white, never the accent
SELECT_FILL_RGBA = "rgba(255, 255, 255, 20)"  # 8 %
HOVER_FILL_RGBA = "rgba(255, 255, 255, 10)"  # 4 %
FOCUS = "#ffffff"

# state colours: dots and failure text only
OK = "#4ade80"
FAIL = "#f87171"

# radii and spacing
RADIUS_S = 8
RADIUS_M = 12
RADIUS_L = 16
SPACE = 4  # the grid unit


def sp(units: int) -> int:
    """``units`` steps of the 4 px grid."""
    return units * SPACE


# type scale (px) and weights
TITLE_PX = 26
HERO_TITLE_PX = 40
SECTION_PX = 15
BODY_PX = 14
BODY_L_PX = 15
SECONDARY_PX = 13
CAPTION_PX = 12

# shell
SIDEBAR_W = 232
TOPBAR_H = 72
CONTROL_H = 36
PRIMARY_H = 44
SEARCH_H = 44

# card geometry: 2:3 portrait covers, about 176 x 264 at 1440 x 900
CARD_MIN_W = 160
CARD_MAX_W = 200
CARD_GAP = 8  # between cells; the ring margin adds 2 x 4 px of visible gap
CARD_ROW_GAP = 18
COVER_RATIO = 1.5

GRADIENT_QSS = (f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {GRAD_A}, stop:1 {GRAD_B})")
GRADIENT_HOVER_QSS = (
    f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {GRAD_A_HOVER}, stop:1 {GRAD_B_HOVER})")
