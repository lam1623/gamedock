"""Issue #6: GameDock updates itself from its git checkout.

Every test builds its own repositories in tmp (a bare "origin", a "dev" clone that pushes, and an
"installed" clone that plays the user's editable checkout) under an isolated HOME and git config.
Nothing here runs git against the real checkout, pip, or a network remote.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gamedock import selfupdate
from gamedock.errors import GameDockError
from gamedock.service import GameService

PYPROJECT = '[project]\nname = "gamedock"\nversion = "{version}"\ndependencies = []\n'


def git(cwd: Path, *args: str) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


@pytest.fixture
def git_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    cfg = tmp_path / "gitconfig"
    cfg.write_text(
        "[user]\n\tname = Test\n\temail = test@example.invalid\n[init]\n\tdefaultBranch = main\n"
        "[commit]\n\tgpgsign = false\n[advice]\n\tdetachedHead = false\n"
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path


class Repos:
    def __init__(self, root: Path, branch: str = "main") -> None:
        self.root = root
        self.branch = branch
        self.origin = root / "origin.git"
        self.dev = root / "dev"
        self.installed = root / "installed"
        git(root, "init", "-q", "--bare", "-b", branch, str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.dev))
        git(self.dev, "checkout", "-q", "-b", branch)
        self.commit({"pyproject.toml": PYPROJECT.format(version="0.1.0"),
                     "src/gamedock/__init__.py": '__version__ = "0.1.0"\n'}, "chore: Initial import")
        git(root, "clone", "-q", str(self.origin), str(self.installed))

    def commit(self, files: dict[str, str], message: str, *, repo: Path | None = None,
               push: bool = True) -> str:
        repo = repo or self.dev
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            git(repo, "add", name)
        git(repo, "commit", "-q", "-m", message)
        if push:
            git(repo, "push", "-q", "origin", f"HEAD:{self.branch}")
        return git(repo, "rev-parse", "HEAD")

    def head(self, repo: Path | None = None) -> str:
        return git(repo or self.installed, "rev-parse", "HEAD")


@pytest.fixture
def repos(git_env):
    return Repos(git_env)


class Library:
    """The two GameService calls apply_app_update makes."""

    def __init__(self, statuses=("prepared",)) -> None:
        self.statuses = statuses

    def list_games(self):
        return [{"id": str(i), "name": f"G{i}", "status": s} for i, s in enumerate(self.statuses)]


class Pip:
    def __init__(self, code: int = 0, output: str = "") -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self.code, self.output = code, output

    def __call__(self, argv, cwd):
        self.calls.append((list(argv), Path(cwd)))
        return self.code, self.output


def short(sha: str) -> str:
    return sha[:10]


# ---- discovery --------------------------------------------------------------------------

def test_checkout_is_discovered_from_the_package_location(repos, tmp_path):
    package = repos.installed / "src" / "gamedock"
    assert selfupdate.checkout_dir(package) == repos.installed.resolve()
    plain = tmp_path / "plain" / "gamedock"
    plain.mkdir(parents=True)
    assert selfupdate.checkout_dir(plain) is None


def test_default_branch_follows_origin_head_with_main_as_fallback(git_env):
    trunk = Repos(git_env, branch="trunk")
    assert selfupdate.default_branch(trunk.installed) == "trunk"
    git(trunk.installed, "remote", "set-head", "origin", "-d")
    assert selfupdate.default_branch(trunk.installed) == "main"


def test_restart_argv_relaunches_the_gui():
    assert selfupdate.restart_argv() == [sys.executable, "-m", "gamedock", "gui"]


# ---- check_app_update -------------------------------------------------------------------

def test_up_to_date_checkout(repos):
    report = selfupdate.check_app_update(repo=repos.installed)
    version = f"0.1.0+{short(repos.head())}"
    assert report == {"current": version, "latest": version, "available": False,
                      "can_apply": False, "reason": "GameDock está al día", "commits": []}


def test_newer_commits_are_available(repos):
    repos.commit({"a.txt": "a"}, "feat: First change")
    tip = repos.commit({"pyproject.toml": PYPROJECT.format(version="0.2.0")}, "feat: Second change")
    before = repos.head()
    report = selfupdate.check_app_update(repo=repos.installed)
    assert report["available"] is True and report["can_apply"] is True and report["reason"] == ""
    assert report["current"] == f"0.1.0+{short(before)}" and report["latest"] == f"0.2.0+{short(tip)}"
    assert [c["title"] for c in report["commits"]] == ["feat: Second change", "feat: First change"]
    assert report["commits"][0]["sha"] == short(tip) and report["commits"][0]["date"][:4].isdigit()
    assert repos.head() == before  # a check never moves the checkout


def test_commit_list_is_bounded(repos):
    for i in range(25):
        repos.commit({f"f{i}.txt": str(i)}, f"chore: Change {i}", push=False)
    git(repos.dev, "push", "-q", "origin", "HEAD:main")
    report = selfupdate.check_app_update(repo=repos.installed)
    assert len(report["commits"]) == selfupdate.MAX_COMMITS == 20
    assert report["commits"][0]["title"] == "chore: Change 24"


def test_dirty_tracked_files_block_the_update_but_untracked_do_not(repos):
    repos.commit({"a.txt": "a"}, "feat: Change")
    (repos.installed / "notes.txt").write_text("untracked")
    assert selfupdate.check_app_update(repo=repos.installed)["can_apply"] is True
    (repos.installed / "pyproject.toml").write_text("edited")
    report = selfupdate.check_app_update(repo=repos.installed)
    assert report["available"] is True and report["can_apply"] is False
    assert "cambios locales" in report["reason"]


def test_another_branch_blocks_the_update(repos):
    repos.commit({"a.txt": "a"}, "feat: Change")
    git(repos.installed, "checkout", "-q", "-b", "experiment")
    report = selfupdate.check_app_update(repo=repos.installed)
    assert report["can_apply"] is False and "rama main" in report["reason"]
    assert "experiment" in report["reason"]


def test_local_commits_not_on_the_remote_block_the_update(repos):
    repos.commit({"a.txt": "a"}, "feat: Remote change")
    repos.commit({"b.txt": "b"}, "feat: Local change", repo=repos.installed, push=False)
    report = selfupdate.check_app_update(repo=repos.installed)
    assert report["can_apply"] is False and "avance rápido" in report["reason"]


def test_missing_remote_blocks_the_update(repos):
    git(repos.installed, "remote", "remove", "origin")
    report = selfupdate.check_app_update(repo=repos.installed)
    assert report["available"] is False and report["can_apply"] is False
    assert "remoto" in report["reason"]


def test_not_a_checkout_cannot_update(tmp_path, monkeypatch):
    monkeypatch.setattr(selfupdate, "checkout_dir", lambda package_dir=None: None)
    report = selfupdate.check_app_update()
    assert report["can_apply"] is False and "repositorio git" in report["reason"]
    assert report["current"].startswith("0.")


def test_unreachable_remote_raises_a_spanish_error(repos):
    git(repos.installed, "remote", "set-url", "origin", str(repos.root / "gone.git"))
    with pytest.raises(GameDockError, match="No se pudo consultar"):
        selfupdate.check_app_update(repo=repos.installed)


# ---- fetch seam: cancellation and timeout -----------------------------------------------

@pytest.fixture
def hung_fetch(repos, monkeypatch, tmp_path):
    """A git wrapper whose fetch hangs (and records its PID); every other command is real git."""
    real = subprocess.run(["which", "git"], capture_output=True, text=True, check=True).stdout.strip()
    pidfile = tmp_path / "fetch.pid"
    wrapper = tmp_path / "bin" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(
        f'#!/bin/sh\nif [ "$1" = fetch ]; then echo $$ > "{pidfile}"; exec sleep 60; fi\n'
        f'exec "{real}" "$@"\n'
    )
    wrapper.chmod(0o755)
    monkeypatch.setattr(selfupdate, "GIT", str(wrapper))
    return pidfile


def _gone(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return True
    return state == "Z"


def test_a_hung_fetch_is_cancelled(repos, hung_fetch):
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(GameDockError, match="^Cancelado$"):
        selfupdate.check_app_update(repo=repos.installed, cancel=cancel)
    assert time.monotonic() - start < 5
    pid = int(hung_fetch.read_text())
    assert _gone(pid)


def test_a_hung_fetch_times_out(repos, hung_fetch, monkeypatch):
    monkeypatch.setattr(selfupdate, "FETCH_TIMEOUT", 0.5)
    with pytest.raises(GameDockError, match="sin respuesta"):
        selfupdate.check_app_update(repo=repos.installed)
    assert _gone(int(hung_fetch.read_text()))


def test_git_runs_without_a_terminal_prompt(repos, monkeypatch, tmp_path):
    seen = tmp_path / "env.txt"
    real = subprocess.run(["which", "git"], capture_output=True, text=True, check=True).stdout.strip()
    wrapper = tmp_path / "bin2" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\necho "$GIT_TERMINAL_PROMPT" > "{seen}"\nexec "{real}" "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setattr(selfupdate, "GIT", str(wrapper))
    selfupdate.check_app_update(repo=repos.installed)
    assert seen.read_text().strip() == "0"


# ---- apply_app_update -------------------------------------------------------------------

def test_apply_fast_forwards_without_reinstalling(repos):
    before = repos.head()
    tip = repos.commit({"src/gamedock/x.py": "X = 1\n"}, "feat: Change")
    pip, events = Pip(), []
    result = selfupdate.apply_app_update(Library(), repo=repos.installed, pip=pip,
                                         progress=events.append)
    assert repos.head() == tip and pip.calls == []
    assert result == {"updated": True, "from": f"0.1.0+{short(before)}", "to": f"0.1.0+{short(tip)}",
                      "deps_changed": False, "restart": True, "message": result["message"]}
    assert "reinicie" in result["message"].lower()
    assert [e["phase"] for e in events][-1] == "done"


def test_apply_reinstalls_when_the_manifest_changed(repos):
    tip = repos.commit({"pyproject.toml": PYPROJECT.format(version="0.2.0")}, "build: Bump")
    pip = Pip()
    result = selfupdate.apply_app_update(Library(), repo=repos.installed, pip=pip)
    assert result["updated"] is True and result["deps_changed"] is True and result["restart"] is True
    assert result["to"] == f"0.2.0+{short(tip)}"
    assert pip.calls == [([sys.executable, "-m", "pip", "install", "-e", str(repos.installed.resolve())],
                          repos.installed.resolve())]


def test_apply_reports_a_failed_reinstall_without_hiding_the_update(repos):
    tip = repos.commit({"pyproject.toml": PYPROJECT.format(version="0.2.0")}, "build: Bump")
    result = selfupdate.apply_app_update(Library(), repo=repos.installed, pip=Pip(1, "ERROR: no wheel"))
    assert repos.head() == tip and result["updated"] is True and result["restart"] is False
    assert "pip install -e" in result["message"] and "no wheel" in result["message"]


def test_apply_when_up_to_date_changes_nothing(repos):
    before = repos.head()
    result = selfupdate.apply_app_update(Library(), repo=repos.installed, pip=Pip())
    assert result["updated"] is False and result["restart"] is False and repos.head() == before
    assert result["from"] == result["to"] and "al día" in result["message"]


@pytest.mark.parametrize("case", ["dirty", "branch", "diverged", "running", "no_remote"])
def test_apply_refuses_with_a_spanish_reason(repos, case):
    repos.commit({"a.txt": "a"}, "feat: Remote change")
    library = Library()
    expected = {"dirty": "cambios locales", "branch": "rama", "diverged": "avance rápido",
                "running": "en ejecución", "no_remote": "remoto"}[case]
    if case == "dirty":
        (repos.installed / "pyproject.toml").write_text("edited")
    elif case == "branch":
        git(repos.installed, "checkout", "-q", "-b", "experiment")
    elif case == "diverged":
        repos.commit({"b.txt": "b"}, "feat: Local", repo=repos.installed, push=False)
    elif case == "running":
        library = Library(("prepared", "running"))
    else:
        git(repos.installed, "remote", "remove", "origin")
    before = repos.head()
    pip = Pip()
    with pytest.raises(GameDockError, match=expected):
        selfupdate.apply_app_update(library, repo=repos.installed, pip=pip)
    assert repos.head() == before and pip.calls == []


def test_apply_can_be_cancelled_during_the_fetch(repos, hung_fetch):
    repos.commit({"a.txt": "a"}, "feat: Change")
    before = repos.head()
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(GameDockError, match="^Cancelado$"):
        selfupdate.apply_app_update(Library(), repo=repos.installed, pip=Pip(), cancel=cancel)
    assert repos.head() == before


# ---- GameService delegation -------------------------------------------------------------

def test_service_delegates_to_the_discovered_checkout(repos, tmp_path, monkeypatch):
    monkeypatch.setattr(selfupdate, "checkout_dir", lambda package_dir=None: repos.installed)
    monkeypatch.setattr(selfupdate, "_pip", Pip())
    tip = repos.commit({"a.txt": "a"}, "feat: Change")
    service = GameService(tmp_path / "data")
    exe = tmp_path / "g" / "Game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    game = service.add_game({"name": "G", "exe": str(exe)})
    service.storage.update_game(game["id"], {"status": "running"})
    with pytest.raises(GameDockError, match="en ejecución"):
        service.apply_app_update()
    service.storage.update_game(game["id"], {"status": "exited"})
    assert service.apply_app_update()["updated"] is True and repos.head() == tip
    assert service.restart_argv() == [sys.executable, "-m", "gamedock", "gui"]


# ---- CLI --------------------------------------------------------------------------------

def _cli(argv, capsys):
    from gamedock import cli

    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, json.loads(captured.out or captured.err)


def test_cli_update_applies_and_prints_the_result(repos, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(selfupdate, "checkout_dir", lambda package_dir=None: repos.installed)
    monkeypatch.setattr(selfupdate, "_pip", Pip())
    tip = repos.commit({"a.txt": "a"}, "feat: Change")
    code, out = _cli(["--data-dir", str(tmp_path / "data"), "update"], capsys)
    assert code == 0 and out["updated"] is True and out["restart"] is True and repos.head() == tip
    code, out = _cli(["--data-dir", str(tmp_path / "data"), "update"], capsys)
    assert code == 0 and out["updated"] is False


def test_cli_update_refusal_is_a_json_error(repos, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(selfupdate, "checkout_dir", lambda package_dir=None: repos.installed)
    repos.commit({"a.txt": "a"}, "feat: Change")
    (repos.installed / "pyproject.toml").write_text("edited")
    code, out = _cli(["--data-dir", str(tmp_path / "data"), "update"], capsys)
    assert code == 1 and "cambios locales" in out["error"]
