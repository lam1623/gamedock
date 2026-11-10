"""GameDock self-update (owner: updates child; docs/redesign-contract.md, "GameService additions").

The installed app is an editable install of a git checkout. ``check_app_update`` compares it with
its remote default branch; ``apply_app_update`` fast-forwards it, reinstalls dependencies when the
project's manifest changed and asks the GUI to restart through ``restart_argv``.

Only fast-forwards of a clean checkout on its default branch are applied: nothing local is ever
merged, rebased, reset or stashed. Every git call goes through ``_git`` (binary seam ``GIT``), runs
without a terminal prompt, with a timeout, and the fetch is cancellable.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

from . import __version__
from .errors import GameDockError

GIT = "git"  # seam: tests point it at a wrapper (for example one whose fetch hangs)
REMOTE = "origin"
FALLBACK_BRANCH = "main"
FETCH_TIMEOUT = 60.0
LOCAL_TIMEOUT = 15.0
MERGE_TIMEOUT = 120.0
PIP_TIMEOUT = 900.0
MAX_COMMITS = 20
UP_TO_DATE = "GameDock está al día"
_SHORT = 10
_POLL = 0.1


# ---- git plumbing -----------------------------------------------------------------------------

def _env() -> dict[str, str]:
    env = dict(os.environ)
    # Never block on a credential or host-key prompt; the credential store still works.
    env.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C"})
    return env


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def _git(repo: Path | str, *args: str, timeout: float = LOCAL_TIMEOUT,
         cancel: threading.Event | None = None) -> tuple[int, str, str]:
    """Run ``git <args>`` in ``repo``: (code, stdout, stderr). Raises on timeout or cancel."""
    try:
        proc = subprocess.Popen(
            [GIT, *args], cwd=str(repo), env=_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        )
    except OSError as exc:
        raise GameDockError(f"No se pudo ejecutar git: {exc.strerror or exc}") from exc
    end = time.monotonic() + timeout
    while True:
        try:
            out, err = proc.communicate(timeout=_POLL)
            return proc.returncode, out.strip(), err.strip()
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                _kill(proc)
                proc.communicate()
                raise GameDockError("Cancelado") from None
            if time.monotonic() >= end:
                _kill(proc)
                proc.communicate()
                raise GameDockError(f"git {args[0]} sin respuesta tras {timeout:g} s") from None


def _out(repo: Path, *args: str) -> str | None:
    code, out, _ = _git(repo, *args)
    return out if code == 0 else None


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    line = lines[-1] if lines else ""
    return line if len(line) <= 300 else line[:297] + "..."


def checkout_dir(package_dir: Path | str | None = None) -> Path | None:
    """Top level of the git checkout the package is imported from, or None."""
    package_dir = Path(package_dir) if package_dir else Path(__file__).resolve().parent
    if not package_dir.is_dir():
        return None
    try:
        top = _out(package_dir, "rev-parse", "--show-toplevel")
    except GameDockError:
        return None
    return Path(top).resolve() if top else None


def default_branch(repo: Path | str) -> str:
    """The remote's default branch (``origin/HEAD``), ``main`` when unknown."""
    ref = _out(Path(repo), "symbolic-ref", "--quiet", "--short", f"refs/remotes/{REMOTE}/HEAD")
    prefix = f"{REMOTE}/"
    if ref and ref.startswith(prefix) and len(ref) > len(prefix):
        return ref[len(prefix):]
    return FALLBACK_BRANCH


def _version_at(repo: Path, rev: str) -> str:
    text = _out(repo, "show", f"{rev}:pyproject.toml")
    try:
        version = tomllib.loads(text or "")["project"]["version"]
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        return __version__
    return version if isinstance(version, str) and version else __version__


def _label(repo: Path, sha: str) -> str:
    return f"{_version_at(repo, sha)}+{sha[:_SHORT]}"


# ---- check ------------------------------------------------------------------------------------

def _no_checkout() -> dict:
    return {"current": __version__, "latest": "", "available": False, "can_apply": False,
            "reason": "GameDock no está instalado desde un repositorio git; actualícelo a mano",
            "commits": []}


