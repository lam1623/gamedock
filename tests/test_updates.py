"""Issue #6: check_all builds the contract's UpdateReport, honouring the settings.

The catalog is the parent's contract fake (the grouped methods are written in parallel by the meta
child); the app check is replaced through ``selfupdate.check_app_update``. An autouse guard fails
the test if anything reaches the real git checkout.
"""
from __future__ import annotations

import json
import threading
import time

import pytest
from fakes_redesign import FakeCatalog

from gamedock import selfupdate, updates
from gamedock.errors import GameDockError
from gamedock.service import GameService

APP = {"current": "0.1.0+aaaaaaaaaa", "latest": "0.2.0+bbbbbbbbbb", "available": True, "can_apply": True,
       "reason": "", "commits": [{"sha": "bbbbbbbbbb", "title": "feat: New", "date": "2026-11-10T10:00:00+00:00"}]}
GAME_KEYS = {"game_id", "name", "key", "entry_id", "current_label", "new_label"}


@pytest.fixture(autouse=True)
def never_the_real_checkout(monkeypatch):
    def guard(package_dir=None):
        pytest.fail("a test reached the real git checkout")
    monkeypatch.setattr(selfupdate, "checkout_dir", guard)


class Catalog(FakeCatalog):
    """The contract fake with a settable index age and injectable failures."""

    def __init__(self, root, *, age=7200.0, fail=(), sync_result=None, delay=0.0):
        super().__init__(root, count=4, delay=delay)
        self.age = age
        self.fail = set(fail)
        self.sync_result = sync_result
        self.progress_seen = []

    def index_age(self):
        if "age" in self.fail:
            raise GameDockError("índice ilegible")
        return self.age

    def sync_index(self, progress=None, cancel=None, *, incremental=False):
        if "sync" in self.fail:
            raise GameDockError("sin conexión")
        result = super().sync_index(progress, cancel, incremental=incremental)
        if progress:
            progress({"phase": "index", "done": 1, "total": 1, "message": "sitemap-1.xml"})
        self.age = 1.0
        return self.sync_result if self.sync_result is not None else result

    def check_game_updates(self, games):
        self.calls.append(("updates", len(games)))
        if "games" in self.fail:
            raise NotImplementedError("CatalogService.check_game_updates: owned by the meta child")
        return super().check_game_updates(games)


@pytest.fixture
def service(tmp_path):
    svc = GameService(tmp_path / "data")
    exe = tmp_path / "g" / "Game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    svc.add_game({"name": "Instalado", "exe": str(exe), "source_key": "game0", "installed_label": "v1.0"})
    svc.add_game({"name": "Al día", "exe": str(exe), "source_key": "game1", "installed_label": "v1.3"})
    svc.add_game({"name": "Local", "exe": str(exe)})
    return svc


@pytest.fixture
def app_check(monkeypatch):
    calls = []

    def check(*, cancel=None, repo=None):
        calls.append(cancel)
        return dict(APP)
    monkeypatch.setattr(selfupdate, "check_app_update", check)
    return calls


def test_default_settings_build_the_full_report(service, tmp_path, app_check):
    catalog = Catalog(tmp_path / "cat")
    report = updates.check_all(service, catalog=catalog)
    assert set(report) == {"checked_at", "app", "catalog", "games", "errors"}
    assert abs(report["checked_at"] - time.time()) < 60
    assert report["app"] == APP and len(app_check) == 1
    assert report["catalog"] == {"refreshed": False, "age_seconds": 7200, "error": ""}
    assert ("sync", True) not in catalog.calls  # 2 h old < 12 h: no refresh
    assert report["games"] == [{"game_id": service.list_games()[0]["id"], "name": "Instalado", "key": "game0",
                                "entry_id": "e0-0", "current_label": "v1.0", "new_label": "v1.3"}]
    assert report["errors"] == []


@pytest.mark.parametrize(("age", "max_hours", "synced"), [
    (13 * 3600.0, 12, True), (None, 12, True), (7200.0, 1, True), (3599.0, 1, False), (7200.0, 12, False),
])
def test_catalog_refreshes_only_when_missing_or_too_old(service, tmp_path, app_check, age, max_hours, synced):
    service.update_settings({"catalog_max_age_hours": max_hours})
    catalog = Catalog(tmp_path / "cat", age=age)
    report = updates.check_all(service, catalog=catalog)
    assert (("sync", True) in catalog.calls) is synced
    assert ("sync", False) not in catalog.calls  # always incremental
    assert report["catalog"]["refreshed"] is synced
    assert report["catalog"]["age_seconds"] == (1 if synced else int(age))


