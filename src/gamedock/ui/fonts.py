"""Inter, bundled under ``gamedock/assets/fonts`` from the official v4.1 release (OFL, license
beside the files).

``InterVariable.ttf`` is the typeface; PySide6 6.12 exposes it with a single "Regular" style and
does not map style-sheet weights (500/600) onto its ``wght`` axis, so the static Regular, Medium,
SemiBold and Bold cuts from the same release are bundled too: Qt resolves every requested weight
to a real cut. ``ui_font()`` returns the interface font with Inter's ``cv11 ss01 ss03`` features;
``numeric_font()`` adds tabular figures for sizes, speeds and counts. When the files are missing
the system sans is used.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONT_FILE = FONT_DIR / "InterVariable.ttf"
STATIC = ("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf")
FEATURES = ("cv11", "ss01", "ss03")
_family: str | None = None
_variable = False


def _add(path: Path) -> list[str]:
    if not path.is_file():
        return []
    font_id = QFontDatabase.addApplicationFont(str(path))
    return QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []


def family() -> str:
    """The Inter family used for the interface, or '' when it could not be loaded."""
    global _family, _variable
    if _family is None:
        variable = _add(FONT_FILE)
        static: list[str] = []
        for name in STATIC:
            static = _add(FONT_DIR / name) or static
        if static:
            _family = static[0]
        elif variable:
            _family, _variable = variable[0], True
        else:
            _family = ""
    return _family


def _features(font: QFont, tags: tuple[str, ...]) -> QFont:
    if hasattr(font, "setFeature"):
        for tag in tags:
            font.setFeature(QFont.Tag(tag), 1)
    return font


def ui_font(pixel_size: int = 14) -> QFont:
    font = QFont()
    name = family()
    if name:
        font.setFamilies([name, "Inter Variable", "Noto Sans", "DejaVu Sans"])
    font.setPixelSize(pixel_size)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return _features(font, FEATURES)


def px_font(pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = ui_font(pixel_size)
    font.setWeight(weight)
    if _variable and hasattr(font, "setVariableAxis"):
        font.setVariableAxis(QFont.Tag("wght"), float(int(weight)))
    return font


def numeric_font(pixel_size: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    return _features(px_font(pixel_size, weight), ("tnum",))
