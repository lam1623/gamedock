"""Fake backends that follow docs/redesign-contract.md, for UI work before the real services land.

Owner: the parent. The UI child may ask for additions in its handoff. tests/test_redesign_contract.py
keeps every fake method's signature identical to the real one, so the UI cannot drift from the
contract by building against these fakes.
"""
from __future__ import annotations

import functools
import struct
import threading
import time
import uuid
import zlib
from pathlib import Path

from gamedock.errors import GameDockError
from gamedock.settings import DEFAULTS

# ---- deterministic PNG fixtures ---------------------------------------------------------------


def write_png(path: Path, width: int, height: int, left: tuple, right: tuple, *, alpha: bool = False) -> Path:
    """A horizontal gradient from ``left`` to ``right`` (RGB); edges keep their exact colours."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png_bytes(width, height, tuple(left), tuple(right), alpha))
    return path


@functools.lru_cache(maxsize=256)
def _png_bytes(width: int, height: int, left: tuple, right: tuple, alpha: bool) -> bytes:
    """Encoded PNG of the gradient; cached, since fixtures reuse a few sizes and palettes."""
    # one row computed once, then repeated: every row of the gradient is identical except the
    # alpha bands, so this is O(width) Python work instead of O(width * height)
    row_rgb = bytearray()
    for x in range(width):
        t = x / max(1, width - 1)
        row_rgb.extend(round(a + (b - a) * t) for a, b in zip(left, right, strict=True))
    if alpha:
        opaque = bytearray()
        clear = bytearray()
        for i in range(0, len(row_rgb), 3):
            opaque.extend(row_rgb[i:i + 3] + b"\xff")
            clear.extend(row_rgb[i:i + 3] + b"\x00")
        rows = b"".join(b"\x00" + (clear if (y < height // 6 or y > height * 5 // 6) else opaque)
                        for y in range(height))
    else:
        rows = (b"\x00" + bytes(row_rgb)) * height
    raw = zlib.compress(rows, 6)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    color_type = 6 if alpha else 2
    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


PALETTE = [
    ((52, 40, 120), (190, 90, 60)), ((20, 90, 110), (230, 200, 90)), ((110, 30, 50), (240, 150, 170)),
    ((30, 60, 40), (150, 220, 120)), ((60, 60, 70), (200, 200, 215)), ((90, 50, 20), (250, 190, 110)),
]
TITLES = [
    "Northwind Foundry", "Cinder Valley", "Orbital Freight Co.", "The Last Lighthouse", "Glass Harbor",
    "Rustbelt Rally", "Hollow Crown", "Deep Signal", "Ember & Ash", "Paper Kingdoms", "Tidal Engine",
    "Moonlit Orchard", "Ironclad Tactics II", "Quiet Machines", "Velvet Circuit", "Sundial", "Frostline",
    "Copper Sky", "Wayfarer's Inn", "Neon Drift", "Atlas Protocol", "Stone & Thread", "Lantern Fields",
    "Red Meridian", "Saltmarsh", "Clockwork Bay", "Driftwood", "Polar Station", "Kite Runner Racing",
    "Brass Monsoon", "Second Sun", "The Long Road North", "Mirror Lake", "Cobalt Nights", "Granite",
]


def art_set(root: Path, key: str, index: int) -> dict:
    left, right = PALETTE[index % len(PALETTE)]
    folder = root / "art" / key
    return {
        "cover_path": str(write_png(folder / "cover.png", 120, 180, left, right)),
        "hero_path": str(write_png(folder / "hero.png", 384, 124, right, left)),
        "logo_path": str(write_png(folder / "logo.png", 160, 60, (240, 240, 245), (200, 200, 210), alpha=True)),
        "screenshot_paths": [str(write_png(folder / f"shot{i}.png", 256, 144, left, right)) for i in range(3)],
    }


# ---- library -----------------------------------------------------------------------------------


class FakeGameService:
    """Library facade with the contract's GameService surface."""

    def __init__(self, root: Path, *, games: int = 3) -> None:
        self.data_dir = Path(root)
        self.calls: list[tuple] = []
        self._settings = dict(DEFAULTS)
        self._games: dict[str, dict] = {}
        self.update_report = {
            "checked_at": time.time(),
            "app": {"current": "0.1.0+a5f0a58", "latest": "0.2.0+0c0ffee", "available": True,
                    "can_apply": True, "reason": "",
                    "commits": [{"sha": "0c0ffee", "title": "feat: redesign", "date": "2026-11-10"}]},
            "catalog": {"refreshed": False, "age_seconds": 7200, "error": ""},
            "games": [], "errors": [],
        }
        exe = self.data_dir / "games" / "fake.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"MZ")
        states = ["prepared", "new", "failed"]
        for i in range(games):
            art = art_set(self.data_dir, f"lib{i}", i)
            gid = str(uuid.UUID(int=i + 1))
            self._games[gid] = {
                "id": gid, "name": TITLES[i], "exe": str(exe), "platform": "windows",
                "working_dir": str(exe.parent), "args": [], "engine": "unreal" if i == 0 else "generic",
                "fullscreen": True, "renderer": "dx12", "runtime_id": "auto", "app_id": "",
                "prefix_path": str(self.data_dir / "prefix" / gid), "userdata_path": str(self.data_dir / "ud" / gid),
                "writable_game_dir": False, "cover_path": art["cover_path"], "hero_path": art["hero_path"],
                "logo_path": art["logo_path"], "art_appid": "", "source_key": f"game{i}",
                "source_entry_id": f"e{i}", "source_url": "", "installed_label": "v1.0",
                "installed_at": 0.0, "install_dir": "", "previous_install_dir": "",
                "installed_by": "gamedock" if i else "", "status": states[i % len(states)],
                "last_error": "Preparación fallida: portal" if states[i % len(states)] == "failed" else "",
            }
        if games > 1:
            first = next(iter(self._games.values()))
            self.update_report["games"] = [{
                "game_id": first["id"], "name": first["name"], "key": first["source_key"],
                "entry_id": "e0-new", "current_label": "v1.0", "new_label": "v1.1",
            }]

    # library
    def list_games(self) -> list[dict]:
        return [dict(g) for g in self._games.values()]

    def get_game(self, game_id: str) -> dict:
        if game_id not in self._games:
            raise GameDockError("Juego no encontrado")
        return dict(self._games[game_id])

    def add_game(self, values: dict) -> dict:
        gid = str(uuid.uuid4())
        self._games[gid] = {**next(iter(self._games.values()), {}), **values, "id": gid, "status": "new"}
        return dict(self._games[gid])

    def update_game(self, game_id: str, values: dict) -> dict:
        self._games[game_id].update(values)
        return dict(self._games[game_id])

    def remove_game(self, game_id: str) -> None:
        self.calls.append(("remove", game_id))
        self._games.pop(game_id)

    def list_runtimes(self) -> list[dict]:
        return [{"id": "flatpak:Proton - Experimental", "name": "Proton - Experimental", "backend": "flatpak"}]

    # software (#13): real signatures and shapes (docs/redesign-contract.md, "Software")
    def _fake_runners(self) -> list[dict]:
        base = {"backend": "flatpak", "source": "steam", "steam_root": "/steam", "runtime_path": "",
                "nvapi": "", "detected": {"version": "version file"}, "folder": ""}
        return [
            {**base, "id": "flatpak:Proton - Experimental", "name": "Proton - Experimental", "kind": "proton",
             "path": "/steam/steamapps/common/Proton - Experimental",
             "proton_path": "/steam/steamapps/common/Proton - Experimental/proton",
             "version": "experimental-11.0-20261014", "wine": "11.0", "dxvk": "v3.1.1-97-ga78a467ca",
             "vkd3d": "vkd3d-1.1-5656-g0bb64c56c", "runtime": "SteamLinuxRuntime_4", "available": True,
             "reason": ""},
            {**base, "id": "flatpak:Proton Hotfix", "name": "Proton Hotfix", "kind": "proton",
             "path": "/steam/steamapps/common/Proton Hotfix", "proton_path": "", "version": "", "wine": "",
             "dxvk": "", "vkd3d": "", "runtime": "", "available": False, "reason": "incomplete"},
        ] + [
            {**base, "id": f"flatpak:{folder}", "name": folder.removesuffix("-x86_64"), "kind": "ge-proton",
             "source": "compatibilitytools.d", "folder": folder, "path": f"/steam/compatibilitytools.d/{folder}",
             "proton_path": f"/steam/compatibilitytools.d/{folder}/proton", "version": folder.removesuffix("-x86_64"),
             "wine": "11.0-GE", "dxvk": "v2.7.1", "vkd3d": "v2.14.1", "runtime": "SteamLinuxRuntime_sniper",
             "available": True, "reason": ""}
            for folder in getattr(self, "installed_runners", [])
        ]

    def software_inventory(self, *, cancel=None) -> dict:
        runners = self._fake_runners()
        windows = [g for g in self._games.values() if g["platform"] == "windows"]
        runners[0]["games"] = [{"id": g["id"], "name": g["name"], "auto": g["runtime_id"] == "auto"}
                               for g in windows]
        runners[1]["games"] = []
        return {"runners": runners, "unmatched": [], "scanned_at": time.time(), "layers": [
            {"id": "dxvk", "name": "DXVK", "apis": ["dx9", "dx10", "dx11"], "target": "vulkan",
             "versions": {runners[0]["id"]: runners[0]["dxvk"]}},
            {"id": "vkd3d", "name": "VKD3D-Proton", "apis": ["dx12"], "target": "vulkan",
             "versions": {runners[0]["id"]: runners[0]["vkd3d"]}}]}

    def game_software(self, game_id: str) -> dict:
        game = self.get_game(game_id)
        runner = self._fake_runners()[0]
        unreal = game["engine"] == "unreal"
        return {
            "game_id": game_id, "platform": game["platform"], "engine": game["engine"],
            "runtime_id": game["runtime_id"], "auto": game["runtime_id"] == "auto", "runner": runner,
            "runners": [{"id": runner["id"], "name": runner["name"], "version": runner["version"],
                         "backend": "flatpak", "available": True}],
            "renderer": game["renderer"], "renderers": ["auto", "dx11", "dx12", "vulkan"] if unreal else ["auto"],
            "direct3d": {"exe": game["exe"], "imports": [], "apis": ["dx11", "dx12", "vulkan"] if unreal else ["dx11"],
                         "renderers": ["dx11", "dx12", "vulkan"] if unreal else [], "runtime_loaded": unreal,
                         "how": "unreal-rhi" if unreal else "imports", "error": ""},
            "prefix": {"path": game["prefix_path"], "exists": True, "kind": "proton", "proton_version": "11.0-100",
                       "built_by": "Proton - Experimental", "truncated": False, "detected": {},
                       "dependencies": [{"name": "Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.42.34438",
                                         "version": "14.42.34438.0", "publisher": "Microsoft Corporation",
                                         "view": "32", "component": False, "from_wine": False, "how": "registry"}],
                       "dlls": [{"family": "d3dx9", "files": 40, "native": [], "origin": "wine", "how": "PE header"}]},
        }

    def set_game_software(self, game_id: str, *, runtime_id=None, renderer=None) -> dict:
        self.calls.append(("set_game_software", game_id, runtime_id, renderer))
        values = {k: v for k, v in (("runtime_id", runtime_id), ("renderer", renderer)) if v is not None}
        return self.update_game(game_id, values)

    def runner_releases(self, *, cancel=None) -> list[dict]:
        self.calls.append(("runner_releases",))
        installed = set(getattr(self, "installed_runners", []))
        return [{"tag": tag, "name": tag, "date": date, "prerelease": False, "tarball_name": f"{tag}-x86_64.tar.gz",
                 "tarball_url": "", "size": 566859228, "checksum_url": "", "sha256": "",
                 "folder": f"{tag}-x86_64", "installed": f"{tag}-x86_64" in installed,
                 "target": "/steam/compatibilitytools.d"}
                for tag, date in (("GE-Proton11-12", "2026-11-03"), ("GE-Proton11-11", "2026-10-19"))]

    def install_runner(self, tag: str, *, progress=None, cancel=None) -> dict:
        self.calls.append(("install_runner", tag))
        gate = getattr(self, "install_gate", None)
        for phase, done in (("verify", 0), ("download", 283429614), ("download", 566859228), ("extract", 1)):
            if progress:
                progress({"phase": phase, "done": done, "total": 566859228 if phase == "download" else 1})
            if gate is not None:
                gate.wait(5)
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")
        if getattr(self, "install_error", ""):
            raise GameDockError(self.install_error)
        self.installed_runners = [*getattr(self, "installed_runners", []), f"{tag}-x86_64"]
        return {**self._fake_runners()[0], "id": f"flatpak:{tag}-x86_64", "name": tag, "kind": "ge-proton",
                "source": "compatibilitytools.d", "folder": f"{tag}-x86_64", "version": tag}

    def prepare_game(self, game_id: str) -> dict:
        self.calls.append(("prepare", game_id))
        self._games[game_id]["status"] = "prepared"
        return {"game_id": game_id, "status": "prepared", "message": "Preparado (no verificado en juego).",
                "checks": [{"name": "portal", "passed": True, "detail": "/run/user/1000/doc"}], "log_path": ""}

    def launch_game(self, game_id: str) -> dict:
        self.calls.append(("launch", game_id))
        self._games[game_id]["status"] = "running"
        return self.game_status(game_id)

    def game_status(self, game_id: str) -> dict:
        game = self._games[game_id]
        return {"game_id": game_id, "status": game["status"], "pid": 4242 if game["status"] == "running" else None,
                "exit_code": None, "log_path": "", "message": ""}

    def diagnose_game(self, game_id: str) -> dict:
        return {"game_id": game_id, "checks": [], "log_tail": "", "status": self._games[game_id]["status"]}

    def create_desktop(self, game_id: str, desktop: bool = True) -> dict:
        self.calls.append(("desktop", game_id, desktop))
        return {"game_id": game_id, "paths": []}

    # redesign contract
    def settings(self) -> dict:
        return dict(self._settings)

    def update_settings(self, values: dict) -> dict:
        unknown = set(values) - set(DEFAULTS)
        if unknown:
            raise GameDockError(f"Ajuste desconocido: {sorted(unknown)[0]}")
        self._settings.update(values)
        return dict(self._settings)

    def check_updates(self, *, progress=None, cancel=None) -> dict:
        self.calls.append(("check_updates",))
        return dict(self.update_report)

    def apply_app_update(self, *, progress=None, cancel=None) -> dict:
        self.calls.append(("apply_app_update",))
        return {"updated": True, "from": "0.1.0+a5f0a58", "to": "0.2.0+0c0ffee", "deps_changed": False,
                "restart": True, "message": "GameDock actualizado"}

    def restart_argv(self) -> list[str]:
        return ["python", "-m", "gamedock", "gui"]

    def sandbox_health(self) -> dict:
        return {"ok": True, "portal_path": "/run/user/1000/doc", "error": "", "message": ""}

    def repair_sandbox(self) -> dict:
        self.calls.append(("repair_sandbox",))
        return {"ok": True, "steps": [], "message": "Portal reparado"}

    def game_art(self, game_id: str, *, cancel=None) -> dict:
        return self.get_game(game_id)


