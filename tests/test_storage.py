"""Storage: short-lived SQLite connections, games and run records."""

import threading

import pytest

from gamedock.errors import GameDockError
from gamedock.storage import Storage


@pytest.fixture
def store(tmp_path):
    return Storage(tmp_path / "data")


def test_game_roundtrip_and_list(store):
    store.insert_game("g1", {"name": "A", "status": "new"})
    store.insert_game("g2", {"name": "B", "status": "new"})
    assert store.get_game("g1")["name"] == "A"
    assert [g["name"] for g in store.list_games()] == ["A", "B"]


def test_update_and_delete_only_touch_registration(store, tmp_path):
    keep = tmp_path / "prefix"
    keep.mkdir()
    (keep / "save.sav").write_text("x")
    store.insert_game("g1", {"name": "A", "prefix_path": str(keep)})
    store.update_game("g1", {"name": "A2"})
    assert store.get_game("g1")["name"] == "A2"
    store.delete_game("g1")
    assert store.list_games() == []
    assert (keep / "save.sav").read_text() == "x"


def test_missing_game_raises_readable_error(store):
    with pytest.raises(GameDockError, match="no existe"):
        store.get_game("nope")


def test_run_record_persists_across_instances(tmp_path):
    first = Storage(tmp_path / "d")
    first.insert_game("g1", {"name": "A"})
    first.set_run("g1", {"pid": 42, "pid_start": "123", "state": "running"})
    again = Storage(tmp_path / "d")
    assert again.get_run("g1")["pid"] == 42
    again.set_run("g1", {"state": "exited", "exit_code": 0})
    assert again.get_run("g1")["exit_code"] == 0
    assert again.get_run("g1")["pid"] == 42


def test_delete_game_clears_run_record(store):
    store.insert_game("g1", {"name": "A"})
    store.set_run("g1", {"pid": 1})
    store.delete_game("g1")
    assert store.get_run("g1") is None


def test_concurrent_threads_use_own_connections(store):
    errors = []

    def work(i):
        try:
            store.insert_game(f"g{i}", {"name": str(i)})
            store.get_game(f"g{i}")
        except Exception as exc:  # noqa: BLE001 - collected for assertion
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(store.list_games()) == 8
