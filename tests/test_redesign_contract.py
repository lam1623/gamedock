"""Pins the redesign contract: fakes match the real signatures; record fields and settings validate."""
from __future__ import annotations

import inspect
import json

import pytest
from fakes_redesign import FakeCatalog, FakeGameService, FakeInstalls, write_png

from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError
from gamedock.install_pipeline import InstallService
from gamedock.service import RECORD_DEFAULTS, GameService
from gamedock.settings import DEFAULTS, Settings

CONTRACT_SERVICE = ("settings", "update_settings", "check_updates", "apply_app_update", "restart_argv",
                    "sandbox_health", "repair_sandbox", "game_art")
CONTRACT_CATALOG = ("search_games", "get_game", "game_details", "game_art", "set_library",
                    "check_game_updates", "index_age", "recommend_version", "game_screenshot",
                    "set_mark", "marks", "recommend_games", "enrich_recommendations")
CONTRACT_INSTALLS = ("start", "start_local", "resume", "list", "get", "dismiss")


def _params(func) -> list[tuple[str, object, object]]:
    sig = inspect.signature(func)
    return [(p.name, p.kind, p.default) for p in sig.parameters.values()]


@pytest.mark.parametrize(("fake", "real", "names"), [
    (FakeGameService, GameService, CONTRACT_SERVICE),
    (FakeCatalog, CatalogService, CONTRACT_CATALOG),
    (FakeInstalls, InstallService, CONTRACT_INSTALLS),
])
def test_fakes_keep_the_real_signatures(fake, real, names):
    for name in names:
        assert _params(getattr(fake, name)) == _params(getattr(real, name)), name


def test_sync_index_accepts_incremental_keyword():
    # the meta child adds ``incremental`` to CatalogService.sync_index; integration pins the real one
    assert "incremental" in inspect.signature(FakeCatalog.sync_index).parameters


def _exe(tmp_path):
    exe = tmp_path / "game" / "Game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    return exe


def test_new_record_fields_default_and_round_trip(tmp_path):
    service = GameService(tmp_path / "data")
    exe = _exe(tmp_path)
    hero = write_png(tmp_path / "hero.png", 8, 4, (0, 0, 0), (255, 255, 255))
    game = service.add_game({"name": "G", "exe": str(exe)})
    for key, default in RECORD_DEFAULTS.items():
        assert game[key] == default
    updated = service.update_game(game["id"], {
        "hero_path": str(hero), "art_appid": "526870", "source_key": "satisfactory",
        "installed_label": "v1.1", "installed_at": 12.5, "install_dir": str(tmp_path / "install"),
        "installed_by": "gamedock",
    })
    assert updated["hero_path"] == str(hero) and updated["installed_at"] == 12.5
    assert service.get_game(game["id"])["art_appid"] == "526870"


@pytest.mark.parametrize(("field", "value"), [
    ("hero_path", "relative.png"), ("logo_path", "/missing/logo.png"), ("art_appid", "12a"),
    ("installed_at", -1), ("installed_at", True), ("installed_by", "steam"), ("install_dir", "rel/dir"),
    ("source_key", "bad\nkey"),
])
def test_new_record_fields_are_validated(tmp_path, field, value):
    service = GameService(tmp_path / "data")
    game = service.add_game({"name": "G", "exe": str(_exe(tmp_path))})
    with pytest.raises(GameDockError):
        service.update_game(game["id"], {field: value})


def test_records_written_before_the_redesign_gain_defaults_without_rewrite(tmp_path):
    service = GameService(tmp_path / "data")
    game = service.add_game({"name": "G", "exe": str(_exe(tmp_path))})
    with service.storage._connect() as conn:
        stored = json.loads(conn.execute("SELECT data FROM games WHERE id=?", (game["id"],)).fetchone()[0])
        for key in RECORD_DEFAULTS:
            stored.pop(key)
        conn.execute("UPDATE games SET data=? WHERE id=?", (json.dumps(stored), game["id"]))
    listed = service.list_games()[0]
    assert all(listed[key] == default for key, default in RECORD_DEFAULTS.items())
    with service.storage._connect() as conn:
        raw = json.loads(conn.execute("SELECT data FROM games WHERE id=?", (game["id"],)).fetchone()[0])
    assert "hero_path" not in raw  # reading never rewrites the stored record


def test_settings_defaults_validation_and_persistence(tmp_path):
    settings = Settings(tmp_path)
    assert settings.get() == DEFAULTS
    changed = settings.update({"auto_install": False, "catalog_max_age_hours": 6, "language": "en"})
    assert changed["auto_install"] is False and Settings(tmp_path).get()["catalog_max_age_hours"] == 6
    for bad in ({"unknown": 1}, {"auto_install": "yes"}, {"catalog_max_age_hours": 0},
                {"catalog_max_age_hours": True}, {"language": "fr"}):
        with pytest.raises(GameDockError):
            settings.update(bad)
    assert Settings(tmp_path).get()["language"] == "en"


def test_settings_ignore_corrupt_or_foreign_values(tmp_path):
    (tmp_path / "settings.json").write_text('{"auto_install": "maybe", "language": "en"}')
    assert Settings(tmp_path).get() == {**DEFAULTS, "language": "en"}
    (tmp_path / "settings.json").write_text("{not json")
    assert Settings(tmp_path).get() == DEFAULTS


def test_service_settings_delegate_to_the_settings_file(tmp_path):
    service = GameService(tmp_path / "data")
    assert service.settings() == DEFAULTS
    service.update_settings({"create_shortcut": False})
    assert json.loads((tmp_path / "data" / "settings.json").read_text())["create_shortcut"] is False


def test_fake_install_flow_follows_the_contract(tmp_path):
    games = FakeGameService(tmp_path / "lib", games=1)
    catalog = FakeCatalog(tmp_path / "cat", count=3)
    snapshots = []
    ready = FakeInstalls(games, catalog).start("game0", "e0-0", progress=snapshots.append)
    assert ready["stage"] == "ready" and ready["game_id"]
    assert [s["stage"] for s in snapshots][:2] == ["resolving", "downloading"]
    stepped = FakeInstalls(games, catalog).start("game1", "e1-0", mode="steps")
    assert stepped["stage"] == "waiting" and stepped["waiting_for"] == "next_stage"
    chooser = FakeInstalls(games, catalog, scenario="choice")
    waiting = chooser.start("game2", "e2-0")
    assert waiting["waiting_for"] == "choice" and len(waiting["candidates"]) == 2
    done = chooser.resume(waiting["id"], choice=waiting["candidates"][0]["path"])
    assert done["stage"] == "ready"
