"""Landscape game splash art must remain readable inside portrait cover slots."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPixmap

from gamedock.ui.art import load_cover


def test_landscape_cover_preserves_both_edges_instead_of_cropping_the_logo(qapp, tmp_path):
    source = QPixmap(400, 80)
    source.fill(Qt.GlobalColor.white)
    painter = QPainter(source)
    painter.fillRect(0, 0, 40, 80, QColor("red"))
    painter.fillRect(360, 0, 40, 80, QColor("blue"))
    painter.end()
    path = tmp_path / "wide-splash.png"
    assert source.save(str(path))
    result = load_cover(str(path), 120, 180)
    assert result is not None
    assert result.width() == 120 and result.height() == 180
    image = result.toImage()
    assert image.pixelColor(5, 90) == QColor("red")
    assert image.pixelColor(115, 90) == QColor("blue")
