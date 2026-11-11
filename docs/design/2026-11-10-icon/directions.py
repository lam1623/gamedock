"""The app icon directions for GameDock #10, as SVG sources on a 256 grid.

Each direction has a full mark (48 px and up) and a tuned small mark (16-32 px): fewer parts, thicker
shapes and a tile that fills more of the canvas. Only SVG Tiny features (paths, rects, linear gradients,
even-odd fills) so librsvg (GNOME) and QtSvg (the app) draw the same picture.

Identity: graphite tile, one violet accent (#958bff), neutrals from the app's tokens, no text, no sparkle,
no glow.
"""
from __future__ import annotations

VIOLET = "#958bff"
INK = "#1d1e23"          # cut-outs that show the tile through the accent
GREY_HI = "#d6d7de"      # light neutral parts
GREY_MID = "#7c7d88"
GREY_LO = "#565761"

_HEAD = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'


def _tile_full() -> str:
    """The raised graphite tile: a darker lip under it gives depth without a shadow or a glow."""
    return (
        '<defs><linearGradient id="t" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#36373f"/><stop offset="1" stop-color="#25262b"/>'
        "</linearGradient></defs>"
        '<rect x="16" y="22" width="224" height="218" rx="52" fill="#141519"/>'
        '<rect x="16" y="16" width="224" height="218" rx="52" fill="url(#t)"/>'
        '<rect x="17" y="17" width="222" height="216" rx="51" fill="none" stroke="#ffffff" '
        'stroke-opacity="0.09" stroke-width="2"/>'
    )


def _tile_small() -> str:
    """Small sizes: the tile fills the canvas, flat, no lip and no hairline (they turn to mush)."""
    return '<rect x="6" y="6" width="244" height="244" rx="56" fill="#2c2d34"/>'


def _svg(tile: str, body: str) -> str:
    return f"{_HEAD}{tile}{body}</svg>\n"


def _circle(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r} {cy}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0Z"


# A: Shelf. A row of game cases on a shelf, one violet: "your library".
SHELF_FULL = _svg(_tile_full(), (
    f'<rect x="62" y="80" width="34" height="114" rx="7" fill="{GREY_MID}"/>'
    f'<rect x="104" y="60" width="40" height="134" rx="7" fill="{VIOLET}"/>'
    f'<rect x="104" y="78" width="40" height="8" fill="{INK}" fill-opacity="0.35"/>'
    f'<path d="M152 194 L178 92 L210 100 L186 199 Z" fill="{GREY_LO}" stroke="{GREY_LO}" '
    'stroke-width="10" stroke-linejoin="round"/>'
    f'<rect x="52" y="190" width="152" height="14" rx="7" fill="{GREY_HI}"/>'
))
SHELF_SMALL = _svg(_tile_small(), (
    f'<rect x="58" y="72" width="54" height="124" rx="10" fill="{GREY_MID}"/>'
    f'<rect x="126" y="46" width="66" height="150" rx="10" fill="{VIOLET}"/>'
    f'<rect x="40" y="188" width="176" height="26" rx="13" fill="{GREY_HI}"/>'
))

# B: Dock. A cartridge seated in a dock: the name, and "insert and play".
_CART = "M86 58 H154 L170 74 V176 H86 Z"
DOCK_FULL = _svg(_tile_full(), (
    f'<path fill-rule="evenodd" fill="{VIOLET}" stroke="{VIOLET}" stroke-width="12" stroke-linejoin="round" '
    f'd="{_CART}"/>'
    f'<rect x="98" y="80" width="60" height="44" rx="6" fill="{INK}" fill-opacity="0.55"/>'
    f'<rect x="50" y="160" width="156" height="46" rx="14" fill="{GREY_HI}" stroke="#2b2c32" '
    'stroke-width="8"/>'
    f'<rect x="74" y="178" width="108" height="8" rx="4" fill="{GREY_LO}"/>'
))
DOCK_SMALL = _svg(_tile_small(), (
    f'<path fill="{VIOLET}" stroke="{VIOLET}" stroke-width="16" stroke-linejoin="round" '
    'd="M80 52 H160 L180 72 V172 H80 Z"/>'
    f'<rect x="100" y="78" width="60" height="44" rx="8" fill="{INK}" fill-opacity="0.6"/>'
    f'<rect x="34" y="158" width="188" height="62" rx="18" fill="{GREY_HI}" stroke="#2c2d34" '
    'stroke-width="10"/>'
))

