"""Cross-branch end-to-end checks of the redesign backends (parent-owned; issues #4, #5, #6, #7).

Real CatalogService (grouped games), InstallService, GameService, settings and updates.check_all,
against a local HTTP server. No Wine, Proton, installer or game process runs: the install runner is
the fake from test_install_pipeline, the Proton runtime is a stub, the portal health is a stub.
"""
# ruff: noqa: F811  (fixtures imported from sibling test modules are used as arguments)
from __future__ import annotations

from pathlib import Path

from test_catalog import allow_loopback, make_service, site_factory  # noqa: F401
from test_catalog_games import dated_index, pages_set
from test_install_pipeline import EXE, PORTABLE, PORTABLE_V2, env, make_zip  # noqa: F401

from gamedock import updates
from gamedock.catalog import _entry_id
from gamedock.service import GameService

RUNTIME = {"id": "flatpak:Proton - Experimental", "name": "Proton - Experimental", "backend": "flatpak",
           "available": True}
DEAD = {"ok": False, "portal_path": "/run/user/1000/doc", "error": "Transport endpoint is not connected (errno 107)",
        "message": "El portal de documentos de Flatpak no responde en /run/user/1000/doc"}
HEALTHY = {"ok": True, "portal_path": "/run/user/1000/doc", "error": "", "message": ""}


def publish(env, slug: str, heading: str, archive: str, body: bytes, lastmod: str) -> str:
    """A catalog page with one direct link to its archive, indexed with ``lastmod``; returns its id."""
    url = f"{env.site.base}/{slug}/"
    link = f'<a class="gp-download-buttons" href="{env.site.base}/{archive}">Direct</a>'
    env.site.routes[f"/{slug}/"] = (f"<html><body><h1>{heading}</h1><article>{link}</article></body></html>".encode(),
                                    "text/html")
    env.site.routes[f"/{archive}"] = (body, "application/zip")
    env.catalog._save_batch([(url, lastmod)])
    return _entry_id(url)


def test_catalog_game_installs_with_one_click_then_updates_in_place(env):
    first = publish(env, "cinder-valley-free-download-v1-0-0", "Cinder Valley Free Download (v1.0.0)", "cv1.zip",
                    PORTABLE, "2026-11-01T00:00:00+00:00")
    found = env.catalog.search_games("cinder")
    assert found["total"] == 1
    card = found["items"][0]
    assert card["title"] == "Cinder Valley" and card["latest_label"] == "v1.0.0"

    done = env.service.start(card["key"], first)  # mode and shortcut come from the settings
    assert done["mode"] == "auto" and done["stage"] == "ready", done
    game = env.games.get_game(done["game_id"])
    assert game["source_key"] == card["key"] and game["source_entry_id"] == first
    assert game["installed_label"] == "v1.0.0" and game["installed_by"] == "gamedock"
    assert env.desktops == [game["id"]]

    env.catalog.set_library(env.games.list_games())
    installed = env.catalog.search_games("", filter="installed")["items"]
    assert [c["installed_game_id"] for c in installed] == [game["id"]]
    assert installed[0]["update_available"] is False
    env.games.update_settings({"check_app_updates": False, "auto_refresh_catalog": False})
    assert updates.check_all(env.games, catalog=env.catalog)["games"] == []

    second = publish(env, "cinder-valley-free-download-v1-1-0", "Cinder Valley Free Download (v1.1.0)", "cv2.zip",
                     PORTABLE_V2, "2026-11-08T00:00:00+00:00")
    report = updates.check_all(env.games, catalog=env.catalog)
    assert report["errors"] == []
    assert report["games"] == [{"game_id": game["id"], "name": game["name"], "key": card["key"], "entry_id": second,
                                "current_label": "v1.0.0", "new_label": "v1.1.0"}]
    env.catalog.set_library(env.games.list_games())
    assert [c["key"] for c in env.catalog.search_games("", filter="updates")["items"]] == [card["key"]]

    save = Path(game["userdata_path"]) / "SaveGames" / "slot1.sav"
    save.parent.mkdir(parents=True)
    save.write_bytes(b"progress")
    upd = env.service.start(card["key"], second, update_game_id=game["id"])
    assert upd["stage"] == "ready" and upd["game_id"] == game["id"], upd
    new = env.games.get_game(game["id"])
    assert Path(new["exe"]).read_bytes().endswith(b"v2")
    assert new["prefix_path"] == game["prefix_path"] and new["userdata_path"] == game["userdata_path"]
    assert save.read_bytes() == b"progress" and len(env.games.list_games()) == 1
    assert new["previous_install_dir"] == game["install_dir"] and new["installed_label"] == "v1.1.0"
    env.catalog.set_library(env.games.list_games())
    assert updates.check_all(env.games, catalog=env.catalog)["games"] == []
    # only the shipped DirectX of the first release ran, through the fake runner
    assert [Path(c["exe"]).name for c in env.runner.calls] == ["DXSETUP.exe"]