def test_auto_refresh_off_never_syncs_but_reports_the_age(service, tmp_path, app_check):
    service.update_settings({"auto_refresh_catalog": False})
    catalog = Catalog(tmp_path / "cat", age=99 * 3600.0)
    report = updates.check_all(service, catalog=catalog)
    assert all(call[0] != "sync" for call in catalog.calls)
    assert report["catalog"] == {"refreshed": False, "age_seconds": 99 * 3600, "error": ""}


def test_app_check_off_is_never_called(service, tmp_path, app_check):
    service.update_settings({"check_app_updates": False})
    report = updates.check_all(service, catalog=Catalog(tmp_path / "cat"))
    assert app_check == [] and report["app"]["available"] is False and report["app"]["commits"] == []
    assert report["app"]["current"] and "desactivada" in report["app"]["reason"]


def test_game_check_off_lists_no_games(service, tmp_path, app_check):
    service.update_settings({"check_game_updates": False})
    catalog = Catalog(tmp_path / "cat")
    report = updates.check_all(service, catalog=catalog)
    assert report["games"] == [] and all(call[0] != "updates" for call in catalog.calls)


def test_everything_off_needs_no_catalog(service, app_check, monkeypatch):
    service.update_settings({"check_app_updates": False, "check_game_updates": False,
                             "auto_refresh_catalog": False})
    import gamedock.catalog as catalog_mod

    monkeypatch.setattr(catalog_mod, "CatalogService", lambda data_dir: pytest.fail("catalog built"))
    report = updates.check_all(service)
    assert report["catalog"] == {"refreshed": False, "age_seconds": None, "error": ""}
    assert report["errors"] == []


@pytest.mark.parametrize("part", ["sync", "app", "games", "age"])
def test_one_failing_part_never_hides_the_others(service, tmp_path, monkeypatch, part):
    def broken_app(*, cancel=None, repo=None):
        raise GameDockError("No se pudo consultar el repositorio remoto: timeout")
    if part == "app":
        monkeypatch.setattr(selfupdate, "check_app_update", broken_app)
    else:
        monkeypatch.setattr(selfupdate, "check_app_update", lambda *, cancel=None, repo=None: dict(APP))
    catalog = Catalog(tmp_path / "cat", age=13 * 3600.0, fail={part} - {"app"})
    report = updates.check_all(service, catalog=catalog)
    assert len(report["errors"]) == 1
    if part == "app":
        assert report["errors"][0].startswith("GameDock: ") and "timeout" in report["app"]["reason"]
        assert report["app"]["available"] is False
    else:
        assert report["app"] == APP
    if part in ("sync", "age"):
        assert report["errors"][0].startswith("Catálogo: ") and report["catalog"]["error"]
        assert report["catalog"]["refreshed"] is False
    else:
        assert report["catalog"]["error"] == ""
    if part == "games":
        assert report["games"] == [] and report["errors"][0].startswith("Juegos: ")
    else:
        assert [g["key"] for g in report["games"]] == ["game0"]


def test_an_incomplete_sync_is_an_error_not_a_refresh(service, tmp_path, app_check):
    catalog = Catalog(tmp_path / "cat", age=None, sync_result={
        "indexed": 10, "complete": False, "errors": ["sitemap-3.xml: HTTP 503"]})
    report = updates.check_all(service, catalog=catalog)
    assert report["catalog"]["refreshed"] is False and "HTTP 503" in report["catalog"]["error"]
    assert report["errors"] == ["Catálogo: sitemap-3.xml: HTTP 503"]
    assert [g["key"] for g in report["games"]] == ["game0"]


def test_game_items_follow_the_contract_shape(service, tmp_path, app_check):
    class Extra(Catalog):
        def check_game_updates(self, games):
            return [{**item, "internal": 1} for item in super().check_game_updates(games)] + ["bad"]

    report = updates.check_all(service, catalog=Extra(tmp_path / "cat"))
    assert [set(g) for g in report["games"]] == [GAME_KEYS]


