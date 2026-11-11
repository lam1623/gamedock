"""Build the icon review: SVG sources, librsvg and Qt renders, review sheets, index.html and viewer.html.

Run from the repo root:
  QT_QPA_PLATFORM=offscreen /home/lino/.venv/bin/python docs/design/2026-11-10-icon/build.py
librsvg renders go through /usr/bin/python3 (raster_rsvg.py); the sidebar mark goes through QtSvg, the
renderer the app itself uses. Nothing here opens a window.
"""
from __future__ import annotations

import html
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from directions import DIRECTIONS  # noqa: E402

ROOT = HERE.parents[2]
FONTS = ROOT / "src/gamedock/assets/fonts"
SIZES = (16, 24, 32, 48, 64, 128, 256)
SMALL = (16, 24, 32)
ORDER = ("shelf", "dock", "pad", "grid")
RECOMMENDED = "grid"
STATES = (
    ("sizes-dark", "Sizes, dark panel"),
    ("sizes-light", "Sizes, light panel"),
    ("dock", "Dock and app grid"),
    ("sidebar", "Sidebar mark, 28 px"),
)
DARK, LIGHT = (26, 27, 31), (246, 246, 248)
TEXT_D, TEXT_L = (169, 170, 179), (90, 91, 100)


def font(size: int, weight: str = "Medium") -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"Inter-{weight}.ttf"), size)


def write_sources() -> None:
    for key in ORDER:
        d = HERE / key
        (d / "png").mkdir(parents=True, exist_ok=True)
        (d / f"{key}.svg").write_text(DIRECTIONS[key]["full"], encoding="utf-8")
        (d / f"{key}-small.svg").write_text(DIRECTIONS[key]["small"], encoding="utf-8")
        if "tiny" in DIRECTIONS[key]:
            (d / f"{key}-16.svg").write_text(DIRECTIONS[key]["tiny"], encoding="utf-8")
    write_placeholders()


def write_placeholders() -> None:
    """Three neutral dock neighbours: no brand, grey tiles with a plain shape each."""
    shapes = (
        '<circle cx="128" cy="128" r="56" fill="#c9cad1"/>',
        '<path d="M128 66 L192 186 H64 Z" fill="#c9cad1"/>',
        '<rect x="74" y="74" width="108" height="108" rx="18" fill="#c9cad1"/>',
    )
    tones = ("#5b6270", "#6d6458", "#4f6a63")
    out = HERE / "placeholders"
    out.mkdir(exist_ok=True)
    for i, (shape, tone) in enumerate(zip(shapes, tones, strict=True)):
        (out / f"p{i}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
            f'<rect x="16" y="16" width="224" height="224" rx="52" fill="{tone}"/>{shape}</svg>\n',
            encoding="utf-8",
        )


def source(key: str, size: int) -> Path:
    """The SVG drawn for one size: the 16 px mark, the small mark up to 32 px, else the full mark."""
    d = HERE / key
    if size <= 16 and (d / f"{key}-16.svg").is_file():
        return d / f"{key}-16.svg"
    return d / (f"{key}-small.svg" if size <= 32 else f"{key}.svg")


def rasterize() -> None:
    args: list[str] = []
    for key in ORDER:
        d = HERE / key
        for size in SIZES:
            args += [str(source(key, size)), str(size), str(d / "png" / f"{size}.png")]
        for size in SMALL:  # the full mark at small sizes, to show why the small mark exists
            args += [str(d / f"{key}.svg"), str(size), str(d / "png" / f"full-{size}.png")]
        args += [str(d / f"{key}.svg"), "96", str(d / "png" / "96.png")]
        args += [str(d / f"{key}.svg"), "128", str(d / "png" / "dock-128.png")]
    for i in range(3):
        src = HERE / "placeholders" / f"p{i}.svg"
        for size in (64, 128):
            args += [str(src), str(size), str(HERE / "placeholders" / f"p{i}-{size}.png")]
    subprocess.run(["/usr/bin/python3", str(HERE / "raster_rsvg.py"), *args], check=True)