def _check(repo: Path, cancel: threading.Event | None) -> tuple[dict, dict]:
    if cancel is not None and cancel.is_set():
        raise GameDockError("Cancelado")
    head = _out(repo, "rev-parse", "HEAD")
    if not head:
        return _no_checkout(), {}
    current = _label(repo, head)
    report = {"current": current, "latest": "", "available": False, "can_apply": False,
              "reason": "", "commits": []}
    if _out(repo, "remote", "get-url", REMOTE) is None:
        report["reason"] = f"La copia de GameDock no tiene remoto «{REMOTE}»; no hay de dónde actualizar"
        return report, {}
    branch = default_branch(repo)
    tracking = f"refs/remotes/{REMOTE}/{branch}"
    code, _, err = _git(repo, "fetch", "--quiet", "--no-tags", REMOTE,
                        f"+refs/heads/{branch}:{tracking}", timeout=FETCH_TIMEOUT, cancel=cancel)
    if code != 0:
        raise GameDockError(f"No se pudo consultar el repositorio remoto: {_last_line(err) or f'código {code}'}")
    remote = _out(repo, "rev-parse", tracking)
    if not remote:
        raise GameDockError(f"El remoto no tiene la rama {branch}")
    report["latest"] = _label(repo, remote)
    log = _out(repo, "log", f"-n{MAX_COMMITS}", "--format=%H%x1f%s%x1f%cI", f"HEAD..{remote}") or ""
    for line in log.splitlines():
        sha, _, rest = line.partition("\x1f")
        title, _, date = rest.partition("\x1f")
        report["commits"].append({"sha": sha[:_SHORT], "title": title, "date": date})
    report["available"] = bool(report["commits"])

    blockers = []
    if _out(repo, "status", "--porcelain", "--untracked-files=no"):
        blockers.append(f"Hay cambios locales sin guardar en {repo}; GameDock no se actualiza encima de ellos")
    on = _out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if on != branch:
        blockers.append(f"GameDock no está en la rama {branch} (está en {on or 'un commit suelto'})")
    if _git(repo, "merge-base", "--is-ancestor", "HEAD", remote)[0] != 0:
        blockers.append(
            f"La copia local tiene commits que no están en {REMOTE}/{branch}; "
            "no se puede actualizar por avance rápido"
        )
    report["reason"] = blockers[0] if blockers else ("" if report["available"] else UP_TO_DATE)
    report["can_apply"] = report["available"] and not blockers
    return report, {"branch": branch, "head": head, "remote": remote}


def check_app_update(*, cancel=None, repo: Path | str | None = None) -> dict:
    """``UpdateReport["app"]``: fetches the default branch and compares it with HEAD.

    Raises ``GameDockError`` when the remote cannot be reached and ``GameDockError("Cancelado")``
    when ``cancel`` is set; the checkout itself is never modified.
    """
    path = Path(repo) if repo else checkout_dir()
    if path is None:
        return _no_checkout()
    return _check(path, cancel)[0]


# ---- apply ------------------------------------------------------------------------------------

def _pip(argv: list[str], cwd: Path) -> tuple[int, str]:
    """Default reinstall seam: never raises; (code, combined output)."""
    try:
        res = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True,
                             timeout=PIP_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, f"pip sin respuesta tras {PIP_TIMEOUT:g} s"
    except OSError as exc:
        return 127, str(exc)
    return res.returncode, (res.stdout + res.stderr).strip()


def apply_app_update(service, *, progress=None, cancel=None, repo: Path | str | None = None,
                     pip=None) -> dict:
    """Fast-forward the checkout to its remote default branch.

    Returns ``{"updated", "from", "to", "deps_changed", "restart", "message"}``. Raises
    ``GameDockError`` with a Spanish reason when a game is running, the tree is dirty, HEAD is not
    on the default branch, the update is not a fast-forward or there is no remote.
    """
    def emit(phase: str, message: str) -> None:
        if progress:
            progress({"phase": phase, "message": message})

    running = [g for g in service.list_games() if g.get("status") == "running"]
    if running:
        raise GameDockError(
            f"Hay un juego en ejecución ({running[0].get('name', '')}); ciérrelo antes de actualizar GameDock"
        )
    path = Path(repo) if repo else checkout_dir()
    if path is None:
        raise GameDockError(_no_checkout()["reason"])
    emit("check", "Buscando actualizaciones de GameDock")
    report, ctx = _check(path, cancel)
    current = report["current"]
    if not report["can_apply"]:
        if report["reason"] == UP_TO_DATE:
            return {"updated": False, "from": current, "to": current, "deps_changed": False,
                    "restart": False, "message": "GameDock ya está al día"}
        raise GameDockError(report["reason"])
    if cancel is not None and cancel.is_set():
        raise GameDockError("Cancelado")

    emit("merge", f"Actualizando a {report['latest']}")
    # Not cancellable from here on: a merge or a reinstall is never cut half-way.
    code, _, err = _git(path, "merge", "--ff-only", "--quiet", ctx["remote"], timeout=MERGE_TIMEOUT)
    if code != 0:
        raise GameDockError(f"No se pudo actualizar GameDock: {_last_line(err) or f'código {code}'}")
    new = _out(path, "rev-parse", "HEAD") or ctx["remote"]
    target = _label(path, new)
    deps_changed = bool(_out(path, "diff", "--name-only", ctx["head"], new, "--", "pyproject.toml"))
    if deps_changed:
        argv = [sys.executable, "-m", "pip", "install", "-e", str(path)]
        emit("deps", "Reinstalando dependencias")
        code, output = (pip or _pip)(argv, path)
        if code != 0:
            return {
                "updated": True, "from": current, "to": target, "deps_changed": True, "restart": False,
                "message": f"GameDock se actualizó a {target}, pero falló la reinstalación de "
                           f"dependencias ({_last_line(output) or f'código {code}'}). "
                           f"Ejecute «{' '.join(argv)}» y reinicie GameDock.",
            }
    emit("done", f"GameDock actualizado a {target}")
    return {"updated": True, "from": current, "to": target, "deps_changed": deps_changed,
            "restart": True,
            "message": f"GameDock se actualizó de {current} a {target}; reinicie para usar la nueva versión."}


def restart_argv() -> list[str]:
    """argv that relaunches the GUI with the same interpreter (and so the same environment)."""
    return [sys.executable, "-m", "gamedock", "gui"]