def test_progress_names_each_part(service, tmp_path, app_check):
    events = []
    updates.check_all(service, catalog=Catalog(tmp_path / "cat", age=None), progress=events.append)
    phases = [e["phase"] for e in events]
    assert phases[0] == "catalog" and "app" in phases and "games" in phases and phases[-1] == "done"
    assert any(e.get("message") == "sitemap-1.xml" for e in events)  # sync progress is forwarded
    assert all(isinstance(e.get("message"), str) for e in events)


def test_cancel_before_start_raises(service, tmp_path, app_check):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GameDockError, match="^Cancelado$"):
        updates.check_all(service, catalog=Catalog(tmp_path / "cat"), cancel=cancel)
    assert app_check == []


def test_cancel_during_the_catalog_sync_raises_instead_of_reporting(service, tmp_path, app_check):
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    catalog = Catalog(tmp_path / "cat", age=None, delay=5.0)
    start = time.monotonic()
    with pytest.raises(GameDockError, match="^Cancelado$"):
        updates.check_all(service, catalog=catalog, cancel=cancel)
    assert time.monotonic() - start < 3 and app_check == []


def test_cancel_is_passed_to_the_app_check(service, tmp_path, app_check):
    cancel = threading.Event()
    updates.check_all(service, catalog=Catalog(tmp_path / "cat"), cancel=cancel)
    assert app_check == [cancel]


def test_without_a_catalog_one_is_built_on_the_data_dir(service, tmp_path, app_check, monkeypatch):
    import gamedock.catalog as catalog_mod

    built = []

    def factory(data_dir):
        built.append(data_dir)
        return Catalog(tmp_path / "cat")
    monkeypatch.setattr(catalog_mod, "CatalogService", factory)
    report = service.check_updates()  # GameService delegates without a catalog
    assert built == [service.data_dir] and [g["key"] for g in report["games"]] == ["game0"]


def test_unimplemented_catalog_methods_are_reported_not_raised(service, app_check):
    # The base CatalogService still raises NotImplementedError for the grouped methods (the meta
    # child writes them); check_all must still return the app part and name both failures.
    class Stubs:
        def index_age(self):
            raise NotImplementedError("CatalogService.index_age: owned by the meta child")

        def sync_index(self, progress=None, cancel=None, *, incremental=False):
            raise NotImplementedError("CatalogService.sync_index")

        def check_game_updates(self, games):
            raise NotImplementedError("CatalogService.check_game_updates: owned by the meta child")

    report = updates.check_all(service, catalog=Stubs())
    assert report["app"] == APP and report["games"] == []
    assert [e.split(":")[0] for e in report["errors"]] == ["Catálogo", "Juegos"]


# ---- M3: CLI ----------------------------------------------------------------------------

def _cli(argv, capsys):
    from gamedock import cli

    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, json.loads(captured.out or captured.err)


def test_cli_check_updates_prints_the_report(service, tmp_path, app_check, monkeypatch, capsys):
    import gamedock.catalog as catalog_mod

    monkeypatch.setattr(catalog_mod, "CatalogService", lambda data_dir: Catalog(tmp_path / "cat"))
    code, report = _cli(["--data-dir", str(service.data_dir), "check-updates"], capsys)
    assert code == 0 and report["app"] == APP and report["errors"] == []
    assert [g["key"] for g in report["games"]] == ["game0"]


def test_cli_check_updates_exits_non_zero_when_a_part_failed(service, tmp_path, app_check,
                                                              monkeypatch, capsys):
    import gamedock.catalog as catalog_mod

    monkeypatch.setattr(catalog_mod, "CatalogService",
                        lambda data_dir: Catalog(tmp_path / "cat", fail={"games"}))
    code, report = _cli(["--data-dir", str(service.data_dir), "check-updates"], capsys)
    assert code == 1 and report["errors"][0].startswith("Juegos: ") and report["app"] == APP


def test_cli_parser_lists_the_update_commands():
    from gamedock import cli

    parser = cli.make_parser()
    assert parser.parse_args(["check-updates"]).command == "check-updates"
    assert parser.parse_args(["update"]).command == "update"
