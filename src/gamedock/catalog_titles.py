"""Catalog page titles parsed into one game: display title, grouping key, version, edition, group, build.

A source page title (its real heading, or a label rebuilt from its URL slug) mixes the game's name
with site boilerplate ("Free Download", "Free Online Steam Games for PC"), a release version
("(v1.3.2)", "V1 3 2" in slugs, "Build 23531465"), a release group ("TENOKE", "HYPERVISOR-P2P",
"Repack") and sometimes an edition ("Deluxe Edition"). Pages of one game must share one ``key``:
the casefolded alphanumerics of the game title, with editions, versions, groups and site noise left
out. Real title words (a sequel's "II", "Soundtrack", "Remastered", "VR") stay in the key.

Pure functions, no I/O, no Qt.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from urllib.parse import unquote, urlsplit

__all__ = ["PARSER_VERSION", "decimal_identities", "game_key", "label_of", "parse_entry", "parse_title",
           "release_identities", "release_identity", "slug_text", "version_sort"]

# Bump when the parsing rules change: stored pages are re-parsed lazily on the next grouped query.
# 2: letters sort below numbers in version_sort (steer 1 measurement: 1.0.hf4 ranked over 1.0.2.0).
PARSER_VERSION = 2

# Release groups and distribution tags seen on the source (measured on the 2026-11-10 snapshot).
# English words that are also real titles ("Anomaly", "Reloaded", "Venom") are left out on purpose.
GROUPS = frozenset(
    """tenoke p2p gog rune skidrow tinyiso chronos i_know badkarma razor1911 razor unleashed flt
    dinobytes canek77 hypervisor goldberg doge 0xdeadcode 0xdeadc0de codex plaza cpy empress
    elamigos fitgirl dodi kaos darksiders simplex voksi hoodlum delusional ali213 3dm postmortem sse drmfree
    fckdrm repack proper voices38""".split()
)
# Words that never belong to a title once a version, build or group has started.
_TAIL_NOISE = frozenset(
    """early access hotfix hf beta alpha rc incl including dlc dlcs all update updates online coop
    co op multiplayer multi multilang crack cracked fix fixed and with plus the steam rip""".split()
)
_GROUP_CASE = {"p2p": "P2P", "gog": "GOG", "i_know": "I_KnoW", "0xdeadcode": "0xdeadcode",
               "repack": "Repack", "0xdeadc0de": "0xdeadc0de", "drmfree": "DRM-Free", "fckdrm": "FCKDRM", "canek77": "Canek77",
               "dinobytes": "DinoByteS", "goldberg": "Goldberg", "doge": "DOGE", "emu": "EMU"}

_EDITION_WORDS = frozenset(
    """deluxe definitive complete ultimate gold premium enhanced special collectors collector
    royal supporter digital extended legendary goty platinum limited standard anniversary
    galaxy vanguard juggernaut ultra elite evolved supreme rekindled infernal cultist""".split()
)
_BARE_EDITIONS = frozenset({"goty", "uncensored", "unrated", "deluxe", "complete", "enhanced",
                            "ultimate"})
_BUNDLE_WORDS = frozenset({"complete", "ultimate", "supporter", "deluxe", "premium"})
_ROMAN = frozenset({"ii", "iii", "iv", "vi", "vii", "viii", "ix", "xi", "xii", "xiii", "xiv", "xv",
                    "xvi"})

_SITE_NOISE = [
    re.compile(r"\bPC\s+game\s+via\s+Direct\s+Download\s+Links\b.*$", re.IGNORECASE),
    re.compile(r"\bFree\s+Online\s+Steam\s+Games?\s+for\s+PC\b", re.IGNORECASE),
    re.compile(r"\bSteam\s+Games?\s+for\s+PC\b", re.IGNORECASE),
    re.compile(r"\bFree\s+Down(?:load|laod)\b", re.IGNORECASE),
    re.compile(r"\bDirect\s+Download\b", re.IGNORECASE),
    re.compile(r"\bTorrent\b", re.IGNORECASE),
    re.compile(r"\bfor\s+PC\b", re.IGNORECASE),
    re.compile(r"\bFree\s+Online\b", re.IGNORECASE),
    re.compile(r"\bDownload\s*$", re.IGNORECASE),
]
_PAREN = re.compile(r"[(\[]([^()\[\]]*)[)\]]")
_PAREN_VERSION = re.compile(r"(?<![a-z])v\s?(\d[\w.\-]*)", re.IGNORECASE)
_PAREN_BUILD = re.compile(r"\bbuild\s*(\d{3,})", re.IGNORECASE)
_PAREN_NOISE = re.compile(r"\b(?:dlcs?|co-?op|multiplayer|online|update|repack|bonus|ost|"
                          r"soundtrack|crack|fix|uncensored|local|instalador|installer)\b", re.IGNORECASE)
_VERSION_TOKEN = re.compile(r"^v(\d[\w.]*)$", re.IGNORECASE)
_VERSION_PART = re.compile(r"^(?:\d[\da-z]*|[a-z]|[0-9a-f]{6,}|r\d+|b\d+|h\d+|f\d+|hf\d*|rc\d*)$",
                           re.IGNORECASE)
_MULTI = re.compile(r"^multi\d+$", re.IGNORECASE)
_SLUG_DEDUPE = re.compile(r"^v*vi\d+$")
_SLUG_ADDENDA = frozenset({"v", "vv", "all", "dlc", "dlcs", "incl", "inclu", "including"})
_TRANSLATE = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
                            "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " ",
                            "\u2122": "", "\u00ae": "", "\u00a9": ""})


def _normalize(text: str) -> str:
    # symbols first: NFKC would spell '™' as 'TM'
    text = unicodedata.normalize("NFKC", str(text or "").translate(_TRANSLATE)).translate(_TRANSLATE)
    return " ".join(text.split())


def game_key(title: str) -> str:
    """Casefolded alphanumerics of a game title ('&' reads 'and', so slugs and headings agree)."""
    text = _normalize(title).casefold().replace("&", " and ")
    return "".join(ch for ch in text if ch.isalnum())


def version_sort(version: str, build: str = "") -> str:
    """Sortable text for a version: numeric parts zero-padded, so a plain string order is right."""
    parts = re.findall(r"\d+|[a-z]+", f"{version or ''}".casefold())
    # 'n' numbers sort above 'a' letters at the same position: 1.0.hf4 (a hotfix of 1.0) is older than
    # 1.0.2.0, while an extension (1.0.8 -> 1.0.8.hf1, 0.7.053 -> 0.7.053a) is newer than its base
    padded = [f"n{p.zfill(12)}" if p.isdigit() else f"a{p}" for p in parts]
    text = ".".join(padded)
    if build:
        text = f"{text}~{build.zfill(12)}" if text else f"~{build.zfill(12)}"
    return text


def _day(text: str, posted: str = "") -> str:
    """'YYYYMMDD' when a name is a day written DDMMYYYY or DD.MM.YYYY (Remnant 2's "Build 29022024"), else ''.

    Measured on the owner's catalog (#17): 502 of the 507 "builds" of the 0xdeadcode group are such days, and no page
    reads only as MMDDYYYY. Not a day: a year before 2014 (the three seen, Dyson Sphere Program's "13102004", are Steam
    builds of games that did not exist then), or a day after `posted`, the page's lastmod (a page cannot name a day it
    was posted before: Back to the Dawn's "Build 15012039" of 2024 is a Steam build).
    """
    match = re.fullmatch(r"(\d\d)\.?(\d\d)\.?(20[1-3]\d)", text)
    if not match or (len(text) != 8 and text.count(".") != 2):
        return ""
    day, month, year = (int(part) for part in match.groups())
    try:
        moment = date(year, month, day)
    except ValueError:
        return ""
    if moment.year < 2014 or (posted[:10] and moment.isoformat() > posted[:10]):
        return ""
    return moment.strftime("%Y%m%d")


def release_identity(version: str, build: str, posted: str = "") -> tuple[str, str]:
    """(scheme, sortable value) of one release: two pages compare by value only within one scheme.

    Schemes: "build" (a store build number), "date" (v20250317, and days written DDMMYYYY or DD.MM.YYYY, even as a
    "build"), "number" (one integer, v162837, maybe with a letter hotfix: v0071h), "dotted" (v1.3.2, v0.9.3p1,
    1.0.8.hf1), or "" when the page names no release at all. `posted` (the page's lastmod) rules out days after it.
    release_identities reads a game's pages together.
    """
    if build and build.isdigit():
        day = _day(build, posted)
        return ("date", day) if day else ("build", build.zfill(12))
    text = (version or "").casefold()
    if not text or not text[0].isdigit():
        return "", ""
    if re.fullmatch(r"(?:19|20)\d{6}[a-z]*", text):
        return "date", text
    day = _day(text, posted)
    if day:
        return "date", day
    number = re.fullmatch(r"(\d+)([a-z]*)", text)
    if number:
        return "number", number.group(1).zfill(12) + number.group(2)
    return "dotted", version_sort(text)


def release_identities(releases: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """release_identity of every (version, build, posted) of ONE game, with bare counters read into their dotted family.

    A game whose dotted versions end in a counter (v1.1.0.24608 ... v1.1.11.26948; v0.100.055) sometimes names a
    release by that counter alone: Killer Bean's "v0059" ... "v0071h" continue v0.100.058 (Steam news: v0.100.055,
    then v0056), Luma Island's "v1.20139" is counter 20139 (2025), older than v1.1.0.24608. Such a name (a plain
    number with 3+ digits, or major.counter with 4+ digits) whose counter is within half to twice one of the family's
    counters takes the version of the family member with the highest counter not above it (else the lowest), its
    counter replaced: "0061" reads 0.100.0061, "1.20139" reads 1.1.0.20139, "46191" beside 1.0.0.46191 is that
    release.
    """
    identities = [release_identity(*release) for release in releases]
    family = []
    for (version, *_rest), (scheme, _value) in zip(releases, identities, strict=True):
        parts = re.fullmatch(r"(.*?)(\d+)(\D*)", version.casefold()) if scheme == "dotted" else None
        # a counter has 3+ digits (v0.100.055, v1.1.0.24608); v1.1.7's "7" is a patch number
        if parts and len(parts.group(2)) >= 3 and len(re.findall(r"\d+", version)) >= 3:
            family.append((int(parts.group(2)), parts.group(1)))
    if not family:
        return identities
    family.sort()
    majors = {prefix.split(".")[0] for _counter, prefix in family}
    for index, ((version, *_rest), (scheme, _value)) in enumerate(zip(releases, identities, strict=True)):
        text = version.casefold()
        bare = re.fullmatch(r"(\d{3,})([a-z]*)", text) if scheme == "number" else None
        two = re.fullmatch(r"(\d+)\.(\d{4,})([a-z]*)", text) if scheme == "dotted" else None
        if two and two.group(1) not in majors:
            two = None
        found = bare or two
        if not found:
            continue
        counter, suffix = found.groups()[-2:]
        # one series: Skyrim's GOG "v70738" is no counter of v1.6.1170 nor of v0.1.3905696
        if not any(value / 2 <= int(counter) <= value * 2 for value, _prefix in family):
            continue
        below = [prefix for value, prefix in family if value <= int(counter)]
        prefix = below[-1] if below else family[0][1]
        identities[index] = ("dotted", version_sort(f"{prefix}{counter}{suffix}"))
    return identities


def decimal_identities(identities: list[tuple[str, str]], releases: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """identities of ONE game, its two-part versions read as decimals (0.956 < 0.98) when its dated pages say so.

    `releases` holds each page's (version, trusted date): its lastmod, or "" when a re-date batch holds it. Only
    majors whose dotted versions all have two numeric parts qualify (Hellish Quart's 0.x beside its 2026.01.09.0).
    Each pair of them that the two readings order differently (0.956 and 0.98; 1.01 and 1.1, one release to the
    dotted reading), dated on two days, votes for the reading its dates follow. The decimals win with 2+ votes and 5
    times as many as the integers:
    Liar's Bar posted 0.956, 0.97, 0.98 (27 votes), its one page re-dated alone (v0.86 of 2026-04) votes against;
    Hades II's 0.102084 ... 0.125588 are counters (72 integer votes, none decimal) and keep the dotted reading.
    """
    pattern = re.compile(r"(\d+)\.(\d+)([a-z]*)")
    majors: dict[str, bool] = {}
    two: list[tuple[int, str, str, str]] = []  # (index, major, decimal value, trusted day)
    for index, ((version, dated), (scheme, _value)) in enumerate(zip(releases, identities, strict=True)):
        if scheme == "dotted" and "." in version:
            major, match = version.split(".")[0], pattern.fullmatch(version.casefold())
            majors[major] = majors.get(major, True) and match is not None
            if match:
                minor, suffix = match.group(2), match.group(3)
                # a shorter minor sorts below its zero extension (3.2 < 3.20), as in the dotted reading
                two.append((index, major,
                            version_sort(f"{major}.{minor.ljust(12, '0')}{len(minor):02d}{suffix}"), dated[:10]))
    two = [item for item in two if majors[item[1]]]

    def sign(a, b) -> int:
        return (a > b) - (a < b)

    votes = {True: 0, False: 0}  # does the decimal reading follow the dates?
    for position, (i, major_a, decimal_a, day_a) in enumerate(two):
        for j, major_b, decimal_b, day_b in two[position + 1:]:
            decimal = sign(decimal_a, decimal_b)
            # 1.01 and 1.1 are one release to the dotted reading (its values are equal), two to the decimal one
            if major_a != major_b or decimal == sign(identities[i][1], identities[j][1]) or not day_a or not day_b \
                    or day_a == day_b:
                continue
            votes[decimal == sign(day_a, day_b)] += 1
    if votes[True] < 2 or votes[True] < 5 * votes[False]:
        return identities
    out = list(identities)
    for index, _major, value, _day in two:
        out[index] = ("dotted", value)
    return out


def label_of(parsed: dict) -> str:
    """Short release label for the user: 'v1.3.2', 'Build 23531465', then the edition if any."""
    head = f"v{parsed['version']}" if parsed.get("version") else (
        f"Build {parsed['build']}" if parsed.get("build") else "")
    edition = parsed.get("edition", "")
    if head and edition:
        return f"{head} {edition}"
    return head or edition


def _split_groups(tokens: list[str]) -> list[str]:
    """'027-TENOKE' and 'HYPERVISOR-P2P' become separate tokens; 'Pac-Man' stays one."""
    out: list[str] = []
    for token in tokens:
        pieces = token.split("-")
        if len(pieces) > 1 and any(p.casefold() in GROUPS for p in pieces[1:]):
            out.extend(p for p in pieces if p)
        else:
            out.append(token)
    return out


def _group_name(token: str) -> str:
    low = token.casefold()
    return _GROUP_CASE.get(low, token.upper() if token.islower() or token.istitle() else token)


def _version_from_paren(text: str) -> tuple[str, str]:
    version = build = ""
    match = _PAREN_VERSION.search(text)
    if match:
        version = match.group(1).strip(".-")
    match = _PAREN_BUILD.search(text)
    if match:
        build = match.group(1)
    return version, build


def _strip_edition(words: list[str]) -> tuple[list[str], str]:
    """Trailing edition phrases ('Deluxe Edition', 'Directors Cut', 'GOTY') leave the title."""
    found: list[str] = []
    while len(words) > 1:
        low = [w.casefold().strip(".,:;") for w in words]
        if low[-1] == "edition" and len(words) > 2:
            take = 2
            if len(words) > 5 and low[-5:-1] == ["game", "of", "the", "year"]:
                take = 5
            elif len(words) > 3 and low[-3] in ("digital", "deluxe") and low[-2] in _EDITION_WORDS:
                take = 3
            elif len(words) > 3 and re.fullmatch(r"\d+(?:st|nd|rd|th)", low[-3]):
                take = 3
            elif low[-2] not in _EDITION_WORDS and low[-2] in ("championship", "game"):
                break
            found.insert(0, " ".join(words[-take:]))
            words = words[:-take]
        elif low[-1] == "cut" and len(words) > 2 and low[-2] in ("directors", "director's", "final",
                                                                   "extended"):
            found.insert(0, " ".join(words[-2:]))
            words = words[:-2]
        elif low[-1] == "bundle" and len(words) > 2 and low[-2] in _BUNDLE_WORDS:
            found.insert(0, " ".join(words[-2:]))
            words = words[:-2]
        elif low[-1] == "collection" and len(words) > 2 and low[-2] == "complete":
            found.insert(0, " ".join(words[-2:]))
            words = words[:-2]
        elif low[-1] in _BARE_EDITIONS:
            found.insert(0, words[-1])
            words = words[:-1]
        elif len(words) > 4 and low[-4:] == ["game", "of", "the", "year"]:
            found.insert(0, " ".join(words[-4:]))
            words = words[:-4]
        else:
            break
    return words, " ".join(found)


def _pretty(word: str, from_slug: bool) -> str:
    if from_slug and word.casefold() in _ROMAN:
        return word.upper()
    return word


def parse_title(raw: str, *, from_slug: bool = False) -> dict:
    """Split one page title into ``game``, ``key``, ``version``, ``edition``, ``group``, ``build``.

    ``from_slug`` marks a label rebuilt from a URL (lowercase words, versions without dots); it only
    changes the display casing of Roman numerals. The key never depends on it.
    """
    text = _normalize(raw)
    for pattern in _SITE_NOISE:
        text = pattern.sub(" ", text)
    version = build = ""

    def paren(match: re.Match) -> str:
        nonlocal version, build
        inner = match.group(1)
        v, b = _version_from_paren(inner)
        version, build = version or v, build or b
        if v or b or _PAREN_NOISE.search(inner) or inner.strip().startswith(("+", "&")):
            return " "
        return f" {inner} "

    text = _PAREN.sub(paren, text)
    text = re.sub(r"[()\[\]]", " ", text)
    text = re.sub(r"\s[+&]\s*(?:co-?op|online|multiplayer|all\s+dlcs?|dlcs?|update).*$", " ", text,
                  flags=re.IGNORECASE)
    tokens = _split_groups(text.split())

    groups: list[str] = []
    edition_tail: list[str] = []
    meta = len(tokens)
    for index, token in enumerate(tokens):
        if index == 0:
            continue
        low = token.casefold()
        if _VERSION_TOKEN.match(token):
            meta = index
            break
        if low == "build" and index + 1 < len(tokens) and re.fullmatch(r"\d{3,}", tokens[index + 1]):
            meta = index
            break
        if (low in GROUPS or _MULTI.match(token) or low in ("early", "hotfix")) and all(
            _is_tail(t) for t in tokens[index:]
        ):
            meta = index
            break
    title_words, tail = tokens[:meta], tokens[meta:]

    index = 0
    while index < len(tail):
        token = tail[index]
        low = token.casefold()
        match = _VERSION_TOKEN.match(token)
        if match and not version:
            parts = [match.group(1)]
            index += 1
            while index < len(tail) and _VERSION_PART.match(tail[index]) and not (
                tail[index].casefold() == "build"
            ) and tail[index].casefold() not in GROUPS:
                parts.append(tail[index])
                index += 1
            version = ".".join(parts).strip(".")
            continue
        if low == "build" and index + 1 < len(tail) and tail[index + 1].isdigit():
            build = build or tail[index + 1]
            index += 2
            continue
        if low in GROUPS:
            groups.append(_group_name(token))
        elif low in _EDITION_WORDS or low in _BARE_EDITIONS or low in ("edition", "cut", "directors"):
            edition_tail.append(token)
        index += 1

    # trailing group/noise words without a version ("Ritual Of Raven Tenoke", "Lonestar Early Access")
    while len(title_words) > 1:
        low = title_words[-1].casefold()
        if low in GROUPS:
            groups.insert(0, _group_name(title_words[-1]))
            title_words = title_words[:-1]
        elif _MULTI.match(low) or low in ("drm-free",):
            title_words = title_words[:-1]
        elif low == "unlocked" and title_words[-2].casefold() == "full" and len(title_words) > 2:
            title_words = title_words[:-2]
        elif low == "version" and tail and _VERSION_TOKEN.match(tail[0]):
            title_words = title_words[:-1]
        elif low in ("dlc", "dlcs") and len(title_words) > 2 and title_words[-2].casefold() in (
            "all", "incl", "inclu", "including"
        ):
            title_words = title_words[:-2]
            if len(title_words) > 1 and title_words[-1].casefold() in ("incl", "inclu", "including"):
                title_words = title_words[:-1]
        elif low == "access" and title_words[-2].casefold() == "early" and len(title_words) > 2:
            title_words = title_words[:-2]
        else:
            break

    title_words, edition = _strip_edition(title_words)
    if edition_tail and not edition:
        _rest, tail_edition = _strip_edition(["x", *edition_tail])
        edition = tail_edition
    game = " ".join(_pretty(w, from_slug) for w in title_words).strip(" -:,;.")
    key = game_key(game)
    if not key:  # the whole title was noise: fall back to everything readable in it
        game = _normalize(raw).strip(" -:,;.")
        key = game_key(game)
    seen: list[str] = []
    for group in groups:
        if group not in seen:
            seen.append(group)
    return {"game": game, "key": key, "version": version.casefold(), "edition": edition,
            "group": "-".join(seen), "build": build}


def _is_tail(token: str) -> bool:
    low = token.casefold()
    return bool(
        low in GROUPS or low in _TAIL_NOISE or _MULTI.match(token) or _VERSION_TOKEN.match(token)
        or re.fullmatch(r"\d[\da-z]*", low)
    )


def slug_text(url: str) -> str:
    """The title words of a page URL slug, with the site's 'free-download' and dedupe suffixes removed.

    '007-first-light-free-download-v1-1-0' gives '007 first light v1 1 0';
    'satisfactory-free-download-vi12' gives 'satisfactory'; 'x-free-download-2' gives 'x'.
    """
    slug = unquote(urlsplit(url).path.strip("/").rsplit("/", 1)[-1])
    tokens = [t for t in slug.split("-") if t]
    head, post = tokens, []
    for index in range(1, len(tokens)):
        if tokens[index] in ("download", "downlaod"):
            start = index - 1 if tokens[index - 1] == "free" else index
            head, post = tokens[:start], tokens[index + 1:]
            break
    # what follows 'free-download' is the site's own addendum: dedupe counters, 'all dlc' notes
    post = [t for t in post if not _SLUG_DEDUPE.match(t) and t not in _SLUG_ADDENDA]
    kept: list[str] = []
    index = 0
    while index < len(post):
        token = post[index]
        if _VERSION_TOKEN.match(token):
            kept.append(token)
            index += 1
            while index < len(post) and re.fullmatch(r"\d[\da-z]*", post[index]):
                kept.append(post[index])
                index += 1
            continue
        if token == "build" and index + 1 < len(post) and post[index + 1].isdigit():
            kept.extend(post[index:index + 2])
            index += 2
            continue
        if not token.isdigit():
            kept.append(token)
        index += 1
    words = head + kept
    return " ".join(w[:1].upper() + w[1:] for w in words) or slug


def parse_entry(title: str, url: str, verified: bool) -> dict:
    """Parse one stored page: its real heading when verified, else the words of its URL slug."""
    if verified and title.strip():
        parsed = parse_title(title)
        if parsed["key"]:
            if not parsed["version"] and not parsed["build"]:
                # some headings drop the version the slug still carries ('...-free-download-v1-1-0')
                guessed = parse_title(slug_text(url), from_slug=True)
                parsed["version"], parsed["build"] = guessed["version"], guessed["build"]
            return parsed
    return parse_title(slug_text(url), from_slug=True)
