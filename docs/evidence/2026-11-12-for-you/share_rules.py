"""Compare share rules on a copy of the owner's catalog. Marks: his three loved Battlefields plus, in memory,
Battlefield 4 liked (overlapping) and Stardew Valley liked (another genre); also his own three marks alone.
  current : #14's share (every reason takes turns)
  best    : a reason takes turns while its head's similarity to it is >= T; the rest by score after
  summed  : the same, the head measured by its score over its reason's weight (all marks' parts)
Usage: python share_rules.py <state> <src tree>"""
from __future__ import annotations

import sys
from pathlib import Path

state, tree = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, tree)
from gamedock import recommend  # noqa: E402
from gamedock.catalog import CatalogService  # noqa: E402

T = 0.5
svc = CatalogService(state)
with svc.store.connect() as conn:
    rows = conn.execute(f"{svc._FEATURE_SELECT} WHERE si.appid IS NOT NULL OR sf.appid IS NOT NULL").fetchall()
found = {r["key"]: svc._features(r) for r in rows}


def shared(ranked, weights, alike):
    queues: dict[str, list[dict]] = {}
    for row in ranked:
        queues.setdefault(row["reason_key"], []).append(row)
    if len(queues) < 2:
        return ranked
    taken = dict.fromkeys(queues, 0)
    out = []
    while True:
        live = [q for q in queues if taken[q] < len(queues[q]) and alike(queues[q][taken[q]])]
        if not live:
            break

        def turn(q):
            head = queues[q][taken[q]]
            return (taken[q] + 1) / weights.get(q, 1.0), -head["score"], head["key"]

        q = min(live, key=turn)
        out.append(queues[q][taken[q]])
        taken[q] += 1
    rest = sorted((row for q in queues for row in queues[q][taken[q]:]), key=lambda r: (-r["score"], r["key"]))
    return out + rest


for label, marks in (("his three", {"battlefieldv": "love", "battlefield3": "love", "battlefield6": "love"}),
                     ("+ BF4 like + Stardew like", {"battlefieldv": "love", "battlefield3": "love",
                                                    "battlefield6": "love", "battlefield4": "like",
                                                    "stardewvalley": "like"})):
    marked = {k: (m, found[k]) for k, m in marks.items()}
    candidates = {k: f for k, f in found.items() if k not in marks}
    original_share = recommend.share
    recommend.share = lambda ranked, weights: ranked  # plain score order, then each rule below
    plain = recommend.rank(candidates, marked)
    recommend.share = original_share
    for row in plain:
        row["sim"] = recommend.similarity(candidates[row["key"]], found[row["reason_key"]])
    weights = {k: recommend.WEIGHTS[m] for k, m in marks.items()}
    current = recommend.share(plain, weights)
    best = shared(plain, weights, lambda r: r["sim"] >= T)
    summed = shared(plain, weights, lambda r: r["score"] / recommend.WEIGHTS[r["reason_mark"]] >= T)
    top = 60
    print(f"== {label}")
    for name, order in (("current", current), ("best", best), ("summed", summed)):
        weak = [(i + 1, r["key"], round(r["sim"], 2)) for i, r in enumerate(order[:top]) if r["sim"] < T]
        per_reason = {k: sum(1 for r in order[:top] if r["reason_key"] == k) for k in marks}
        same = [r["key"] for r in order[:top]] == [r["key"] for r in current[:top]]
        print(f"  {name:8} same as current: {same} | first {top} by reason {per_reason} | below {T}: {weak[:6]}")
