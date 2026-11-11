"""#18 measurement: the release names #17 left, per kind, and which first pages a candidate rule would change.

Nothing is fetched; his catalog is only read, through the sqlite backup API, into a copy in the scratch dir.

    PYTHONPATH=<tree>/src python measure_names2.py <catalog.sqlite3> <scratch dir> <out.json> [<orders.json>]
    python measure_names2.py compare <base-orders.json> <branch-orders.json> <base out.json> <change.json>

The copy is opened with CatalogService and grouped by the tree on PYTHONPATH (its first catalog call). Every page is
then classified by its stored version/build text with the regular expressions below (independent of the code under
test). For each kind the probe counts games and pages, gives real examples, and recomputes every game's order with
`catalog._rank_keys` under a candidate reading (applied on top of the tree's `release_identities`) to list each game
whose first page (the card, "Recomendada", the update check) the candidate would change. The kinds (issue #18):

4. day_build_steam: a "Build DDMMYYYY" read as a day (#17) whose trusted lastmod is within CLOCK_LATE of the build
   clock's date for that number and more than a year after the day it spells. Candidate: read it as a Steam build,
   unless the page is the 0xdeadcode group's (candidate_clock_only: whatever the group).
3. ymd_build: a "Build YYYYMMDD" (a valid day from 2014). Candidate: read it as that day when the page was posted
   0..60 days after the day and the build clock dates the number (if at all) more than CLOCK_LATE after the post.
1. decimal: two-part dotted versions of one major whose minors differ in length (0.956 / 0.98), where the integer
   reading (the tree's) and the decimal reading order some pair differently; only majors whose dotted versions all
   have two parts; "1.01" against "1.1" counts too (one release to the dotted reading). Candidate: read those versions as decimals when two or more pairs of trusted page dates
   (different days) agree with the decimal order and at least five times as many as with the integer order
   (variants: any decimal majority; no contrary vote at all).
2. number_beside_dotted: a plain number (no counter of the family, no date) in a game with dotted versions. Kinds:
   the same digits as a dotted sibling (one release posted twice), the dot dropped (same digit count and first part
   as a dotted sibling), others. Candidate: read a dot-dropped number with its sibling's part widths.
"""
from __future__ import annotations

import collections
import datetime
import json
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

DAY = 86400
DDMMYYYY = re.compile(r"(\d\d)(\d\d)(20[1-3]\d)")
YYYYMMDD = re.compile(r"(20[1-3]\d)(\d\d)(\d\d)")
TWO_PART = re.compile(r"(\d+)\.(\d+)([a-z]*)")


def day_stamp(y, m, d) -> int | None:
    try:
        moment = datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None
    if moment.year < 2014:
        return None
    return int(datetime.datetime(moment.year, moment.month, moment.day, tzinfo=datetime.UTC).timestamp())


def iso(stamp) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(stamp)) if stamp is not None else ""


def slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def copy(source: str, scratch: Path) -> Path:
    data = scratch / "names2-data"
    shutil.rmtree(data, ignore_errors=True)
    (data / "catalog").mkdir(parents=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(data / "catalog" / "catalog.sqlite3")
    src.backup(dst)
    dst.close()
    src.close()
    return data


def deadcode_page(row) -> bool:
    """A page of the 0xdeadcode group, which names its builds by day (#17: 502 of its 507 day-shaped builds)."""
    return "0xdeadc" in row["grp"].casefold() or "0xdeadc" in row["url"].casefold()


def game_batch(rows, catalog) -> set:
    """Pages of one game in a per-game re-date run (as _rank_keys reads it)."""
    dated = sorted((catalog._stamp(r["lastmod"]), r["id"]) for r in rows if catalog._stamp(r["lastmod"]) is not None)
    out, run = set(), []
    for index, (stamp, entry) in enumerate(dated):
        if run and stamp - dated[index - 1][0] > catalog.GAME_BATCH_SECONDS:
            out.update(run if len(run) >= catalog.GAME_BATCH_PAGES else ())
            run = []
        run.append(entry)
    out.update(run if len(run) >= catalog.GAME_BATCH_PAGES else ())
    return out


class Probe:
    def __init__(self, catalog, catalog_titles, games, batches, clock):
        self.catalog, self.titles, self.games, self.batches, self.clock = catalog, catalog_titles, games, batches, clock
        self.tree_identities = catalog_titles.release_identities

    def trusted(self, row, in_batch) -> bool:
        return (self.catalog._stamp(row["lastmod"]) is not None and row["lastmod"][:16] not in self.batches
                and row["id"] not in in_batch)

    def first_pages(self, candidate=None) -> dict[str, list[str]]:
        """game -> its page ids newest first, under the tree's reading or with `candidate(rows, identities)` on top."""
        out = {}
        try:
            for key, rows in self.games.items():
                if candidate:
                    def patched(releases, rows=rows):
                        return candidate(rows, self.tree_identities(releases))
                    self.titles.release_identities = patched
                keys = self.catalog._rank_keys(rows, self.batches, self.clock)
                out[key] = sorted(keys, key=keys.get, reverse=True)
        finally:
            self.titles.release_identities = self.tree_identities
        return out

    def changes(self, base, candidate, limit=60) -> dict:
        new = self.first_pages(candidate)
        changed, reordered = [], []
        for key, order in new.items():
            rows = {r["id"]: r for r in self.games[key]}
            if order != base[key]:
                moved = [[slug(rows[e]["url"]), base[key].index(e) + 1, place + 1]
                         for place, e in enumerate(order) if base[key].index(e) != place]
                reordered.append({"game": key, "pages": len(rows), "moved_old_new_place": moved[:8]})
            if order[0] != base[key][0]:
                old, now = rows[base[key][0]], rows[order[0]]
                changed.append({"game": key, "pages": len(rows),
                                "old": [slug(old["url"]), old["label"], old["lastmod"][:10]],
                                "new": [slug(now["url"]), now["label"], now["lastmod"][:10]],
                                "old_place_now": order.index(base[key][0]) + 1})
        changed.sort(key=lambda e: e["game"])
        reordered.sort(key=lambda e: e["game"])
        return {"changed_first_page": len(changed), "games_reordered": len(reordered), "changed": changed[:limit],
                "reordered": reordered[:limit]}

    # --- kind 4: day-shaped Steam builds -------------------------------------------------------------------------
    def kind4(self, base) -> dict:
        pages, games, by_group, fits = 0, set(), collections.Counter(), []
        gaps = collections.Counter()
        for key, rows in self.games.items():
            in_batch = game_batch(rows, self.catalog)
            identities = self.tree_identities([(r["version"], r["build"], r["lastmod"]) for r in rows])
            for row, (scheme, _value) in zip(rows, identities, strict=True):
                if scheme != "date" or not row["build"]:
                    continue
                pages += 1
                games.add(key)
                deadcode = deadcode_page(row)
                by_group["0xdeadcode" if deadcode else "other"] += 1
                if self.fits_steam(row, in_batch):
                    fits.append({"game": key, "slug": slug(row["url"]), "lastmod": row["lastmod"][:10],
                                 "clock": iso(self.catalog._clock_date(self.clock, row["build"])),
                                 "group": "0xdeadcode" if deadcode else (row["grp"] or "-")})
                posted = self.catalog._stamp(row["lastmod"])
                m = DDMMYYYY.fullmatch(row["build"])
                spelled = day_stamp(m.group(3), m.group(2), m.group(1))
                if posted is not None and spelled is not None:
                    gaps["over_a_year_after_the_day" if posted - spelled > 365 * DAY else "within_a_year"] += 1

        def candidate(rows, identities, any_group=False):
            in_batch = game_batch(rows, self.catalog)
            return [("build", r["build"].zfill(12)) if scheme == "date" and r["build"] and self.fits_steam(r, in_batch)
                    and (any_group or not deadcode_page(r))
                    else (scheme, value) for r, (scheme, value) in zip(rows, identities, strict=True)]

        return {"pages_read_as_days": pages, "games": len(games), "by_group": dict(by_group),
                "posted_vs_spelled_day": dict(gaps), "fit_steam_build": fits,
                "candidate_clock_only": self.changes(base, lambda rows, ids: candidate(rows, ids, any_group=True)),
                "candidate": self.changes(base, candidate)}

    def fits_steam(self, row, in_batch) -> bool:
        m = DDMMYYYY.fullmatch(row["build"])
        if not m or not self.trusted(row, in_batch):
            return False
        posted = self.catalog._stamp(row["lastmod"])
        spelled = day_stamp(m.group(3), m.group(2), m.group(1))
        clock = self.catalog._clock_date(self.clock, row["build"])
        return (spelled is not None and clock is not None and abs(posted - clock) <= self.catalog.CLOCK_LATE
                and posted - spelled > 365 * DAY)

    # --- kind 3: YYYYMMDD builds ---------------------------------------------------------------------------------
    def kind3(self, base) -> dict:
        found, games = [], set()
        for key, rows in self.games.items():
            in_batch = game_batch(rows, self.catalog)
            for row in rows:
                m = YYYYMMDD.fullmatch(row["build"])
                if not m or day_stamp(*m.groups()) is None or DDMMYYYY.fullmatch(row["build"]) and \
                        self.titles.release_identity("", row["build"], row["lastmod"])[0] == "date":
                    continue
                games.add(key)
                posted = self.catalog._stamp(row["lastmod"])
                clock = self.catalog._clock_date(self.clock, row["build"])
                found.append({"game": key, "slug": slug(row["url"]), "lastmod": row["lastmod"][:10],
                              "trusted": self.trusted(row, in_batch), "clock": iso(clock),
                              "posted_minus_day_days": (posted - day_stamp(*m.groups())) // DAY if posted else None,
                              "reads_as_day": self.fits_day(row, in_batch)})

        def candidate(rows, identities):
            in_batch = game_batch(rows, self.catalog)
            return [("date", r["build"]) if scheme == "build" and self.fits_day(r, in_batch)
                    else (scheme, value) for r, (scheme, value) in zip(rows, identities, strict=True)]

        return {"pages": len(found), "games": len(games), "read_as_day_by_candidate": sum(f["reads_as_day"] for f in found),
                "pages_list": found, "candidate": self.changes(base, candidate)}

    def fits_day(self, row, in_batch) -> bool:
        m = YYYYMMDD.fullmatch(row["build"])
        if not m or not self.trusted(row, in_batch):
            return False
        spelled = day_stamp(*m.groups())
        posted = self.catalog._stamp(row["lastmod"])
        clock = self.catalog._clock_date(self.clock, row["build"])
        return (spelled is not None and 0 <= posted - spelled <= 60 * DAY
                and (clock is None or clock > posted + self.catalog.CLOCK_LATE))

    # --- kind 1: decimal-style two-part versions -----------------------------------------------------------------
    def kind1(self, base) -> dict:
        games, votes_total, examples = {}, collections.Counter(), []
        for key, rows in self.games.items():
            vote = self.decimal_votes(rows)
            if vote is None:
                continue
            games[key] = vote
            votes_total["decimal_games" if vote["decimal"] > vote["integer"] else
                        "integer_games" if vote["integer"] > vote["decimal"] else "tied_games"] += 1
            if len(examples) < 40:
                examples.append({"game": key, **vote})

        def candidate(rows, identities, test=lambda v: v["decimal"] >= 2 and v["decimal"] >= 5 * v["integer"]):
            vote = self.decimal_votes(rows)
            if not vote or not test(vote):
                return identities
            majors = self.decimal_majors(rows)
            return [("dotted", self.decimal_value(r["version"]))
                    if scheme == "dotted" and self.two_part(r) and r["version"].split(".")[0] in majors
                    else (scheme, value) for r, (scheme, value) in zip(rows, identities, strict=True)]

        variants = {}
        for name, test in {"candidate_more_decimal_than_integer_votes": lambda v: v["decimal"] > v["integer"],
                           "candidate_no_contrary_vote": lambda v: v["decimal"] >= 2 and not v["integer"]}.items():
            out = self.changes(base, lambda rows, ids, test=test: candidate(rows, ids, test))
            variants[name] = {k: out[k] for k in ("changed_first_page", "games_reordered", "changed")}
        return {"games": len(games), "pages": sum(g["pages"] for g in games.values()), **votes_total,
                "votes": dict(sorted(((k, [v["decimal"], v["integer"]]) for k, v in games.items()),
                                     key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))),
                "examples": examples, **variants, "candidate": self.changes(base, candidate)}

    def two_part(self, row) -> bool:
        return not row["build"] and bool(TWO_PART.fullmatch(row["version"]))

    def decimal_value(self, version: str) -> str:
        major, minor, suffix = TWO_PART.fullmatch(version).groups()
        # a shorter minor sorts below its zero extension (3.2 < 3.20), as in the dotted reading
        return self.titles.version_sort(f"{major}.{minor.ljust(12, '0')}{len(minor):02d}{suffix}")

    def decimal_majors(self, rows) -> set[str]:
        """Majors whose dotted versions all have two numeric parts (0.956, 0.98): the decimal reading of their
        minors never meets a third part. Hellish Quart's 0.x qualify beside its 2026.01.09.0."""
        majors: dict[str, bool] = {}
        for r in rows:
            if r["build"] or not r["version"][:1].isdigit() or "." not in r["version"]:
                continue
            major = r["version"].split(".")[0]
            majors[major] = majors.get(major, True) and self.two_part(r)
        return {major for major, ok in majors.items() if ok}

    def decimal_votes(self, rows) -> dict | None:
        """Pairs of two-part versions (same major, all its versions two-part) whose two readings order them
        differently (the tree's dotted values against the decimal values: 0.956/0.98, and 1.01/1.1, which the dotted
        reading takes for one release), and how many of those pairs the trusted page dates (different days) order
        like each reading. None when the game has no such pair."""
        majors = self.decimal_majors(rows)
        identities = self.tree_identities([(r["version"], r["build"], r["lastmod"]) for r in rows])
        two = [(r, value) for r, (scheme, value) in zip(rows, identities, strict=True)
               if scheme == "dotted" and self.two_part(r) and r["version"].split(".")[0] in majors]
        in_batch = game_batch(rows, self.catalog)
        disagree, votes = 0, {"decimal": 0, "integer": 0}
        for i, (a, value_a) in enumerate(two):
            for b, value_b in two[i + 1:]:
                if a["version"].split(".")[0] != b["version"].split(".")[0]:
                    continue
                dotted = (value_a > value_b) - (value_a < value_b)
                da, db = self.decimal_value(a["version"]), self.decimal_value(b["version"])
                decimal = (da > db) - (da < db)
                if dotted == decimal:
                    continue
                disagree += 1
                if self.trusted(a, in_batch) and self.trusted(b, in_batch) and a["lastmod"][:10] != b["lastmod"][:10]:
                    newer = 1 if a["lastmod"] > b["lastmod"] else -1
                    votes["decimal" if newer == decimal else "integer"] += 1
        if not disagree:
            return None
        return {"pages": len(two), "disagreeing_pairs": disagree, **votes,
                "versions": sorted({r["version"] for r, _v in two})[:12]}

    # --- kind 2: plain numbers beside dotted versions ------------------------------------------------------------
    def kind2(self, base) -> dict:
        kinds, games, examples = collections.Counter(), collections.defaultdict(set), collections.defaultdict(list)
        for key, rows in self.games.items():
            identities = self.tree_identities([(r["version"], r["build"], r["lastmod"]) for r in rows])
            dotted = [r["version"] for r, (s, _v) in zip(rows, identities, strict=True) if s == "dotted"
                      and "." in r["version"]]
            if not dotted:
                continue
            for row, (scheme, _value) in zip(rows, identities, strict=True):
                if scheme != "number":
                    continue
                kind = self.number_kind(row["version"], dotted)[0]
                kinds[kind] += 1
                games[kind].add(key)
                if len(examples[kind]) < 10:
                    examples[kind].append({"game": key, "slug": slug(row["url"]), "dotted": sorted(set(dotted))[:5]})

        def candidate(rows, identities):
            dotted = [r["version"] for r, (s, _v) in zip(rows, identities, strict=True) if s == "dotted"
                      and "." in r["version"]]
            out = []
            for r, (scheme, value) in zip(rows, identities, strict=True):
                kind, reread = self.number_kind(r["version"], dotted) if scheme == "number" and dotted else ("", "")
                out.append(("dotted", self.titles.version_sort(reread)) if kind == "dot_dropped" else (scheme, value))
            return out

        return {"pages": sum(kinds.values()), "games": len(set().union(*games.values())) if games else 0,
                "by_kind": {k: {"pages": kinds[k], "games": len(games[k]), "examples": examples[k]} for k in kinds},
                "candidate": self.changes(base, candidate)}

    @staticmethod
    def number_kind(version: str, dotted: list[str]) -> tuple[str, str]:
        digits = re.fullmatch(r"(\d+)([a-z]*)", version)
        if not digits:
            return "other", ""
        number, suffix = digits.groups()
        if any("".join(re.findall(r"\d+", d)) == number for d in dotted):
            return "same_digits_as_a_dotted_sibling", ""
        for sibling in sorted(set(dotted), reverse=True):
            parts = re.findall(r"\d+", sibling)
            if len(parts) >= 2 and sum(map(len, parts)) == len(number) and number.startswith(parts[0]):
                widths, cut, pieces = [len(p) for p in parts], 0, []
                for width in widths:
                    pieces.append(number[cut:cut + width])
                    cut += width
                return "dot_dropped", ".".join(pieces) + suffix
        return "other", ""


