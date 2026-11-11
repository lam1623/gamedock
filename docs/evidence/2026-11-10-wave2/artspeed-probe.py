"""Measure how fast catalog covers and game-page screenshots appear, over a copy of the owner's data (#15).

Copies gamedock.db and catalog.sqlite3 (sqlite backup API, read-only source) into ``--state`` unless they are
already there, builds the real MainWindow with the real services (offscreen), then:

1. waits ``--library-wait`` s on the library, opens the catalog and watches the first screen (1440x900) for
   ``--catalog-wait`` s, saving captures at 5 s and 15 s after the catalog opened;
2. scrolls one screen and watches ``--scroll-wait`` s;
3. opens each ``--game`` page (Satisfactory and one never opened) for ``--game-wait`` s each.

Every network request (through ``catalog_http.fetch_bytes``) is logged: host, kind (store search, app details,
CDN image, source page, robots, source image), the time spent waiting in Steam's token bucket, the transfer
time, the bytes and the HTTP status or error. After ``--cap`` requests every further request is refused
(``GameDockError``), so a run is bounded. Never clicks Instalar, never launches anything, never writes to the
owner's data. Run it twice on the same ``--state`` to measure a second visit (art cached by the first).

Usage: QT_QPA_PLATFORM=offscreen PYTHONPATH=<tree>/src python artspeed-probe.py --state DIR --out DIR --label L
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import threading
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--state", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--label", default="run")
parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/gamedock")
parser.add_argument("--size", default="1440x900")
parser.add_argument("--library-wait", type=float, default=3.0)
parser.add_argument("--catalog-wait", type=float, default=30.0)
parser.add_argument("--scroll-wait", type=float, default=20.0)
parser.add_argument("--game", action="append", default=None)
parser.add_argument("--game-wait", type=float, default=15.0)
parser.add_argument("--cap", type=int, default=150)
parser.add_argument("--page-reserve", type=int, default=30, help="requests of the cap kept for the game pages")
parser.add_argument("--art-running", type=int, default=0, help="override catalog_games.ART_RUNNING (0: keep)")
parser.add_argument("--art-queue", type=int, default=0, help="override catalog_games.ART_QUEUE (0: keep)")
args = parser.parse_args()
games_to_open = args.game or ["satisfactory", "projectzomboid"]
args.out.mkdir(parents=True, exist_ok=True)
for rel in ("gamedock.db", "catalog/catalog.sqlite3"):
    src_path, dst_path = args.source / rel, args.state / rel
    if dst_path.exists():
        continue
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(dst_path) as dst:
        src.backup(dst)

from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget  # noqa: E402

import gamedock  # noqa: E402
from gamedock import catalog_http, steam_store  # noqa: E402
from gamedock.errors import GameDockError  # noqa: E402
from gamedock.service import GameService  # noqa: E402
from gamedock.ui import catalog_games, covers  # noqa: E402
from gamedock.ui.window import MainWindow  # noqa: E402

T0 = time.monotonic()
requests: list[dict] = []
events: list[dict] = []
lock = threading.Lock()
local = threading.local()


def now() -> float:
    return round(time.monotonic() - T0, 3)


def mark(name: str, **extra) -> None:
    events.append({"t": now(), "event": name, **extra})


def kind_of(url: str) -> str:
    host = catalog_http.host_of(url)
    if "/api/storesearch" in url:
        return "store_search"
    if "/api/appdetails" in url:
        return "app_details"
    if "/IStoreBrowseService/GetItems" in url:
        return "store_items"
    if host in catalog_http.STEAM_HOSTS:
        return "cdn_image"
    if url.endswith("/robots.txt"):
        return "robots"
    if url.rsplit("?", 1)[0].lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        return "source_image"
    return "source_page"


# --- instrument Steam's token bucket (shared by the whole process) and the one fetch function ---------
_bucket_take = steam_store.SHARED_BUCKET.take


def timed_take(cancel=None, **kw):
    start = time.monotonic()
    try:
        return _bucket_take(cancel, **kw)
    finally:
        local.wait = getattr(local, "wait", 0.0) + time.monotonic() - start


steam_store.SHARED_BUCKET.take = timed_take
_fetch = catalog_http.fetch_bytes


def logged_fetch(url, limit, *a, **kw):
    waited = getattr(local, "wait", 0.0)
    local.wait = 0.0
    record = {"start": now(), "host": catalog_http.host_of(url), "kind": kind_of(url), "url": url[:160],
              "limiter_wait": round(waited, 3), "thread": threading.current_thread().name}
    with lock:
        record["n"] = len(requests) + 1
        requests.append(record)
        over = len(requests) > (args.cap if phase["name"] == "pages" else args.cap - args.page_reserve)
    if over:
        record.update(status="capped", transfer=0.0, bytes=0)
        raise GameDockError("probe request cap reached")
    start = time.monotonic()
    try:
        data, final = _fetch(url, limit, *a, **kw)
    except catalog_http.HTTPStatusError as exc:
        record.update(status=exc.status, transfer=round(time.monotonic() - start, 3), bytes=0)
        raise
    except BaseException as exc:
        record.update(status=type(exc).__name__, transfer=round(time.monotonic() - start, 3), bytes=0)
        raise
    record.update(status=200, transfer=round(time.monotonic() - start, 3), bytes=len(data))
    return data, final


catalog_http.fetch_bytes = logged_fetch
MainWindow.check_updates_on_start = lambda self: None  # never touch a checkout from a probe
if args.art_running:
    catalog_games.ART_RUNNING = args.art_running
if args.art_queue:
    catalog_games.ART_QUEUE = args.art_queue

app = QApplication([])
w, h = (int(v) for v in args.size.split("x"))
window = MainWindow(GameService(args.state))
window.resize(w, h)
window.show()
mark("window_shown")
shots: dict[str, str] = {}
art_seen: dict[str, float] = {}  # card key -> first time its cover pixmap was set
card_first_visible: dict[str, float] = {}
phase = {"name": "library"}


def workspace():
    return window.findChild(QWidget, "catalogWorkspace")


def poll_cards() -> None:
    ws = workspace()
    if ws is None or not ws.isVisible() or ws.stack.currentWidget() is not ws.browse_page:
        return
    for row in ws.grid.visible_rows():
        item = ws.grid.item(row)
        key = item.data(covers.KEY_ROLE)
        if not key or item.data(covers.KIND_ROLE) == "skeleton":
            continue
        card_first_visible.setdefault(key, now())
        if item.data(covers.ART_ROLE) is not None and key not in art_seen:
            art_seen[key] = now()


def settle(seconds: float, captures: dict[float, str] | None = None, start: float | None = None) -> None:
    end = time.monotonic() + seconds
    pending = dict(captures or {})
    base = start if start is not None else time.monotonic()
    while time.monotonic() < end:
        app.processEvents()
        poll_cards()
        for at, name in list(pending.items()):
            if time.monotonic() - base >= at:
                grab(name)
                del pending[at]
        time.sleep(0.02)


def grab(name: str) -> None:
    path = args.out / f"{args.label}-{name}-{args.size}.png"
    window.grab().save(str(path))
    shots[name] = str(path)


def click_text(*labels: str) -> str | None:
    for button in window.findChildren(QAbstractButton):
        if button.isVisible() and button.text().replace("&", "").strip() in labels:
            button.click()
            return button.text()
    return None


def visible_keys() -> list[str]:
    ws = workspace()
    out = []
    for row in ws.grid.visible_rows():
        item = ws.grid.item(row)
        key = item.data(covers.KEY_ROLE)
        if key and item.data(covers.KIND_ROLE) != "skeleton":
            out.append(key)
    return out


def screen_report(keys: list[str], opened: float) -> dict:
    times = sorted(round(art_seen[k] - opened, 2) for k in keys if k in art_seen and art_seen[k] >= opened - 0.01)
    cached_before = [k for k in keys if k in art_seen and art_seen[k] < opened - 0.01]
    return {
        "visible": len(keys),
        "with_art": len(times) + len(cached_before),
        "art_before_open": len(cached_before),
        "first_image_s": times[0] if times else None,
        "last_image_s": times[-1] if times else None,
        "with_art_at_5s": len(cached_before) + sum(1 for t in times if t <= 5.0),
        "with_art_at_15s": len(cached_before) + sum(1 for t in times if t <= 15.0),
        "per_card": {k: (round(art_seen[k] - opened, 2) if k in art_seen else None) for k in keys},
    }


settle(args.library_wait)
grab("library")
report: dict = {"label": args.label, "module": gamedock.__file__, "cap": args.cap,
                "art_running": catalog_games.ART_RUNNING, "art_queue": catalog_games.ART_QUEUE}
mark("catalog_click")
t_catalog = time.monotonic() - T0
click_text("Catálogo", "Catalog")
settle(args.catalog_wait, {5.0: "catalog-5s", 15.0: "catalog-15s"})
grab("catalog-end")
first_screen = visible_keys()
report["first_screen"] = screen_report(first_screen, t_catalog)
ws = workspace()
report["first_screen"]["cards_meta"] = {k: {f: ws._cards.get(k, {}).get(f) for f in ("title", "art_state")}
                                         for k in first_screen}

mark("scroll")
t_scroll = time.monotonic() - T0
bar = ws.grid.verticalScrollBar()
bar.setValue(bar.value() + ws.grid.viewport().height())
settle(args.scroll_wait)
second_screen = visible_keys()
report["second_screen"] = screen_report([k for k in second_screen if k not in first_screen], t_scroll)
grab("catalog-scrolled")

report["pages"] = {}
phase["name"] = "pages"
for key in games_to_open:
    mark("open_game", key=key)
    t_open = time.monotonic()
    ws.show_game(key)
    page = ws.game_page
    seen: dict[str, float] = {}
    end = t_open + args.game_wait
    while time.monotonic() < end:
        app.processEvents()
        elapsed = round(time.monotonic() - t_open, 2)
        if page.hero.has_hero():
            seen.setdefault("hero_painted", elapsed)
        if page._page.get("cover_path"):
            seen.setdefault("cover_path", elapsed)
        if page._page.get("screenshot_paths"):
            seen.setdefault("screenshot_paths", elapsed)
        icons = [not b.icon().isNull() for b in page.shot_buttons if b.isVisibleTo(page)]
        if icons and any(icons):
            seen.setdefault("first_shot_painted", elapsed)
        if icons and all(icons):
            seen.setdefault("all_shots_painted", elapsed)
        time.sleep(0.02)
    grab(f"game-{key}")
    if page._shots:  # the strip's first screenshot opened: thumbnail at once, then the full-size file
        t_shot = time.monotonic()
        page._open_shot(0)
        dialog = window.findChild(QWidget, "shotDialog")
        view = dialog.findChild(QWidget, "shotView") if dialog is not None else None
        while view is not None and time.monotonic() - t_shot < 8:
            app.processEvents()
            source = str(view.property("shotSource") or "")
            if source:
                seen.setdefault("shot_view_painted", round(time.monotonic() - t_shot, 2))
            if "/full" in source:
                seen["full_shot_painted"] = round(time.monotonic() - t_shot, 2)
                break
            time.sleep(0.02)
        if dialog is not None:
            dialog.reject()
            settle(0.2)
    report["pages"][key] = {"times_s": seen, "shots": len(page._page.get("screenshot_paths") or []),
                            "hero": bool(page._page.get("hero_path"))}
    ws.show_browse()
    settle(0.5)


def summary(rows: list[dict]) -> dict:
    out: dict = {}
    for row in rows:
        k = out.setdefault(row["kind"], {"count": 0, "limiter_wait_s": 0.0, "transfer_s": 0.0, "bytes": 0,
                                          "statuses": {}})
        k["count"] += 1
        k["limiter_wait_s"] = round(k["limiter_wait_s"] + row.get("limiter_wait", 0.0), 3)
        k["transfer_s"] = round(k["transfer_s"] + row.get("transfer", 0.0), 3)
        k["bytes"] += row.get("bytes", 0)
        status = str(row.get("status"))
        k["statuses"][status] = k["statuses"].get(status, 0) + 1
    for k in out.values():
        k["mean_limiter_wait_s"] = round(k["limiter_wait_s"] / k["count"], 3)
        k["mean_transfer_s"] = round(k["transfer_s"] / k["count"], 3)
    return out


report["requests_total"] = len(requests)
report["by_kind"] = summary(requests)
report["events"] = events
report["requests"] = requests
report["shots"] = shots
report["seconds"] = now()
(args.out / f"{args.label}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(json.dumps({k: report[k] for k in ("label", "module", "requests_total", "by_kind", "seconds")},
                 indent=1))
for name in ("first_screen", "second_screen"):
    print(name, {k: v for k, v in report[name].items() if k not in ("per_card", "cards_meta")})
print("pages", json.dumps(report["pages"]))
window.close()
ws.cancel_all()
settle(2.0)
