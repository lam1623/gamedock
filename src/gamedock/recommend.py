"""Recommendations from the reader's marks (#14): which catalog games are like the ones marked.

Pure functions, no I/O: :class:`gamedock.catalog.CatalogService` loads each game's features from the
catalog database and calls :func:`rank`.

A game's features are what Steam says about it: its store tags with their vote weights (the most useful
signal, from ``IStoreBrowseService/GetItems``), its developers and publishers, and the coarse Steam genres
``appdetails`` gave the game page. Two games are compared by the cosine of their tag weights; a shared
developer or publisher adds a little. When either game has no tags, their genres are compared instead
(overlap of the two sets, scaled down: genres are coarse). A candidate's score is the sum, over the marked
games it resembles enough, of the similarity times the mark's weight ("Me encanta" counts twice what
"Me gusta" does); its reason is the marked game that contributed most. A look-alike's place in the store's
best sellers then orders games that are nearly as alike (at most POPULARITY_WEIGHT): the well-known one
goes first, a clearly less alike one is never lifted above. Finally the list is shared between the marked
games in proportion to their marks, so every mark shows near the top (see :func:`share`).

#20: the catalog's classification describes every matched app, so a whole catalog (about 22,000 games on the
owner's) is ranked at once; a catalog classified before the weights were kept compares by Steam's tag order
(:func:`order_weights`). Ranking that many takes a moment: :func:`rank` checks a cancel event now and then.
"""

from __future__ import annotations

import math

WEIGHTS = {"love": 2.0, "like": 1.0}
MARKS = tuple(WEIGHTS)
MIN_SIMILARITY = 0.25  # below this a marked game is not a reason for the candidate
GENRE_SCALE = 0.6  # genres alone say less than store tags
DEVELOPER_BONUS = 0.15
PUBLISHER_BONUS = 0.05
# Parent decision in the #14 review (2026-11-10), not the owner's: on his catalog Satisfactory's first 15
# look-alikes scored within 13 % of each other, so an obscure game came first and Factorio fourth. A best
# seller (popularity 1: first in the store's best sellers for the marked game's tags) gains at most 10 %.
POPULARITY_WEIGHT = 0.1
# tags about how a game is sold or played, not what it is: they would make every game look alike. Names from
# IStoreService/GetTagList (measured 2026-11-10, likes-measurements.json)
GENERIC_TAGS = frozenset({
    "492",  # Indie
    "493",  # Early Access (Acceso anticipado)
    "4182",  # Singleplayer (Un jugador)
    "3859",  # Multiplayer (Multijugador)
    "113",  # Free to Play
    "1685",  # Co-op (Cooperativos): in Satisfactory's top five
    "3843",  # Online Co-Op (Cooperativos en línea)
    "1756",  # Great Soundtrack (Gran banda sonora): in Hollow Knight's top five
})
GENERIC_GENRES = frozenset({"indie", "acceso anticipado", "early access", "free to play", "gratuito",
                            "multijugador masivo", "massively multiplayer"})


# Parent decision in the #20 review (2026-11-12), not the owner's: a marked game takes its turns in the shared list
# (see share) only with games alike enough to it: score in its mark's weight (an identical game scores 1, more when it
# also resembles other marks) at least this. On his catalog, with three loved Battlefields, a liked Battlefield 4 was
# left only games 0.25-0.29 alike to it (its real look-alikes count for the loved ones, which weigh twice), such as
# the RTS 8-Bit Invaders, and its turns put them 8th, 16th, 24th...; a liked Stardew Valley's first look-alikes are
# 0.84-0.94 alike and keep their share. Games below it follow the shared list in score order.
SHARE_SIMILARITY = 0.5


class Cancelled(Exception):
    """The caller's cancel event was set while :func:`rank` ran."""


CANCEL_EVERY = 256  # candidates between two looks at the cancel event


def order_weights(tag_ids) -> dict[str, float]:
    """Weights for tags known only in Steam's order, strongest first (a catalog classified before #20 kept no
    weights): the first of n tags weighs n, the last 1. Measured on the owner's 336 described apps: Steam's
    order is the weight order in every one."""
    ids = [str(tag) for tag in tag_ids if str(tag)]
    return {tag: float(len(ids) - index) for index, tag in enumerate(ids)}


def features(*, tags: dict | None = None, genres=(), developers=(), publishers=(),
             popularity: float = 0.0) -> dict:
    """The comparable data of one game (all parts optional). ``popularity`` is 0..1: 1 for the store's
    best seller among a marked game's look-alikes, 0 when unknown."""
    clean_tags = {}
    for tag, weight in (tags or {}).items():
        try:
            value = float(weight)
        except (TypeError, ValueError):
            continue
        if value > 0 and str(tag) not in GENERIC_TAGS:
            clean_tags[str(tag)] = value
    return {
        "tags": clean_tags,
        "genres": frozenset(g.casefold().strip() for g in genres if isinstance(g, str) and g.strip()
                            and g.casefold().strip() not in GENERIC_GENRES),
        "developers": frozenset(d.casefold().strip() for d in developers if isinstance(d, str) and d.strip()),
        "publishers": frozenset(p.casefold().strip() for p in publishers if isinstance(p, str) and p.strip()),
        "popularity": _unit(popularity),
    }