def main(source: str, scratch: str, out: str, orders: str = "") -> None:
    from gamedock import catalog, catalog_titles
    from gamedock.catalog import CatalogService

    data = copy(source, Path(scratch))
    with sqlite3.connect(data / "catalog" / "catalog.sqlite3") as conn:
        stamp_before = conn.execute("SELECT value FROM meta WHERE key='games_parser'").fetchone()
    svc = CatalogService(data)
    started = time.monotonic()
    first = svc.search_games("", limit=60)
    result: dict = {"tree": catalog.__file__, "stamp_before": stamp_before[0] if stamp_before else "",
                    "grouping_stamp": catalog._grouping_stamp(), "games": first["total"],
                    "first_search_games_seconds": round(time.monotonic() - started, 2)}
    with svc.store.connect() as conn:
        rows = conn.execute("SELECT id, url, game_key, lastmod, version, build, label, grp, title_verified, rank_key "
                            "FROM entries").fetchall()
        batches, clock = catalog._order_evidence(conn)
    games: dict[str, list] = collections.defaultdict(list)
    for row in rows:
        games[row["game_key"]].append(row)
    result["pages"] = len(rows)
    probe = Probe(catalog, catalog_titles, games, batches, clock)
    started = time.monotonic()
    base = probe.first_pages()
    stored = {key: max(rs, key=lambda r: r["rank_key"])["id"] for key, rs in games.items()}
    result["recomputed_first_pages_equal_stored"] = sum(base[k][0] == stored[k] for k in games) == len(games)
    result["rank_all_games_seconds"] = round(time.monotonic() - started, 2)
    if orders:  # every game's pages newest first, by slug (scratch only: about 5 MB)
        ids = {r["id"]: slug(r["url"]) for r in rows}
        Path(orders).write_text(json.dumps({k: [ids[e] for e in v] for k, v in base.items()}))
    result["kind4_day_shaped_steam_builds"] = probe.kind4(base)
    result["kind3_ymd_builds"] = probe.kind3(base)
    result["kind1_decimal_versions"] = probe.kind1(base)
    result["kind2_numbers_beside_dotted"] = probe.kind2(base)
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    summary = {k: ({x: y for x, y in v.items() if not isinstance(y, list | dict) or x == "by_group"}
                   | {"candidate_changes": v["candidate"]["changed_first_page"]} if isinstance(v, dict) else v)
               for k, v in result.items()}
    print(json.dumps(summary, indent=1))


def compare(base_orders: str, branch_orders: str, base_out: str, out: str) -> None:
    """Every game whose order the branch changes, and whether a kind's candidate in the base run predicted it."""
    old, new = json.loads(Path(base_orders).read_text()), json.loads(Path(branch_orders).read_text())
    probe = json.loads(Path(base_out).read_text())
    predicted = {kind: {e["game"] for e in probe[kind]["candidate"]["reordered"]}
                 for kind in ("kind4_day_shaped_steam_builds", "kind3_ymd_builds", "kind1_decimal_versions")}
    changed, reordered = [], 0
    for key, pages in old.items():
        if new[key] == pages:
            continue
        reordered += 1
        if new[key][0] != pages[0]:
            changed.append({"game": key, "old": pages[0], "new": new[key][0],
                            "old_place_now": new[key].index(pages[0]) + 1,
                            "kinds": [k for k, games in predicted.items() if key in games]})
    result = {"games_reordered": reordered, "changed_first_page": len(changed),
              "reordered_predicted_by_a_candidate": sum(len(g) for g in predicted.values()),
              "changed": changed}
    Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "changed"}))


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        compare(*sys.argv[2:6])
    else:
        main(*sys.argv[1:5])