def test_a_dead_portal_during_install_offers_repair_and_resumes_without_downloading(env, monkeypatch):
    archive = make_zip({"Glass Harbor/GlassHarbor.exe": EXE, "Glass Harbor/Content/data.pak": b"x"})
    entry = publish(env, "glass-harbor-free-download-v2-0", "Glass Harbor Free Download (v2.0)", "gh.zip", archive,
                    "2026-11-02T00:00:00+00:00")
    # the real preparation (#7 portal check) with a stub runtime: nothing sandboxed can start
    monkeypatch.setattr(env.games, "prepare_game", GameService.prepare_game.__get__(env.games))
    monkeypatch.setattr(env.games, "_runtime_for", lambda game: RUNTIME)
    health = {"now": DEAD}
    monkeypatch.setattr(env.games, "sandbox_health", lambda: health["now"])

    failed = env.service.start("", entry)
    assert failed["stage"] == "failed", failed
    assert failed["action"] == "repair_sandbox"
    assert "portal" in failed["error"].lower() and "VC++" not in failed["error"]
    game = env.games.get_game(failed["game_id"])
    assert game["status"] == "failed" and "portal" in game["last_error"].lower()
    assert env.site.count("/gh.zip") == 1

    health["now"] = HEALTHY  # what Reparar does, through GameService.repair_sandbox
    done = env.service.resume(failed["id"])
    assert done["stage"] == "ready" and done["action"] == "", done
    assert env.site.count("/gh.zip") == 1  # resumed from preparing: nothing downloaded again
    assert env.games.get_game(done["game_id"])["status"] == "prepared"
    assert env.runner.calls == []  # no shipped redistributable, nothing ran


def test_check_all_refreshes_a_missing_catalog_index_incrementally(tmp_path, site_factory):
    site = site_factory({})
    site.routes["/sitemap_index.xml"] = dated_index(site.base, ("post-sitemap.xml", "2026-11-01T00:00:00+00:00"))
    site.routes["/post-sitemap.xml"] = pages_set(site.base, ("cinder-valley-free-download-v1-0-0",
                                                             "2026-11-01T00:00:00+00:00"))
    catalog = make_service(tmp_path, site)
    games = GameService(tmp_path / "data")
    games.update_settings({"check_app_updates": False})
    assert catalog.index_age() is None

    report = updates.check_all(games, catalog=catalog)
    assert report["errors"] == [] and report["catalog"]["refreshed"] is True
    assert report["catalog"]["age_seconds"] is not None and report["catalog"]["age_seconds"] < 60
    assert catalog.search_games("cinder")["total"] == 1
    reads = [h for h in site.hits if h.startswith("/post-sitemap")]

    again = updates.check_all(games, catalog=catalog)  # fresh index: no refresh, no sitemap read
    assert again["errors"] == [] and again["catalog"]["refreshed"] is False
    assert [h for h in site.hits if h.startswith("/post-sitemap")] == reads