# C: Pad. The current controller, redrawn as one solid violet shape with the controls cut out.
_PAD = (
    "M92 86H164C190 86 204 104 210 132L216 160C220 182 196 196 180 180L164 164H92L76 180"
    "C60 196 36 182 40 160L46 132C52 104 66 86 92 86Z"
)
_CROSS = "M82 106h12v12h12v12h-12v12h-12v-12h-12v-12h12Z"
PAD_FULL = _svg(_tile_full(), (
    f'<path transform="translate(0 -8)" fill-rule="evenodd" fill="{VIOLET}" '
    f'd="{_PAD}{_CROSS}{_circle(166, 116, 9)}{_circle(186, 134, 9)}"/>'
))
_PAD_S = (
    "M84 70H172C204 70 220 94 226 126L234 164C240 196 206 214 184 190L166 170H90L72 190"
    "C50 214 16 196 22 164L30 126C36 94 52 70 84 70Z"
)
_CROSS_S = "M72 98h18v18h18v18h-18v18h-18v-18h-18v-18h18Z"
PAD_SMALL = _svg(_tile_small(), (
    f'<path transform="translate(0 -4)" fill-rule="evenodd" fill="{VIOLET}" '
    f'd="{_PAD_S}{_CROSS_S}{_circle(178, 124, 15)}"/>'
))

# D: Grid. The library grid of GameDock itself, one tile violet with play cut out: "library + launcher".
def _grid(x0: float, y0: float, size: float, gap: float, rx: float, play: float) -> str:
    cells = []
    for row in range(2):
        for col in range(2):
            x, y = x0 + col * (size + gap), y0 + row * (size + gap)
            if (row, col) == (1, 1):
                cx, cy = x + size / 2 + play * 0.12, y + size / 2
                h = play
                tri = f"M{cx - h * 0.45} {cy - h / 2}L{cx + h * 0.55} {cy}L{cx - h * 0.45} {cy + h / 2}Z"
                cells.append(
                    f'<path fill-rule="evenodd" fill="{VIOLET}" d="M{x + rx} {y}H{x + size - rx}'
                    f"A{rx} {rx} 0 0 1 {x + size} {y + rx}V{y + size - rx}A{rx} {rx} 0 0 1 {x + size - rx} "
                    f"{y + size}H{x + rx}A{rx} {rx} 0 0 1 {x} {y + size - rx}V{y + rx}A{rx} {rx} 0 0 1 "
                    f'{x + rx} {y}Z{tri}"/>'
                )
            else:
                tone = GREY_HI if (row, col) == (0, 0) else GREY_MID
                cells.append(f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{rx}" fill="{tone}"/>')
    return "".join(cells)


GRID_FULL = _svg(_tile_full(), _grid(60, 56, 62, 14, 14, 30))
GRID_SMALL = _svg(_tile_small(), _grid(42, 42, 78, 16, 16, 40))

DIRECTIONS = {
    "grid": {
        "name": "D. Grid",
        "idea": "The library grid GameDock shows, one tile violet with a play cut: library and launcher in one.",
        "full": GRID_FULL, "small": GRID_SMALL,
    },
    "dock": {
        "name": "B. Dock",
        "idea": "A cartridge seated in a dock: the name of the app, and insert to play.",
        "full": DOCK_FULL, "small": DOCK_SMALL,
    },
    "shelf": {
        "name": "A. Shelf",
        "idea": "Game cases on a shelf, one violet: your library, one leaning like a real shelf.",
        "full": SHELF_FULL, "small": SHELF_SMALL,
    },
    "pad": {
        "name": "C. Pad",
        "idea": "The current controller, redrawn as one solid violet shape with its controls cut out.",
        "full": PAD_FULL, "small": PAD_SMALL,
    },
}