def _unit(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return min(1.0, max(0.0, number)) if math.isfinite(number) else 0.0


def comparable(item: dict) -> bool:
    return bool(item.get("tags") or item.get("genres"))


def defining_tags(tags: dict, count: int) -> list[str]:
    """The ``count`` strongest tags that say what the game is (generic tags left out)."""
    usable = [(str(tag), float(weight)) for tag, weight in (tags or {}).items() if str(tag) not in GENERIC_TAGS]
    return [tag for tag, _weight in sorted(usable, key=lambda kv: (-kv[1], kv[0]))[:count]]


def _cosine(a: dict, b: dict) -> float:
    dot = sum(weight * b[tag] for tag, weight in a.items() if tag in b)
    if not dot:
        return 0.0
    norm = math.sqrt(sum(w * w for w in a.values())) * math.sqrt(sum(w * w for w in b.values()))
    return dot / norm if norm else 0.0


def similarity(a: dict, b: dict) -> float:
    """0..1: how alike two games are (tags first, genres when either has no tags)."""
    if a["tags"] and b["tags"]:
        base = _cosine(a["tags"], b["tags"])
    elif a["genres"] and b["genres"]:
        shared = len(a["genres"] & b["genres"])
        base = GENRE_SCALE * shared / min(len(a["genres"]), len(b["genres"]))
    else:
        return 0.0
    if base <= 0:
        return 0.0
    if a["developers"] & b["developers"]:
        base += DEVELOPER_BONUS
    elif a["publishers"] & b["publishers"]:
        base += PUBLISHER_BONUS
    return min(1.0, base)


def rank(candidates: dict[str, dict], marked: dict[str, tuple[str, dict]], limit: int | None = None,
         cancel=None) -> list[dict]:
    """Candidates that resemble a marked game, best first: [{"key", "score", "reason_key", "reason_mark"}].

    ``marked`` maps a game key to ``(mark, features)``; marked games are never candidates. Ties are broken
    by key so the order is stable. ``cancel`` (an event) is looked at every CANCEL_EVERY candidates; once it
    is set, :class:`Cancelled` is raised.
    """
    sources = [(key, mark, item) for key, (mark, item) in sorted(marked.items())
               if mark in WEIGHTS and comparable(item)]
    out = []
    for index, (key, item) in enumerate(candidates.items()):
        if cancel is not None and index % CANCEL_EVERY == 0 and cancel.is_set():
            raise Cancelled
        if key in marked or not comparable(item):
            continue
        score = 0.0
        best: tuple[float, str, str] | None = None
        for source, mark, wanted in sources:
            value = similarity(item, wanted)
            if value < MIN_SIMILARITY:
                continue
            part = WEIGHTS[mark] * value
            score += part
            if best is None or part > best[0]:
                best = (part, source, mark)
        if best is not None:
            score *= 1.0 + POPULARITY_WEIGHT * item.get("popularity", 0.0)
            out.append({"key": key, "score": round(score, 6), "reason_key": best[1], "reason_mark": best[2]})
    out.sort(key=lambda r: (-r["score"], r["key"]))
    out = share(out, {key: WEIGHTS[mark] for key, (mark, _item) in marked.items() if mark in WEIGHTS})
    return out if limit is None else out[:limit]


def share(ranked: list[dict], weights: dict[str, float]) -> list[dict]:
    """Interleave the games of each reason so every marked game gets a share of the list in proportion to
    its mark's weight: with Satisfactory "Me encanta" and Stardew Valley "Me gusta", two games like
    Satisfactory, then one like Stardew Valley, and so on. Inside a reason the order stays (best first).

    Parent decision in the #14 review (2026-11-10), not the owner's: with the plain score order, a loved
    factory game filled the visible rows and the first game like the liked Stardew Valley was 28th on his
    catalog, so the "Me gusta" mark looked like it did nothing. One marked game: the order is unchanged.

    #20: a reason takes turns only while its next game is alike enough to it (SHARE_SIMILARITY); what is left of
    every reason then follows in score order, so a mark whose look-alikes the others took lifts no stranger.
    """
    queues: dict[str, list[dict]] = {}
    for row in ranked:
        queues.setdefault(row["reason_key"], []).append(row)
    if len(queues) < 2:
        return ranked
    taken = dict.fromkeys(queues, 0)
    out: list[dict] = []

    def alike(row: dict) -> bool:
        return row["score"] / WEIGHTS.get(row.get("reason_mark", ""), 1.0) >= SHARE_SIMILARITY

    while True:
        live = [reason for reason in queues if taken[reason] < len(queues[reason])
                and alike(queues[reason][taken[reason]])]
        if not live:
            break

        def turn(reason: str) -> tuple:
            head = queues[reason][taken[reason]]
            # the reason furthest below its share goes next; a tie goes to the better game, then the key
            return (taken[reason] + 1) / weights.get(reason, 1.0), -head["score"], head["key"]

        reason = min(live, key=turn)
        out.append(queues[reason][taken[reason]])
        taken[reason] += 1
    rest = [row for reason, queue in queues.items() for row in queue[taken[reason]:]]
    return out + sorted(rest, key=lambda r: (-r["score"], r["key"]))
