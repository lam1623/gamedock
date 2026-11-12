"""Where the UI thread waits while "Para ti" is ranked in a worker: a 5 ms precise timer on the main thread, the
ranking's phases timed in the worker. Usage: python gil_gaps.py <state> <src tree>"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

state, tree = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, tree)
from PySide6.QtCore import QCoreApplication, Qt, QTimer  # noqa: E402

from gamedock import catalog as catalog_mod  # noqa: E402
from gamedock import recommend  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402

app = QCoreApplication([])
ticks: list[float] = []
marks: dict[str, float] = {}
timer = QTimer()
timer.setTimerType(Qt.TimerType.PreciseTimer)
timer.setInterval(5)
timer.timeout.connect(lambda: ticks.append(time.monotonic()))
svc = CatalogService(state)
svc.search_games("", limit=1)
real_rank, real_features = recommend.rank, CatalogService._features


def rank(*a, **k):
    marks["rank_start"] = time.monotonic()
    try:
        return real_rank(*a, **k)
    finally:
        marks["rank_end"] = time.monotonic()


first_feature = []


def features(row):
    if not first_feature:
        first_feature.append(1)
        marks["features_start"] = time.monotonic()  # the SQL rows are fetched by now
    return real_features(row)


recommend.rank = rank
catalog_mod.CatalogService._features = staticmethod(features)


def work():
    time.sleep(0.3)
    marks["start"] = time.monotonic()
    svc._for_you_cache = None
    svc.recommend_games(limit=60)
    marks["end"] = time.monotonic()
    time.sleep(0.3)
    app.quit()


timer.start()
threading.Thread(target=work, daemon=True).start()
app.exec()


def gap(a: float, b: float) -> tuple[float, float]:
    inside = [t for t in ticks if a - 0.01 <= t <= b + 0.01]
    gaps = [(y - x, x) for x, y in zip(inside, inside[1:], strict=False)]
    worst = max(gaps, default=(0.0, a))
    return round(worst[0] * 1000, 1), round(worst[1] - marks["start"], 3)


print(f"switch interval {sys.getswitchinterval() * 1000:.1f} ms")
print("idle before        ", gap(marks["start"] - 0.25, marks["start"]))
print("sql fetch          ", gap(marks["start"], marks["features_start"]), f"{marks['features_start'] - marks['start']:.3f} s")
print("features + counts  ", gap(marks["features_start"], marks["rank_start"]), f"{marks['rank_start'] - marks['features_start']:.3f} s")
print("rank               ", gap(marks["rank_start"], marks["rank_end"]), f"{marks['rank_end'] - marks['rank_start']:.3f} s")
print("cards              ", gap(marks["rank_end"], marks["end"]), f"{marks['end'] - marks['rank_end']:.3f} s")