# ---- catalog -----------------------------------------------------------------------------------


class FakeCatalog:
    """Catalog facade with the contract's grouped-game surface (plus stats/sync)."""

    def __init__(self, root: Path, *, count: int = 35, delay: float = 0.0) -> None:
        self.root = Path(root)
        self.delay = delay
        self.calls: list[tuple] = []
        self.library: list[dict] = []
        self._games: dict[str, dict] = {}
        for i in range(count):
            key = f"game{i}"
            title = TITLES[i % len(TITLES)] + ("" if i < len(TITLES) else f" {i}")
            art = art_set(self.root, key, i) if i % 7 != 3 else {
                "cover_path": "", "hero_path": "", "logo_path": "", "screenshot_paths": []}
            versions = [{
                "entry_id": f"e{i}-{v}", "url": f"https://example.invalid/{key}-{v}", "label": f"v1.{3 - v}",
                "version": f"1.{3 - v}", "edition": "Deluxe Edition" if v == 2 else "", "group": "",
                "date": f"2026-{10 - v:02d}-{1 + i % 27:02d}", "details_loaded": v == 0,
                "links": [
                    {"url": "https://pixeldrain.com/u/abc", "label": "Pixeldrain", "kind": "auto", "host": "pixeldrain.com"},
                    {"url": "https://gofile.io/d/x", "label": "Gofile", "kind": "manual", "host": "gofile.io"},
                ] if v == 0 else [],
                "recommended_link": "https://pixeldrain.com/u/abc" if v == 0 else "",
            } for v in range(3)]
            self._games[key] = {
                "key": key, "title": title, "latest_label": versions[0]["label"],
                "latest_date": versions[0]["date"], "versions": len(versions),
                "cover_path": art["cover_path"], "art_state": "cached" if art["cover_path"] else "missing",
                "installed_game_id": "", "update_available": False,
                "description": "Construye, explora y automatiza en un mundo abierto.",
                "hero_path": art["hero_path"], "logo_path": art["logo_path"],
                "screenshot_paths": art["screenshot_paths"], "art_appid": "", "genres": ["Simulación"],
                "release_date": "2024-09-10", "_versions": versions,
            }

    def _wait(self, cancel) -> None:
        if self.delay:
            end = time.monotonic() + self.delay
            while time.monotonic() < end:
                if cancel is not None and cancel.is_set():
                    raise GameDockError("Cancelado")
                time.sleep(0.005)

    def _card(self, game: dict) -> dict:
        card = {k: v for k, v in game.items() if not k.startswith("_") and k not in (
            "description", "hero_path", "logo_path", "screenshot_paths", "art_appid", "genres", "release_date")}
        for record in self.library:
            if record.get("source_key") == game["key"]:
                card["installed_game_id"] = record["id"]
                card["update_available"] = record.get("installed_label") != game["latest_label"]
        return card

    def stats(self) -> dict:  # real shape: last_sync is an ISO string
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 7200))
        return {"indexed": 95780, "last_sync": stamp, "complete": True}

    def sync_index(self, progress=None, cancel=None, *, incremental=False) -> dict:
        self.calls.append(("sync", incremental))
        if progress is not None:
            progress({"phase": "index", "done": 0, "total": 12, "message": "Índice leído"})
        self._wait(cancel)
        if progress is not None:
            progress({"phase": "index", "done": 12, "total": 12, "message": "Sitemaps leídos"})
        return {"indexed": 95780, "sitemaps_done": 12, "sitemaps_total": 12, "complete": True,
                "errors": [], "changed_sitemaps": 1 if incremental else 0}

    def index_age(self) -> float | None:
        return 7200.0

    def search_games(self, query: str = "", *, sort: str = "recent", offset: int = 0,
                     limit: int = 60, filter: str = "all", genre: str = "", decade: str = "",
                     tags=()) -> dict:  # #19: the facet filters, ignored here
        self._wait(None)
        items = [self._card(g) for g in self._games.values() if query.casefold() in g["title"].casefold()]
        if filter == "installed":
            items = [c for c in items if c["installed_game_id"]]
        elif filter == "updates":
            items = [c for c in items if c["update_available"]]
        items.sort(key=(lambda c: c["title"].casefold()) if sort == "az" else (lambda c: c["latest_date"]),
                   reverse=sort != "az")
        return {"total": len(items), "items": items[offset:offset + limit]}

    def get_game(self, key: str) -> dict:
        if key not in self._games:
            raise GameDockError("Juego no encontrado en el catálogo")
        game = self._games[key]
        page = {**self._card(game), **{k: game[k] for k in (
            "description", "hero_path", "logo_path", "screenshot_paths", "art_appid", "genres", "release_date")}}
        page["versions"] = [dict(v) for v in game["_versions"]]
        page["mark"] = getattr(self, "_marks", {}).get(key, "")
        return page

    def game_details(self, key: str, entry_id: str | None = None, *, cancel=None) -> dict:
        self.calls.append(("details", key, entry_id))
        self._wait(cancel)
        for version in self._games[key]["_versions"]:
            if entry_id in (None, version["entry_id"]):
                version["details_loaded"] = True
                version["links"] = version["links"] or [
                    {"url": "https://pixeldrain.com/u/def", "label": "Pixeldrain", "kind": "auto", "host": "pixeldrain.com"}]
                version["recommended_link"] = version["links"][0]["url"]
                break
        return self.get_game(key)

    # recommend_version reads each unread page like the real one fetches it: this long, cancellable
    recommend_page_seconds = 0.2

    def recommend_version(self, key: str, *, cancel=None) -> dict:
        """The newest version with an "auto" link; unread pages are read (at most RECOMMEND_PAGES beyond
        the newest). A page preset with links but ``details_loaded`` False reads as those links."""
        from gamedock.catalog import RECOMMEND_PAGES

        self.calls.append(("recommend", key))
        if key not in self._games:
            raise GameDockError("Juego no encontrado en el catálogo")
        checked = loaded = beyond = 0
        for index, version in enumerate(self._games[key]["_versions"]):
            if not version["details_loaded"]:
                if index and beyond >= RECOMMEND_PAGES:
                    break
                end = time.monotonic() + self.recommend_page_seconds
                while True:
                    if cancel is not None and cancel.is_set():
                        raise GameDockError("Cancelado")
                    if time.monotonic() >= end:
                        break
                    time.sleep(0.005)
                version["details_loaded"] = True
                version["links"] = version["links"] or [
                    {"url": "https://pixeldrain.com/u/def", "label": "Pixeldrain", "kind": "auto", "host": "pixeldrain.com"}]
                autos = [link["url"] for link in version["links"] if link.get("kind") == "auto"]
                version["recommended_link"] = autos[0] if autos else version["links"][0]["url"]
                loaded += 1
                beyond += 1 if index else 0
            checked += 1
            if any(link.get("kind") == "auto" for link in version["links"]):
                return {"key": key, "entry_id": version["entry_id"], "link": version["recommended_link"],
                        "checked": checked, "loaded": loaded, "page": self.get_game(key)}
        return {"key": key, "entry_id": "", "link": "", "checked": checked, "loaded": loaded,
                "page": self.get_game(key)}

    def game_art(self, key: str, *, hero: bool = False, screenshots: bool = False, cancel=None) -> dict:
        self.calls.append(("art", key, hero, screenshots))
        self._wait(cancel)
        return self.get_game(key)

    def game_screenshot(self, key: str, index: int, *, cancel=None) -> str:
        """The full-size screenshot (#15): the fake has only one size, so the strip's own file."""
        self.calls.append(("shot", key, index))
        self._wait(cancel)
        shots = self.get_game(key)["screenshot_paths"]
        return shots[index] if 0 <= index < len(shots) else ""

    def set_library(self, games: list[dict]) -> None:
        self.library = [dict(g) for g in games]

    # #14: marks and "Para ti" (real signatures; docs/redesign-contract.md, "Marks and Para ti")
    mark_seconds = 0.0  # set_mark waits this long (cancellation-free, like a local write)
    enrich_seconds = 0.0  # enrich_recommendations waits this long, cancellable

    def marks(self) -> dict[str, str]:
        return dict(getattr(self, "_marks", {}))

    def set_mark(self, key: str, mark: str) -> dict:
        self.calls.append(("mark", key, mark))
        if not isinstance(mark, str) or mark not in ("", "like", "love"):
            raise GameDockError("Marca no válida")
        if key not in self._games:
            raise GameDockError("Juego no encontrado en el catálogo")
        if self.mark_seconds:
            time.sleep(self.mark_seconds)
        marks = self.__dict__.setdefault("_marks", {})
        if mark:
            marks[key] = mark
        else:
            marks.pop(key, None)
        return {"key": key, "mark": mark}

    def recommend_games(self, *, limit: int = 30, cancel=None) -> dict:
        """Every unmarked, uninstalled game is "like" the loved game (else the liked one) with the lowest key."""
        self.calls.append(("recommend_games",))
        marks = self.marks()
        installed = {r.get("source_key") for r in self.library}
        result = {"items": [], "marked": len(marks), "pending": 0, "scored": len(self._games)}
        if not marks:
            return result
        loved = sorted(k for k, m in marks.items() if m == "love")
        reason = loved[0] if loved else sorted(marks)[0]
        for key, game in self._games.items():
            if key in marks or key in installed:
                continue
            result["items"].append({**self._card(game), "reason_key": reason,
                                    "reason_title": self._games[reason]["title"],
                                    "reason_mark": marks[reason], "score": 1.0})
        result["items"] = result["items"][:limit]
        return result

    def enrich_recommendations(self, *, progress=None, cancel=None) -> dict:
        self.calls.append(("enrich",))
        end = time.monotonic() + self.enrich_seconds
        while time.monotonic() < end:
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")
            time.sleep(0.005)
        return {"requests": 0, "items": 0, "matched": 0, "similar": 0, "errors": []}

    def check_game_updates(self, games: list[dict]) -> list[dict]:
        out = []
        for record in games:
            game = self._games.get(record.get("source_key", ""))
            if game and record.get("installed_label") != game["latest_label"]:
                out.append({"game_id": record["id"], "name": record["name"], "key": game["key"],
                            "entry_id": game["_versions"][0]["entry_id"],
                            "current_label": record.get("installed_label", ""), "new_label": game["latest_label"]})
        return out


