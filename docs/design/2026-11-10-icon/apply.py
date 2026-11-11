"""Apply one icon direction as GameDock's app icon: the one step to switch directions.

  QT_QPA_PLATFORM=offscreen /home/lino/.venv/bin/python docs/design/2026-11-10-icon/apply.py grid

Writes src/gamedock/assets/gamedock.svg (the full mark, also the theme's scalable icon) and, under
src/gamedock/assets/app-icon/, gamedock-small.svg (24-32 px), gamedock-16.svg (16 px; the small mark when
the direction has no 16 px mark) and gamedock-<size>.png for 16-256 px rendered by librsvg, the renderer
GNOME uses. Run the tests afterwards (tests/test_app_icon.py checks the set is complete and the sizes).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from directions import DIRECTIONS  # noqa: E402

ROOT = HERE.parents[2]
ASSETS = ROOT / "src/gamedock/assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def apply(key: str) -> list[Path]:
    direction = DIRECTIONS[key]
    folder = ASSETS / "app-icon"
    folder.mkdir(exist_ok=True)
    full, small, tiny = ASSETS / "gamedock.svg", folder / "gamedock-small.svg", folder / "gamedock-16.svg"
    full.write_text(direction["full"], encoding="utf-8")
    small.write_text(direction["small"], encoding="utf-8")
    tiny.write_text(direction.get("tiny", direction["small"]), encoding="utf-8")
    args: list[str] = []
    outputs = [full, small, tiny]
    for size in SIZES:
        source = tiny if size <= 16 else small if size <= 32 else full
        out = folder / f"gamedock-{size}.png"
        args += [str(source), str(size), str(out)]
        outputs.append(out)
    subprocess.run(["/usr/bin/python3", str(HERE / "raster_rsvg.py"), *args], check=True)
    return outputs


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in DIRECTIONS:
        raise SystemExit(f"usage: apply.py <{'|'.join(sorted(DIRECTIONS))}>")
    for path in apply(argv[0]):
        print(path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