QT_SCRIPT = r"""
import sys
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication(["icon-review"])
for svg, size, out in zip(sys.argv[1::3], sys.argv[2::3], sys.argv[3::3]):
    size = int(size)
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(svg).render(painter, QRectF(0, 0, size, size))
    painter.end()
    image.save(out)
"""


def qt_render() -> None:
    args: list[str] = []
    for key in ORDER:
        d = HERE / key
        for size in (28, 56, 72, 144):
            args += [str(source(key, size)), str(size), str(d / "png" / f"qt-{size}.png")]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    subprocess.run([sys.executable, "-c", QT_SCRIPT, *args], check=True, env=env)


def zoom(img: Image.Image, factor: int) -> Image.Image:
    return img.resize((img.width * factor, img.height * factor), Image.Resampling.NEAREST)


def sizes_sheet(key: str, bg: tuple, fg: tuple) -> Image.Image:
    d = HERE / key / "png"
    sheet = Image.new("RGB", (1400, 760), bg)
    draw = ImageDraw.Draw(sheet)
    draw.text((40, 28), f"{DIRECTIONS[key]['name']}   1:1 pixels", font=font(22, "SemiBold"), fill=fg)
    x = 40
    for size in SIZES:
        icon = Image.open(d / f"{size}.png").convert("RGBA")
        sheet.paste(icon, (x, 330 - size), icon)
        draw.text((x, 350), f"{size}", font=font(15), fill=fg)
        x += size + 48
    draw.text((40, 410), "16, 24 and 32 at 4x: small mark (left), full mark scaled down (right)",
              font=font(17), fill=fg)
    x = 40
    for size in SMALL:
        for variant in (f"{size}.png", f"full-{size}.png"):
            icon = zoom(Image.open(d / variant).convert("RGBA"), 4)
            sheet.paste(icon, (x, 450), icon)
            x += icon.width + 18
        x += 40
    return sheet


