"""Render the real GameDock widgets offscreen from fixture data; no network, no game execution.

Every record is a fixture written to ``<output>/fixture.json`` with ``"fixture": true``.
Catalog pictures are generated flat placeholders labelled FIXTURE. The library may reuse one
local cover path read-only (``--cover``) so the selected strip shows real artwork.

    QT_QPA_PLATFORM=offscreen PYTHONPATH=src python docs/visual-ui-preview.py \\
        --output "$TMPDIR/preview" --cover /path/to/Splash.bmp
"""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QWidget

from gamedock.ui.window import MainWindow

SIZES = ((1100, 740), (1440, 900), (1920, 1080))
TITLES = ["Pentacore", "Azure Striker Gunvolt", "Children of the Sun", "Lumen Drift",
          "Harbor of Embers", "Quiet Orbit", "Copper Valley Rally", "Night Shift Express",
          "Granite Hollow", "Tidebreak", "Wild Signal", "Paper Lantern Tales"]


def fixture_image(path: Path, width: int, height: int, hue: int, text: str) -> str:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor.fromHsv(hue % 360, 90, 120))
    painter = QPainter(image)
    font = QFont()
    font.setPixelSize(max(14, height // 7))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#ebe8e2"))
    painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter,
                     f"{text}\nFIXTURE")
    painter.end()
    image.save(str(path))
    return str(path)


class FixtureLibrary:
    def __init__(self, data_dir: Path, games: list[dict]) -> None:
        self.data_dir = data_dir
        self.games = {g["id"]: g for g in games}

    def list_games(self) -> list[dict]:
        return [dict(g) for g in self.games.values()]

    def get_game(self, game_id: str) -> dict:
        return dict(self.games[game_id])

    def list_runtimes(self) -> list[dict]:
        return [{"id": "proton-11", "name": "Proton 11.0", "available": True}]

    def game_status(self, game_id: str) -> dict:
        return {"game_id": game_id, "status": self.games[game_id]["status"], "pid": None,
                "exit_code": None, "log_path": "", "message": ""}

    def add_game(self, values: dict) -> dict:
        game = make_game(values["name"], values["exe"])
        self.games[game["id"]] = game
        return dict(game)


class FixtureCatalog:
    """The frozen CatalogService shapes plus artwork(); everything is local fixture data."""

    def __init__(self, entries: list[dict], jobs: list[dict], art_dir: Path) -> None:
        self.entries = {e["id"]: e for e in entries}
        self.order = [e["id"] for e in entries]
        self.jobs = jobs
        self.art_dir = art_dir

    def stats(self) -> dict:
        return {"indexed": 81234, "last_sync": "2026-11-02T10:00:00", "complete": True}

    def search(self, query: str = "", limit: int = 80, offset: int = 0) -> dict:
        found = [dict(self.entries[i]) for i in self.order
                 if query.casefold() in self.entries[i]["title"].casefold()]
        return {"items": found[offset:offset + limit], "matched": len(found),
                "indexed": 81234, "next_offset": None}

    def details(self, entry_id: str, cancel=None) -> dict:
        entry = self.entries[entry_id]
        entry.update(details_loaded=True, title_verified=True, links=[
            {"url": "https://pixeldrain.com/u/fixture", "label": "Pixeldrain",
             "host": "pixeldrain.com", "automatic": True},
            {"url": "https://gofile.io/d/fixture", "label": "Gofile", "host": "gofile.io",
             "automatic": False}])
        return dict(entry)

    def artwork(self, entry_id: str, *, screenshots: bool = False, cancel=None) -> dict:
        entry = self.entries[entry_id]
        index = self.order.index(entry_id)
        entry["cover_path"] = fixture_image(self.art_dir / f"cover-{index}.png", 640, 360,
                                            index * 29, entry["title"])
        entry["description"] = "Fixture summary text for layout measurement only."
        if screenshots:
            entry["screenshot_paths"] = [
                fixture_image(self.art_dir / f"shot-{index}-{n}.png", 480, 270,
                              index * 29 + 40 * (n + 1), f"Shot {n + 1}") for n in range(3)]
        return dict(entry)

    def list_jobs(self) -> list[dict]:
        return [dict(j) for j in self.jobs]


def make_game(name: str, exe: str, **extra) -> dict:
    game = {"id": str(uuid.uuid4()), "name": name, "exe": exe, "platform": "windows",
            "working_dir": str(Path(exe).parent), "args": [], "engine": "unreal",
            "fullscreen": True, "renderer": "dx12", "runtime_id": "auto", "app_id": "",
            "prefix_path": "/fixture/prefix", "userdata_path": "/fixture/user",
            "writable_game_dir": False, "cover_path": "", "status": "new", "last_error": ""}
    game.update(extra)
    return game


def job(entry: dict, status: str, **extra) -> dict:
    record = {"id": str(uuid.uuid4()), "entry_id": entry["id"], "title": entry["title"],
              "source_url": entry["url"], "mirror_url": "https://pixeldrain.com/u/fixture",
              "status": status, "bytes_done": 0, "bytes_total": None, "archive_path": "",
              "extracted_dir": "", "executables": [], "game_id": "", "sha256": "", "error": ""}
    record.update(extra)
    return record


def pump(app: QApplication, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def geometry(window: QWidget) -> list[dict]:
    rows = []
    for widget in window.findChildren(QWidget):
        if widget.objectName() and widget.isVisible():
            pos = widget.mapTo(window, widget.rect().topLeft())
            text = widget.text() if isinstance(widget, (QLabel, QPushButton)) else ""
            rows.append({"name": widget.objectName(), "class": type(widget).__name__,
                         "rect": [pos.x(), pos.y(), widget.width(), widget.height()],
                         "font_px": widget.font().pixelSize(), "text": text[:80]})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path,
                        default=Path(os.environ.get("TMPDIR", "/tmp")) / "gamedock-preview")
    parser.add_argument("--cover", default="", help="optional local cover read-only")
    args = parser.parse_args()
    out = args.output
    art_dir = out / "fixture-art"
    art_dir.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])

    cover = args.cover if args.cover and Path(args.cover).is_file() else ""
    single = [make_game("Satisfactory (local)", "/fixture/FactoryGameSteam.exe",
                        cover_path=cover)]
    many = single + [make_game(title, f"/fixture/{n}/Game.exe", platform="windows",
                               status=("prepared" if n % 3 == 0 else "new"),
                               cover_path=fixture_image(art_dir / f"game-{n}.png", 640, 360,
                                                        n * 31, title))
                     for n, title in enumerate(TITLES[:9])]
    entries = [{"id": f"fixture-{n}", "url": f"https://example.invalid/fixture-{n}/",
                "title": title, "title_verified": False, "lastmod": "2026-10-30",
                "details_loaded": False, "links": []} for n, title in enumerate(TITLES)]
    jobs = [job(entries[0], "downloaded", bytes_done=7_340_032, bytes_total=7_340_032,
                archive_path="/fixture/a.zip"),
            job(entries[1], "ready", bytes_done=4_194_304, bytes_total=4_194_304,
                extracted_dir="/fixture/out", executables=["/fixture/out/Game.exe"]),
            job(entries[2], "cancelled", bytes_done=1_048_576, bytes_total=4_194_304),
            job(entries[3], "failed", error="503 del host", archive_path="/fixture/c.zip")]
    (out / "fixture.json").write_text(json.dumps(
        {"fixture": True, "note": "Synthetic preview records; not user data.",
         "library_single": single, "library_many": many, "catalog": entries, "jobs": jobs},
        indent=2, ensure_ascii=False))

    report = []
    for width, height in SIZES:
        for scene in ("library-single", "library-many", "catalog", "downloads"):
            games = single if scene == "library-single" else many
            service = FixtureLibrary(out, [dict(g) for g in games])
            catalog = FixtureCatalog([dict(e) for e in entries], [dict(j) for j in jobs],
                                     art_dir)
            window = MainWindow(service)
            window.catalog_service_factory = lambda catalog=catalog: catalog
            window.resize(width, height)
            window.show()
            pump(app, 0.3)
            if scene == "catalog":
                window.catalog_nav.click()
                pump(app, 0.6)
                panel = window.catalog_panel
                panel.result_list.setCurrentRow(0)
                pump(app, 0.6)
                combo = panel.findChild(QComboBox, "catalogMirrorCombo")
                combo.setCurrentIndex(0)
                pump(app, 0.3)
            elif scene == "downloads":
                window.downloads_nav.click()
                pump(app, 0.6)
                window.catalog_panel.job_list.setCurrentRow(1)
                pump(app, 0.2)
            path = out / f"{scene}-{width}x{height}.png"
            assert window.grab().save(str(path))
            report.append({"scene": scene, "size": [width, height], "capture": str(path),
                           "widgets": geometry(window)})
            window.close()
            pump(app, 0.2)
    (out / "geometry.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps({"captures": [r["capture"] for r in report],
                      "geometry": str(out / "geometry.json")}, indent=2))


if __name__ == "__main__":
    main()
