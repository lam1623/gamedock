"""How long recommend.rank takes over a classified-size catalog (synthetic tags, real shape: 20 tags per app,
weights descending, Zipf-like tag popularity over ~430 store tags). Usage: python bench_rank.py [marks]"""
from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, "/home/lino/AI/personal/games/apps/gamedock/src")
from gamedock import recommend  # noqa: E402

random.seed(19)
VOCAB = [str(1000 + i) for i in range(430)]
POP = [1.0 / (i + 1) ** 0.9 for i in range(len(VOCAB))]


def app() -> dict:
    tags = []
    while len(tags) < 20:
        t = random.choices(VOCAB, POP)[0]
        if t not in tags:
            tags.append(t)
    weights = sorted((random.randint(20, 1000) for _ in tags), reverse=True)
    return recommend.features(tags=dict(zip(tags, weights, strict=True)), developers=[f"dev{random.randint(0, 9000)}"])


n_marks = int(sys.argv[1]) if len(sys.argv) > 1 else 3
t0 = time.perf_counter()
candidates = {f"g{i}": app() for i in range(22047)}
t1 = time.perf_counter()
marked = {f"m{i}": ("love" if i % 2 == 0 else "like", app()) for i in range(n_marks)}
ranked = recommend.rank(candidates, marked, 60)
t2 = time.perf_counter()
print(f"marks={n_marks} build features {t1 - t0:.2f} s | rank over {len(candidates)} {t2 - t1:.2f} s | kept {len(ranked)}")
