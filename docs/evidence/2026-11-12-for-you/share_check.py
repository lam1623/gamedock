"""#20 share check on a build: "Para ti" (60) over a copy whose marks are his three loved Battlefields plus a liked
Battlefield 4, through the build's own recommend_games. Usage: python share_check.py <state> <src tree>"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

state, tree = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, tree)
import gamedock  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402

assert gamedock.__file__.startswith(tree), gamedock.__file__
svc = CatalogService(state)
result = svc.recommend_games(limit=60)
items = result["items"]
report = {"module": gamedock.__file__, "marks": svc.marks(), "scored": result["scored"],
          "by_reason": dict(Counter(i["reason_key"] for i in items)),
          "battlefield4_reasons": [(n + 1, i["key"]) for n, i in enumerate(items) if i["reason_key"] == "battlefield4"],
          "first_12": [i["key"] for i in items[:12]],
          "strangers_in_60": [k for k in ("8bitinvaders", "marketsimulationrushhour", "apeswarfare", "dummynation")
                              if k in {i["key"] for i in items}]}
print(json.dumps(report, ensure_ascii=False))