# ---- installs ----------------------------------------------------------------------------------


class FakeInstalls:
    """InstallService with scripted outcomes: ``scenario`` is "ok", "choice" or "fail"."""

    STAGES = ("resolving", "downloading", "extracting", "installing", "detecting", "registering",
              "preparing", "shortcut")

    def __init__(self, games: FakeGameService, catalog: FakeCatalog, *, scenario: str = "ok",
                 step_delay: float = 0.0) -> None:
        self.games = games
        self.catalog = catalog
        self.scenario = scenario
        self.step_delay = step_delay
        self._items: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _new(self, key: str, entry_id: str, mode: str | None) -> dict:
        game = self.catalog.get_game(key) if key else {"title": "Local", "cover_path": "", "latest_label": ""}
        now = time.time()
        item = {"id": uuid.uuid4().hex, "key": key, "entry_id": entry_id, "title": game["title"],
                "label": game.get("latest_label", ""), "cover_path": game.get("cover_path", ""),
                "mode": mode or ("auto" if self.games.settings()["auto_install"] else "steps"),
                "stage": "queued", "waiting_for": "", "next_stage": "resolving", "progress": 0.0,
                "bytes_done": 0, "bytes_total": 4_500_000_000, "speed": 0.0, "eta_seconds": None,
                "message": "", "error": "", "action": "", "candidates": [], "game_id": "", "job_id": "",
                "created": now, "updated": now}
        with self._lock:
            self._items[item["id"]] = item
        return item

    def _emit(self, item: dict, report, **changes) -> None:
        item.update(changes, updated=time.time())
        if report is not None:
            report(dict(item))

    def _run(self, item: dict, progress, cancel, start_at: int = 0, choice: str | None = None) -> dict:
        for index in range(start_at, len(self.STAGES)):
            stage = self.STAGES[index]
            if cancel is not None and cancel.is_set():
                self._emit(item, progress, stage="cancelled", message="Cancelado")
                return dict(item)
            if item["mode"] == "steps" and index > start_at:
                self._emit(item, progress, stage="waiting", waiting_for="next_stage", next_stage=stage)
                return dict(item)
            if stage == "downloading":
                for part in range(1, 5):
                    self._emit(item, progress, stage=stage, progress=part / 4,
                               bytes_done=item["bytes_total"] * part // 4, speed=12_500_000.0, eta_seconds=(4 - part) * 90)
            elif stage == "detecting" and self.scenario == "choice" and not choice:
                self._emit(item, progress, stage="waiting", waiting_for="choice", next_stage="detecting",
                           candidates=[{"path": "C:/Game/Game.exe", "score": 0.6, "reason": "nombre"},
                                       {"path": "C:/Game/Launcher.exe", "score": 0.55, "reason": "raíz"}])
                return dict(item)
            elif stage == "preparing" and self.scenario == "fail":
                self._emit(item, progress, stage="failed", error="El sandbox de Flatpak no pudo iniciar",
                           next_stage="preparing", action="repair_sandbox")
                return dict(item)
            else:
                self._emit(item, progress, stage=stage, progress=1.0, waiting_for="")
            if self.step_delay:
                time.sleep(self.step_delay)
        game = self.games.add_game({"name": item["title"], "source_key": item["key"]})
        self._emit(item, progress, stage="ready", game_id=game["id"], message="Listo para jugar", waiting_for="")
        return dict(item)

    def start(self, key, entry_id, *, link_url=None, mode=None, shortcut=None, update_game_id=None,
              progress=None, cancel=None) -> dict:
        return self._run(self._new(key, entry_id, mode), progress, cancel)

    def start_local(self, path, *, name=None, mode=None, shortcut=None, progress=None,
                    cancel=None) -> dict:
        item = self._new("", "", mode)
        item["title"] = name or Path(path).stem
        return self._run(item, progress, cancel)

    def resume(self, install_id, *, choice=None, progress=None, cancel=None) -> dict:
        item = self._items[install_id]
        start_at = self.STAGES.index(item["next_stage"]) if item["next_stage"] in self.STAGES else 0
        # in steps mode _run performs exactly the stage at start_at, then waits before the next one
        return self._run(item, progress, cancel, start_at, choice)

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((dict(i) for i in self._items.values()), key=lambda i: i["created"], reverse=True)

    def get(self, install_id) -> dict:
        return dict(self._items[install_id])

    def dismiss(self, install_id) -> None:
        with self._lock:
            self._items.pop(install_id, None)
