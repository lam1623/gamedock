"""GameService end to end with isolated state, fake flatpak/gio and tiny native fixtures."""

import os
import stat
import sys
import time
from pathlib import Path

import pytest

from gamedock.errors import GameDockError
from gamedock.service import GameDockError as ExportedError
from gamedock.service import GameService

SRC = Path(__file__).resolve().parents[1] / "src"
STUB = "import sys; from gamedock.service import GameService; sys.exit(GameService(sys.argv[2]).run_game(sys.argv[4]))"
FAKE_FLATPAK = """#!/bin/sh
d="$FAKE_DIR"
printf '%s\\n' "$@" > "$d/last_call"
printf '%s\\n' "---" "$@" >> "$d/calls.log"
echo "fake flatpak output token=SUPERSECRET"
case "$*" in
  *vc_redist*) f="$d/redist_exit" ;;
  *) f="$d/game_exit" ;;
esac
c=0
[ -f "$f" ] && read -r c < "$f"
exit "$c"
"""
FAKE_GIO = """#!/bin/sh
if [ "$1" = set ]; then exit 0; fi
echo "metadata::trusted: true"
"""


def script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


def make_steam(home: Path) -> Path:
    root = home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    common = root / "steamapps/common"
    (common / "Proton - Experimental").mkdir(parents=True)
    (common / "Proton - Experimental/proton").write_text("#!/bin/sh\n")
    (common / "Proton - Experimental/toolmanifest.vdf").write_text(
        '"manifest"\n{\n "require_tool_appid" "4183110"\n}\n'
    )
    script(common / "SteamLinuxRuntime_4/_v2-entry-point", "")
    (root / "steamapps/appmanifest_4183110.acf").write_text(
        '"AppState"\n{\n "appid" "4183110"\n "installdir" "SteamLinuxRuntime_4"\n}\n'
    )
    return root


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    bindir = tmp_path / "bin"
    fake = tmp_path / "fake"
    fake.mkdir()
    script(bindir / "flatpak", FAKE_FLATPAK.split("\n", 1)[1])
    script(bindir / "gio", FAKE_GIO.split("\n", 1)[1])
    cfg = home / ".config"
    cfg.mkdir()
    (cfg / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Escritorio"\n')
    (home / "Escritorio").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setenv("FAKE_DIR", str(fake))
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    return {"home": home, "fake": fake, "tmp": tmp_path}


@pytest.fixture
def svc(env):
    return GameService(env["tmp"] / "data", worker_argv=[sys.executable, "-c", STUB])


def linux_game(tmp_path, body="echo hi\n", name="bin game") -> Path:
    return script(tmp_path / "games" / "linux dir" / name, body)


def windows_game(tmp_path, unreal=True) -> Path:
    root = tmp_path / "games" / "Win Game %ñ"
    if unreal:
        (root / "Engine").mkdir(parents=True)
    root.mkdir(parents=True, exist_ok=True)
    exe = root / "Game.exe"
    exe.write_text("MZ")
    return exe


def wait_for(fn, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timeout")


# ---- registry ---------------------------------------------------------------------------

def test_error_is_exported_from_service():
    assert ExportedError is GameDockError


def test_default_data_dir_follows_xdg(env):
    assert GameService().data_dir == env["home"] / ".local/share/gamedock"


def test_add_linux_game_defaults(svc, env):
    exe = linux_game(env["tmp"])
    game = svc.add_game({"name": "  Mi Linux  ", "exe": str(exe)})
    assert game["name"] == "Mi Linux"
    assert game["platform"] == "linux" and game["engine"] == "generic"
    assert game["fullscreen"] is False and game["renderer"] == "auto"
    assert game["working_dir"] == str(exe.parent)
    assert game["args"] == [] and game["status"] == "new" and game["last_error"] == ""
    assert game["runtime_id"] == "auto" and game["app_id"] == "" and game["cover_path"] == ""
    assert game["writable_game_dir"] is False
    assert Path(game["prefix_path"]).is_absolute() and Path(game["userdata_path"]).is_absolute()
    assert svc.get_game(game["id"]) == game
    assert [g["id"] for g in svc.list_games()] == [game["id"]]


def test_add_windows_unreal_defaults(svc, env):
    exe = windows_game(env["tmp"])
    game = svc.add_game({"name": "W", "exe": str(exe)})
    assert game["platform"] == "windows" and game["engine"] == "unreal"
    assert game["fullscreen"] is True and game["renderer"] == "dx12"
    assert game["prefix_path"].startswith(str(svc.data_dir))
    generic = svc.add_game({"name": "G", "exe": str(windows_game(env["tmp"] / "o", unreal=False))})
    assert generic["engine"] == "generic" and generic["fullscreen"] is False


@pytest.mark.parametrize(
    "values,msg",
    [
        ({"exe": "/x"}, "nombre"),
        ({"name": "a\nb", "exe": "/x"}, "no válido"),
        ({"name": "n"}, "ejecutable"),
        ({"name": "n", "exe": "relative.exe"}, "absoluta"),
        ({"name": "n", "exe": "/no/such/file.exe"}, "no existe"),
        ({"name": "n", "exe": "@", "renderer": "metal"}, "renderer"),
        ({"name": "n", "exe": "@", "app_id": "abc"}, "app_id"),
        ({"name": "n", "exe": "@", "bogus": 1}, "bogus"),
        ({"name": "n", "exe": "@", "id": "x"}, "id"),
        ({"name": "n", "exe": "@", "args": "notalist"}, "args"),
    ],
)
def test_add_game_validation(svc, env, values, msg):
    exe = linux_game(env["tmp"])
    values = {k: (str(exe) if v == "@" else v) for k, v in values.items()}
    with pytest.raises(GameDockError, match=msg):
        svc.add_game(values)


def test_linux_exe_must_be_executable_and_is_not_chmodded(svc, env):
    exe = linux_game(env["tmp"])
    exe.chmod(0o644)
    with pytest.raises(GameDockError, match="permiso de ejecución"):
        svc.add_game({"name": "n", "exe": str(exe)})
    assert stat.S_IMODE(exe.stat().st_mode) == 0o644
    assert exe.parent.stat().st_mode & 0o777 != 0o777


def test_update_game_edits_config_never_identity(svc, env):
    game = svc.add_game({"name": "A", "exe": str(linux_game(env["tmp"]))})
    updated = svc.update_game(game["id"], {"name": "B", "args": ["--x"], "fullscreen": True})
    assert updated["name"] == "B" and updated["args"] == ["--x"] and updated["fullscreen"] is True
    assert updated["id"] == game["id"] and updated["status"] == "new"
    for forbidden in ("id", "status", "pid", "last_error"):
        with pytest.raises(GameDockError, match=forbidden):
            svc.update_game(game["id"], {forbidden: "x"})


def test_get_unknown_game_raises(svc):
    with pytest.raises(GameDockError, match="no existe"):
        svc.get_game("missing")


def test_remove_game_keeps_every_file(svc, env):
    exe = windows_game(env["tmp"])
    game = svc.add_game({"name": "W", "exe": str(exe)})
    prefix = Path(game["prefix_path"])
    (prefix / "pfx").mkdir(parents=True)
    (prefix / "pfx/save.sav").write_text("save")
    svc.create_desktop(game["id"])
    svc.remove_game(game["id"])
    assert svc.list_games() == []
    assert exe.exists() and (prefix / "pfx/save.sav").read_text() == "save"
    assert not list((env["home"] / ".local/share/applications").glob("gamedock-*.desktop"))
    assert not list((env["home"] / "Escritorio").glob("gamedock-*.desktop"))


# ---- runtimes and prepare ---------------------------------------------------------------

def test_list_runtimes_is_real_only(svc, env):
    assert svc.list_runtimes() == []
    make_steam(env["home"])
    (rt,) = svc.list_runtimes()
    assert rt["backend"] == "flatpak" and rt["available"] is True
    assert rt["runtime_path"].endswith("SteamLinuxRuntime_4/_v2-entry-point")


def prepared_windows(svc, env, redist=True):
    make_steam(env["home"])
    exe = windows_game(env["tmp"])
    if redist:
        r = exe.parent / "Engine/Extras/Redist/en-us/vc_redist.x64.exe"
        r.parent.mkdir(parents=True)
        r.write_text("MZ")
    return svc.add_game({"name": "W", "exe": str(exe), "app_id": "526870"})


@pytest.mark.parametrize(
    "code,status,needle",
    [(0, "prepared", "instalado"), (1638, "prepared", "más reciente"), (5, "failed", "código 5")],
)
def test_prepare_windows_vc_redist_outcomes(svc, env, code, status, needle):
    game = prepared_windows(svc, env)
    (env["fake"] / "redist_exit").write_text(str(code % 256))  # exit status is 8 bits
    res = svc.prepare_game(game["id"])
    assert res["status"] == status and res["game_id"] == game["id"]
    vc = next(c for c in res["checks"] if c["name"] == "vc_redist")
    assert vc["passed"] is (status == "prepared") and needle in vc["detail"]
    assert Path(game["prefix_path"]).is_dir() and Path(game["userdata_path"]).is_dir()
    if status == "prepared":
        assert "compatible" not in res["message"].lower() and "verificado" in res["message"]
    assert svc.get_game(game["id"])["status"] == status
    call = (env["fake"] / "last_call").read_text()
    assert "vc_redist.x64.exe" in call and "/install" in call
    assert "SUPERSECRET" not in Path(res["log_path"]).read_text()


def test_prepare_without_runtime_is_actionable_failure(svc, env):
    exe = windows_game(env["tmp"])
    game = svc.add_game({"name": "W", "exe": str(exe)})
    res = svc.prepare_game(game["id"])
    assert res["status"] == "failed"
    rt = next(c for c in res["checks"] if c["name"] == "runtime")
    assert rt["passed"] is False and "Proton" in rt["detail"]
    assert svc.get_game(game["id"])["last_error"] != ""


def test_prepare_without_bundled_redist_is_not_fabricated(svc, env):
    game = prepared_windows(svc, env, redist=False)
    res = svc.prepare_game(game["id"])
    assert res["status"] == "prepared"
    vc = next(c for c in res["checks"] if c["name"] == "vc_redist")
    assert "no incluido" in vc["detail"].lower()
    assert not (env["fake"] / "last_call").exists()


def test_prepare_linux_needs_no_runtime(svc, env):
    game = svc.add_game({"name": "L", "exe": str(linux_game(env["tmp"]))})
    res = svc.prepare_game(game["id"])
    assert res["status"] == "prepared"
    assert not any(c["name"] == "runtime" for c in res["checks"])


# ---- launch / status / run --------------------------------------------------------------

def test_run_game_native_returns_real_exit_code_and_persists(svc, env):
    exe = linux_game(env["tmp"], "echo salida token=zzz\nexit 3\n")
    game = svc.add_game({"name": "L", "exe": str(exe), "args": ["a b"]})
    assert svc.run_game(game["id"]) == 3
    st = svc.game_status(game["id"])
    assert st["status"] == "failed" and st["exit_code"] == 3 and st["pid"] is None
    log = Path(st["log_path"]).read_text()
    assert "salida" in log and "zzz" not in log
    again = GameService(svc.data_dir)
    assert again.game_status(game["id"])["exit_code"] == 3
    assert again.get_game(game["id"])["status"] == "failed"


def test_run_game_clean_exit_is_exited(svc, env):
    game = svc.add_game({"name": "L", "exe": str(linux_game(env["tmp"], "exit 0\n"))})
    assert svc.run_game(game["id"]) == 0
    assert svc.game_status(game["id"])["status"] == "exited"


def test_run_game_windows_builds_proton_chain_through_flatpak(svc, env):
    game = prepared_windows(svc, env, redist=False)
    (env["fake"] / "game_exit").write_text("0")
    assert svc.run_game(game["id"]) == 0
    call = (env["fake"] / "last_call").read_text().splitlines()
    assert call[0] == "run" and "com.valvesoftware.Steam" in call
    assert any(a.endswith("_v2-entry-point") and a.startswith("--command=") for a in call)
    assert "--verb=waitforexitandrun" in call and "-dx12" in call and "-fullscreen" in call
    assert game["exe"] in call


def test_run_game_missing_runtime_fails_cleanly(svc, env):
    game = svc.add_game({"name": "W", "exe": str(windows_game(env["tmp"]))})
    with pytest.raises(GameDockError, match="Proton"):
        svc.run_game(game["id"])
    assert svc.get_game(game["id"])["status"] == "failed"


def test_launch_spawns_detached_worker_and_status_follows(svc, env):
    stop = env["tmp"] / "stop"
    exe = linux_game(env["tmp"], f'while [ ! -f "{stop}" ]; do sleep 0.05; done\nexit 0\n')
    game = svc.add_game({"name": "L", "exe": str(exe)})
    res = svc.launch_game(game["id"])
    assert res["status"] == "running" and res["pid"] > 0 and Path(res["log_path"]).parent.is_dir()
    st = wait_for(lambda: (s := svc.game_status(game["id"]))["status"] == "running" and s)
    assert st["pid"] and st["exit_code"] is None
    assert "verificado" not in st["message"].lower() or "no verificado" in st["message"].lower()
    again = svc.launch_game(game["id"])
    assert again["status"] == "running" and again["pid"] == st["pid"]
    assert GameService(svc.data_dir).game_status(game["id"])["pid"] == st["pid"]
    stop.write_text("1")
    final = wait_for(lambda: (s := svc.game_status(game["id"]))["status"] == "exited" and s)
    assert final["exit_code"] == 0 and final["pid"] is None


def test_launch_failure_reports_failed(svc, env):
    game = svc.add_game({"name": "L", "exe": str(linux_game(env["tmp"], "exit 9\n"))})
    res = svc.launch_game(game["id"])
    final = wait_for(lambda: (s := svc.game_status(game["id"]))["status"] == "failed" and s)
    assert final["exit_code"] == 9
    assert res["status"] in ("running", "failed")


def test_launch_without_runtime_fails_without_spawning(svc, env):
    game = svc.add_game({"name": "W", "exe": str(windows_game(env["tmp"]))})
    res = svc.launch_game(game["id"])
    assert res["status"] == "failed" and res["pid"] is None and "Proton" in res["message"]


def test_stale_and_reused_pid_records_are_reconciled(svc, env):
    game = svc.add_game({"name": "L", "exe": str(linux_game(env["tmp"]))})
    svc.storage.set_run(game["id"], {
        "state": "running", "pid": os.getpid(), "pid_start": "1",
        "worker_pid": 2**22 + 99, "worker_start": "1", "log_path": "",
    })
    svc.storage.update_game(game["id"], {"status": "running"})
    st = svc.game_status(game["id"])
    assert st["status"] == "failed" and st["pid"] is None
    assert svc.get_game(game["id"])["status"] == "failed"
    assert svc.get_game(game["id"])["last_error"] != ""


# ---- diagnostics ------------------------------------------------------------------------

def test_diagnose_reports_checks_and_redacted_tail(svc, env):
    game = svc.add_game({"name": "L", "exe": str(linux_game(env["tmp"], "echo x password=abc\n"))})
    svc.run_game(game["id"])
    diag = svc.diagnose_game(game["id"])
    names = {c["name"] for c in diag["checks"]}
    assert {"exe", "working_dir"} <= names
    assert "abc" not in diag["log_tail"] and "x" in diag["log_tail"]
    assert diag["log_path"].endswith(".log")
    win = svc.add_game({"name": "W", "exe": str(windows_game(env["tmp"]))})
    wnames = {c["name"]: c for c in svc.diagnose_game(win["id"])["checks"]}
    assert wnames["runtime"]["passed"] is False and "prefix" in wnames


# ---- desktop ----------------------------------------------------------------------------

def test_create_desktop_uses_xdg_desktop_and_stable_exec(svc, env):
    game = svc.add_game({"name": "Mi Juego 100%", "exe": str(linux_game(env["tmp"]))})
    res = svc.create_desktop(game["id"])
    assert len(res["paths"]) == 2 and res["trusted"] is True
    menu = next(p for p in res["paths"] if "applications" in p)
    desk = next(p for p in res["paths"] if "Escritorio" in p)
    text = Path(desk).read_text(encoding="utf-8")
    assert "-m gamedock --data-dir" in text and f"launch {game['id']}" in text
    assert str(SRC.parent) not in text and sys.executable in text
    assert Path(menu).read_text() == text
    assert Path(desk).stat().st_mode & 0o777 == 0o755
    menu_only = svc.create_desktop(game["id"], desktop=False)
    assert len(menu_only["paths"]) == 1


def test_create_desktop_without_gio_warns(svc, env, monkeypatch):
    (env["tmp"] / "bin" / "gio").unlink()
    game = svc.add_game({"name": "G", "exe": str(linux_game(env["tmp"]))})
    res = svc.create_desktop(game["id"])
    assert res["trusted"] is False and any("gio" in w for w in res["warnings"])


# ---- satisfactory import ----------------------------------------------------------------

def satisfactory_ws(tmp_path) -> Path:
    ws = tmp_path / "ws"
    game = ws / "reference/satisfactory"
    (game / "Engine").mkdir(parents=True)
    (game / "FactoryGameSteam.exe").write_text("MZ")
    splash = game / "FactoryGame/Content/Splash/Splash.bmp"
    splash.parent.mkdir(parents=True)
    splash.write_bytes(b"BM")
    state = ws / ".tmp/satisfactory-linux/state"
    (state / "compatdata").mkdir(parents=True)
    (state / "userdata").mkdir(parents=True)
    (ws / "tools").mkdir()
    (ws / "tools/play-satisfactory.sh").write_text(
        "export STEAM_COMPAT_APP_ID=526870\ntouch SHOULD_NOT_EXIST\n"
    )
    return ws


def test_import_satisfactory_reuses_state_and_is_idempotent(svc, env):
    ws = satisfactory_ws(env["tmp"])
    before = sorted(str(p) for p in ws.rglob("*"))
    game = svc.import_satisfactory(ws)
    assert game["name"] == "Satisfactory (local)"
    assert game["exe"] == str(ws / "reference/satisfactory/FactoryGameSteam.exe")
    assert game["prefix_path"] == str(ws / ".tmp/satisfactory-linux/state/compatdata")
    assert game["userdata_path"] == str(ws / ".tmp/satisfactory-linux/state/userdata")
    assert game["app_id"] == "526870" and game["engine"] == "unreal"
    assert game["renderer"] == "dx12" and game["fullscreen"] is True
    assert game["writable_game_dir"] is False and game["status"] == "new"
    assert game["cover_path"].endswith("Splash.bmp")
    again = svc.import_satisfactory(str(ws))
    assert again["id"] == game["id"] and len(svc.list_games()) == 1
    assert sorted(str(p) for p in ws.rglob("*")) == before
    assert not (ws / "SHOULD_NOT_EXIST").exists()


def test_import_satisfactory_without_local_game_returns_none(svc, env):
    assert svc.import_satisfactory(env["tmp"] / "empty") is None
    assert svc.list_games() == []