def dock_sheet(key: str) -> Image.Image:
    d = HERE / key / "png"
    ph = HERE / "placeholders"
    sheet = Image.new("RGB", (1400, 760), (52, 54, 62))
    draw = ImageDraw.Draw(sheet)
    # A soft neutral wallpaper so the dock reads as a dock.
    for y in range(760):
        t = y / 760
        draw.line([(0, y), (1400, y)], fill=(int(70 - 30 * t), int(66 - 26 * t), int(84 - 30 * t)))
    draw.text((40, 28), f"{DIRECTIONS[key]['name']}   dock at 64 px (48 at his 133 %), app grid at 128",
              font=font(22, "SemiBold"), fill=(230, 230, 236))
    # Dark dock, as Ubuntu Dock draws it on Yaru-dark.
    icons = [Image.open(ph / f"p{i}-64.png").convert("RGBA") for i in range(3)]
    icons.insert(2, Image.open(d / "64.png").convert("RGBA"))
    for row, (dock_bg, dot) in enumerate((((18, 18, 20, 220), (240, 240, 244)),
                                          ((246, 246, 248, 235), (40, 40, 46)))):
        y0 = 90 + row * 130
        layer = Image.new("RGBA", sheet.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).rounded_rectangle((40, y0, 40 + 4 * 84 + 24, y0 + 96), 20, fill=dock_bg)
        sheet.paste(layer, (0, 0), layer)
        for i, icon in enumerate(icons):
            x = 52 + i * 84
            sheet.paste(icon, (x + 10, y0 + 12), icon)
            if i == 2:
                ImageDraw.Draw(sheet).ellipse((x + 39, y0 + 84, x + 45, y0 + 90), fill=dot)
    # App grid tile, with the shell's label under the icon.
    grid = [Image.open(ph / f"p{i}-128.png").convert("RGBA") for i in range(3)]
    grid.insert(1, Image.open(d / "dock-128.png").convert("RGBA"))
    labels = ("Files", "GameDock", "Music", "Notes")
    for i, icon in enumerate(grid):
        x = 520 + (i % 2) * 220 + (i // 2) * 440
        y = 110
        sheet.paste(icon, (x, y), icon)
        w = draw.textlength(labels[i], font=font(18))
        draw.text((x + 64 - w / 2, y + 140), labels[i], font=font(18), fill=(236, 236, 240))
    # Alt+Tab switcher row at 96 px.
    sw_y = 420
    layer = Image.new("RGBA", sheet.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((40, sw_y, 40 + 4 * 130 + 30, sw_y + 170), 24,
                                            fill=(30, 30, 34, 235))
    sheet.paste(layer, (0, 0), layer)
    sw = [Image.open(ph / f"p{i}-128.png").convert("RGBA").resize((96, 96), Image.Resampling.LANCZOS)
          for i in range(3)]
    sw.insert(0, Image.open(d / "96.png").convert("RGBA"))
    for i, icon in enumerate(sw):
        x = 70 + i * 130
        if i == 0:
            ImageDraw.Draw(sheet).rounded_rectangle((x - 12, sw_y + 18, x + 108, sw_y + 152), 16,
                                                    fill=(60, 60, 66))
        sheet.paste(icon, (x, sw_y + 26), icon)
    draw.text((60, sw_y + 128), "GameDock", font=font(16), fill=(236, 236, 240))
    draw.text((40, sw_y + 190), "Alt+Tab at 96 px", font=font(16), fill=(200, 200, 206))
    return sheet


def sidebar_sheet(key: str) -> Image.Image:
    d = HERE / key / "png"
    sheet = Image.new("RGB", (1400, 760), (26, 27, 31))
    draw = ImageDraw.Draw(sheet)
    draw.text((40, 28), f"{DIRECTIONS[key]['name']}   sidebar mark through QtSvg: 28 px at 1x and 2x, 72 px empty page",
              font=font(22, "SemiBold"), fill=(230, 230, 236))
    for col, (scale, mark) in enumerate(((1, "qt-28.png"), (2, "qt-56.png"))):
        x0, y0 = 40 + col * 420, 90
        w, h = 248 * scale, 200 * scale
        draw.rectangle((x0, y0, x0 + w, y0 + h), fill=(31, 32, 37))
        icon = Image.open(d / mark).convert("RGBA")
        sheet.paste(icon, (x0 + 22 * scale, y0 + 20 * scale), icon)
        draw.text((x0 + 60 * scale, y0 + 23 * scale), "GameDock", font=font(17 * scale, "Bold"),
                  fill=(242, 242, 245))
        for i, label in enumerate(("Biblioteca", "Catálogo", "Descargas")):
            draw.text((x0 + 22 * scale, y0 + (76 + i * 34) * scale), label, font=font(15 * scale),
                      fill=(169, 170, 179))
        draw.text((x0, y0 + h + 12), f"{scale}x", font=font(15), fill=(169, 170, 179))
    big = Image.open(d / "qt-144.png").convert("RGBA")
    sheet.paste(Image.open(d / "qt-72.png").convert("RGBA"), (60, 600), Image.open(d / "qt-72.png").convert("RGBA"))
    sheet.paste(big, (170, 570), big)
    draw.text((60, 724), "72 px at 1x and 2x (empty library)", font=font(15), fill=(169, 170, 179))
    return sheet


def compare_sheet() -> Image.Image:
    sheet = Image.new("RGB", (1400, 840), DARK)
    draw = ImageDraw.Draw(sheet)
    draw.text((40, 24), "All four directions, 16 to 128 px, dark and light", font=font(22, "SemiBold"),
              fill=(230, 230, 236))
    for half, bg in enumerate((DARK, LIGHT)):
        x_off = half * 700
        draw.rectangle((x_off, 70, x_off + 700, 840), fill=bg)
        for row, key in enumerate(ORDER):
            y = 86 + row * 186
            fg = TEXT_D if half == 0 else TEXT_L
            label = DIRECTIONS[key]["name"] + ("  (recommended)" if key == RECOMMENDED else "")
            draw.text((x_off + 30, y), label, font=font(16, "SemiBold"), fill=fg)
            x = x_off + 30
            for size in (16, 24, 32, 48, 64, 128):
                icon = Image.open(HERE / key / "png" / f"{size}.png").convert("RGBA")
                sheet.paste(icon, (x, y + 158 - size), icon)
                x += size + 26
    return sheet


def build_sheets() -> list[dict]:
    states = [{"id": "compare", "dir": "all", "label": "Compare all", "img": "compare.png"}]
    compare_sheet().save(HERE / "compare.png", optimize=True)
    if (HERE / "real/sidebar-compare-3x.png").is_file():  # written by capture_window.py, copied here
        states.append({"id": "real-sidebar", "dir": "all", "label": "Real window: sidebar now and with Grid, 3x",
                       "img": "real/sidebar-compare-3x.png"})
    for key in ORDER:
        makers = {
            "sizes-dark": lambda k=key: sizes_sheet(k, DARK, TEXT_D),
            "sizes-light": lambda k=key: sizes_sheet(k, LIGHT, TEXT_L),
            "dock": lambda k=key: dock_sheet(k),
            "sidebar": lambda k=key: sidebar_sheet(k),
        }
        for state, label in STATES:
            rel = f"{key}/{state}.png"
            makers[state]().save(HERE / rel, optimize=True)
            states.append({"id": f"{key}-{state}", "dir": key, "label": label, "img": rel})
    return states


def stamp(rel: str) -> str:
    return f"{rel}?v={int((HERE / rel).stat().st_mtime)}"


def write_index(states: list[dict]) -> None:
    parts = [
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>GameDock icon #10</title>",
        "<style>body{margin:0;background:#1a1b1f;color:#f2f2f5;font:15px Inter,system-ui,sans-serif}"
        "main{max-width:1440px;margin:0 auto;padding:32px}h1{font-size:24px}h2{font-size:19px;margin:40px 0 4px}"
        "p{color:#a9aab3;margin:4px 0 14px}img{width:100%;height:auto;display:block;margin:0 0 14px;"
        "border-radius:10px}.rec{color:#958bff}a{color:#958bff}</style></head><body><main>",
        "<h1>GameDock app icon, issue #10</h1>",
        "<p>Four directions on a 256 grid, each with a tuned small mark for 16 to 32 px. Rendered with librsvg "
        "(what GNOME uses) and the sidebar mark with QtSvg (what the app uses). "
        "<a href=\"viewer.html\">Open the viewer</a> for one state at a time.</p>",
        f"<img src=\"{stamp('compare.png')}\" alt=\"All four directions\">",
    ]
    for s in states:
        if s["id"] == "real-sidebar":
            parts.append("<p>The real window over a copy of the owner's library (capture_window.py): the sidebar "
                         "today (left) and with the Grid mark drawn from its SVG (right), 3x.</p>"
                         f"<img src=\"{stamp(s['img'])}\" alt=\"{html.escape(s['label'])}\">")
    for key in ORDER:
        d = DIRECTIONS[key]
        rec = " <span class=\"rec\">recommended, applied until the owner picks</span>" if key == RECOMMENDED else ""
        parts.append(f"<section id=\"{key}\"><h2>{html.escape(d['name'])}{rec}</h2>"
                     f"<p>{html.escape(d['idea'])} Sources: <a href=\"{key}/{key}.svg\">{key}.svg</a>, "
                     f"<a href=\"{key}/{key}-small.svg\">{key}-small.svg</a>.</p>")
        for s in states:
            if s["dir"] == key:
                parts.append(f"<img src=\"{stamp(s['img'])}\" alt=\"{html.escape(s['label'])}\">")
        parts.append("</section>")
    parts.append("</main></body></html>\n")
    (HERE / "index.html").write_text("".join(parts), encoding="utf-8")


def write_viewer(states: list[dict]) -> None:
    data = [
        {"id": s["id"], "group": "All" if s["dir"] == "all" else DIRECTIONS[s["dir"]]["name"],
         "label": s["label"], "src": stamp(s["img"])}
        for s in states
    ]
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>GameDock icon viewer</title>
<style>
html,body{margin:0;height:100%;background:#1a1b1f;color:#f2f2f5;font:14px Inter,system-ui,sans-serif}
body{display:flex}
nav{width:250px;flex:none;overflow:auto;background:#1f2025;border-right:1px solid rgba(255,255,255,.07);padding:16px 10px}
nav h3{font-size:12px;color:#70717b;margin:16px 8px 6px;text-transform:uppercase;letter-spacing:.04em}
nav a{display:block;padding:6px 10px;border-radius:6px;color:#a9aab3;text-decoration:none}
nav a.on{background:rgba(255,255,255,.08);color:#f2f2f5}
main{flex:1;display:flex;flex-direction:column;min-width:0}
header{padding:10px 18px;color:#a9aab3}
.stage{flex:1;display:flex;align-items:center;justify-content:center;min-height:0;padding:0 18px 18px}
.stage img{max-width:100%;max-height:100%;object-fit:contain;border-radius:10px}
</style></head><body><nav id="menu"></nav><main><header id="title"></header>
<div class="stage"><img id="shot" alt=""></div></main>
<script>
var STATES = __DATA__;
var reloaded = false;
function show() {
  var id = location.hash.slice(1);
  var index = -1;
  for (var i = 0; i < STATES.length; i++) { if (STATES[i].id === id) { index = i; } }
  if (index < 0) {
    if (id && !reloaded && !sessionStorage.getItem("iconViewerReloaded")) {
      sessionStorage.setItem("iconViewerReloaded", "1"); location.reload(); return;
    }
    index = 0;
  }
  sessionStorage.removeItem("iconViewerReloaded");
  var s = STATES[index];
  document.getElementById("shot").src = s.src;
  document.getElementById("shot").alt = s.group + ", " + s.label;
  document.getElementById("title").textContent = s.group + ": " + s.label + "   (" + (index + 1) + " of " + STATES.length + ")";
  var links = document.querySelectorAll("nav a");
  for (var j = 0; j < links.length; j++) { links[j].className = links[j].dataset.id === s.id ? "on" : ""; }
  window.currentIndex = index;
}
function build() {
  var menu = document.getElementById("menu"), group = null;
  for (var i = 0; i < STATES.length; i++) {
    var s = STATES[i];
    if (s.group !== group) { group = s.group; var h = document.createElement("h3"); h.textContent = group; menu.appendChild(h); }
    var a = document.createElement("a"); a.href = "#" + s.id; a.dataset.id = s.id; a.textContent = s.label; menu.appendChild(a);
  }
}
document.addEventListener("keydown", function (e) {
  var i = window.currentIndex || 0;
  if (e.key === "ArrowRight") { i = (i + 1) % STATES.length; } else if (e.key === "ArrowLeft") { i = (i - 1 + STATES.length) % STATES.length; } else { return; }
  location.hash = STATES[i].id;
});
window.addEventListener("hashchange", show);
build(); show();
</script></body></html>
"""
    (HERE / "viewer.html").write_text(page.replace("__DATA__", json.dumps(data)), encoding="utf-8")


def main() -> int:
    write_sources()
    rasterize()
    qt_render()
    states = build_sheets()
    write_index(states)
    write_viewer(states)
    print(json.dumps({"states": len(states), "dir": str(HERE)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
