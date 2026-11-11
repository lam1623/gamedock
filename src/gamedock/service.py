"""GameService: the backend API used by the UI and the CLI. No Qt imports."""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import components, runner, runtimes
from . import desktop as desktop_mod
from .errors import GameDockError
from .storage import Storage

__all__ = ["GameDockError", "GameService"]

_RENDERERS = ("auto", "dx12", "dx11", "vulkan")
_EDITABLE = (
    "name", "exe", "platform", "working_dir", "args", "engine", "fullscreen", "renderer",
    "runtime_id", "app_id", "prefix_path", "userdata_path", "writable_game_dir", "cover_path",
    # redesign contract (docs/redesign-contract.md): artwork, catalog source and install fields
    "hero_path", "logo_path", "art_appid", "source_key", "source_entry_id", "source_url",
    "installed_label", "installed_at", "install_dir", "previous_install_dir", "installed_by",
)
# redesign contract: optional record fields and their defaults (records written before them lack the keys)
RECORD_DEFAULTS: dict[str, Any] = {
    "hero_path": "", "logo_path": "", "art_appid": "", "source_key": "", "source_entry_id": "",
    "source_url": "", "installed_label": "", "installed_at": 0.0, "install_dir": "",
    "previous_install_dir": "", "installed_by": "",
    "last_action": "",  # set by failures only (protected): a GameService method that can fix it
}
_IMAGE_FIELDS = ("cover_path", "hero_path", "logo_path")
_TEXT_FIELDS = ("source_key", "source_entry_id", "source_url", "installed_label")
_PROTECTED = ("id", "status", "pid", "last_error", "last_action")
_SATISFACTORY_APP_ID = "526870"
_LAUNCH_WAIT = 3.0
_LOCK_WAIT = 15.0
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
# Private hand-off from launch_game to its detached ``_run`` worker: the launch generation the
# worker owns. Not part of the CLI contract; a bare ``_run ID`` is the direct synchronous path.
RUN_GENERATION_ENV = "GAMEDOCK_RUN_GENERATION"
_RUNNER_INSTALL = threading.Lock()  # one runner download at a time in this process (#13)


class _Busy(GameDockError):
    """Another process/thread holds this game's operation lock."""


def _bad_text(value: str) -> bool:
    return any(c in value for c in ("\n", "\r", "\x00"))


def _msg(code: int | None) -> str:
    return "sin código de salida" if code is None else f"código {code}"


class GameService:
    def __init__(self, data_dir: Path | str | None = None, *, worker_argv: list[str] | None = None):
        if data_dir is None:
            base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
            data_dir = Path(base) / "gamedock"
        self.data_dir = Path(data_dir).expanduser().absolute()
        self.storage = Storage(self.data_dir)
        self._worker_argv = worker_argv or [sys.executable, "-m", "gamedock"]

    # ---- helpers ------------------------------------------------------------------------

    @contextmanager
    def _exclusive(self, game_id: str, kind: str, wait: float = _LOCK_WAIT) -> Iterator[None]:
        """Per-game cross-process lock (flock), held while reserving or preparing.

        flock locks belong to the open file description, so they also serialize threads of
        one process, and the kernel releases them if the holder dies (no stale lock).
        """
        if not _ID_RE.match(game_id):
            raise GameDockError("Identificador de juego no válido")
        locks = self.data_dir / "locks"
        locks.mkdir(parents=True, exist_ok=True)
        fd = os.open(
            locks / f"{game_id}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600
        )
        try:
            end = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    holder = os.pread(fd, 64, 0).decode("ascii", "replace")
                    if holder.startswith("prepare"):
                        raise _Busy(
                            "Hay una preparación en curso para este juego; espere a que termine"
                        ) from None
                    if time.monotonic() >= end:
                        raise _Busy(
                            "Hay otra operación en curso para este juego; inténtelo de nuevo"
                        ) from None
                    time.sleep(0.02)
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"{kind} {os.getpid()}\n".encode(), 0)
            try:
                yield
            finally:
                os.ftruncate(fd, 0)
        finally:
            os.close(fd)

    @staticmethod
    def _run_alive(run: dict) -> bool:
        """True while a live process owns this run record (never trusts bare PIDs)."""
        if runner.is_alive(run.get("worker_pid"), run.get("worker_start")):
            return True
        if runner.is_alive(run.get("pid"), run.get("pid_start")):
            return True
        if run.get("worker_pid") is None:
            # Not handed off to a worker yet: the reserving process owns it while it lives.
            if runner.is_alive(run.get("owner_pid"), run.get("owner_start")):
                return True
            legacy = run.get("owner_pid") is None and run.get("generation") is None
            return legacy and time.time() - run.get("started_at", 0) < 10
        return False

    def _reserve(self, game_id: str, *, worker: bool) -> str:
        """Install a new launch generation. Caller holds ``_exclusive`` and saw no live run."""
        generation = str(uuid.uuid4())
        me = os.getpid()
        start = runner.process_start(me)
        self.storage.replace_run(game_id, {
            "state": "starting", "generation": generation,
            "owner_pid": me, "owner_start": start,
            "worker_pid": me if worker else None, "worker_start": start if worker else None,
            "pid": None, "pid_start": None, "exit_code": None, "message": "",
            "log_path": str(self._log_path(game_id)), "started_at": time.time(), "ended_at": None,
        }, {"status": "running", "last_error": ""})
        return generation

    def _finish(
        self, game_id: str, generation: str, state: str, message: str, exit_code: int | None,
        action: str = "",
    ) -> bool:
        """Terminal update, applied only if ``generation`` still owns the run.

        ``action`` names a GameService method that can fix the failure (``repair_sandbox``); it
        is kept as the record's ``last_action`` and reported by ``game_status``.
        """
        failed = state == "failed"
        return self.storage.update_owned(
            game_id, generation,
            {"state": state, "exit_code": exit_code, "message": message, "ended_at": time.time()},
            {"status": state, "last_error": message if failed else "",
             "last_action": action if failed else ""},
        )

    def _state_dir(self, game_id: str) -> Path:
        return self.data_dir / "games" / game_id

    def _log_path(self, game_id: str) -> Path:
        return self._state_dir(game_id) / "logs" / "run.log"

    def _mkdirs(self, game: dict) -> Path:
        state = self._state_dir(game["id"])
        for sub in ("logs", "cache", "tmp"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        Path(game["userdata_path"]).mkdir(parents=True, exist_ok=True)
        if game["platform"] == "windows":
            Path(game["prefix_path"]).mkdir(parents=True, exist_ok=True)
        return state

    def _validate(self, values: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in values.items():
            if key in _PROTECTED:
                raise GameDockError(f"No se puede modificar «{key}»")
            if key not in _EDITABLE:
                raise GameDockError(f"Campo desconocido: {key}")
            out[key] = self._validate_field(key, value)
        return out

    def _validate_field(self, key: str, value: Any) -> Any:
        if key == "name":
            if not isinstance(value, str) or not value.strip() or _bad_text(value):
                raise GameDockError("Nombre no válido")
            return value.strip()
        if key in ("exe", "working_dir", "prefix_path", "userdata_path"):
            if not isinstance(value, str) or not value or _bad_text(value):
                raise GameDockError(f"Ruta no válida en «{key}»")
            path = Path(value).expanduser()
            if not path.is_absolute():
                raise GameDockError(f"La ruta de «{key}» debe ser absoluta")
            return str(path)
        if key in _IMAGE_FIELDS:
            if value in ("", None):
                return ""
            what = "la portada" if key == "cover_path" else "la imagen"
            if not isinstance(value, str) or _bad_text(value) or not Path(value).is_absolute():
                raise GameDockError(f"La ruta de {what} debe ser absoluta")
            if not Path(value).is_file():
                raise GameDockError(f"{what.capitalize()} no existe: {value}")
            return value
        if key in ("install_dir", "previous_install_dir"):
            if value in ("", None):
                return ""
            if not isinstance(value, str) or _bad_text(value) or not Path(value).is_absolute():
                raise GameDockError(f"La ruta de «{key}» debe ser absoluta")
            return str(Path(value))
        if key in _TEXT_FIELDS:
            if value in ("", None):
                return ""
            if not isinstance(value, str) or _bad_text(value) or len(value) > 500:
                raise GameDockError(f"Valor no válido para {key}")
            return value.strip()
        if key == "art_appid":
            if value in ("", None):
                return ""
            if not isinstance(value, str) or not value.isdigit():
                raise GameDockError("art_appid debe ser decimal o vacío")
            return value
        if key == "installed_at":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise GameDockError("installed_at debe ser un número de segundos")
            return float(value)
        if key == "installed_by":
            if value not in ("", "gamedock"):
                raise GameDockError(f"Valor no válido para installed_by: {value}")
            return value
        if key == "args":
            if not isinstance(value, list) or not all(
                isinstance(a, str) and not _bad_text(a) for a in value
            ):
                raise GameDockError("args debe ser una lista de textos sin saltos de línea")
            return list(value)
        if key in ("fullscreen", "writable_game_dir"):
            if not isinstance(value, bool):
                raise GameDockError(f"{key} debe ser verdadero o falso")
            return value
        choices = {
            "platform": ("windows", "linux"),
            "engine": ("unreal", "generic"),
            "renderer": _RENDERERS,
        }
        if key in choices:
            if value not in choices[key]:
                raise GameDockError(f"Valor no válido para {key}: {value}")
            return value
        if key == "app_id":
            if value in ("", None):
                return ""
            if not isinstance(value, str) or not value.isdigit():
                raise GameDockError("app_id debe ser decimal o vacío")
            return value
        if key == "runtime_id":
            if not isinstance(value, str) or not value or _bad_text(value):
                raise GameDockError("runtime_id no válido")
            return value
        raise GameDockError(f"Campo desconocido: {key}")  # pragma: no cover

    def _check_exe(self, game: dict) -> None:
        exe = Path(game["exe"])
        if not exe.is_file():
            raise GameDockError(f"El ejecutable no existe: {exe}")
        if game["platform"] == "linux" and not os.access(exe, os.X_OK):
            raise GameDockError(f"El ejecutable no tiene permiso de ejecución: {exe}")

    # ---- registry -----------------------------------------------------------------------

    def list_games(self) -> list[dict]:
        return [{**RECORD_DEFAULTS, **self._reconcile(g)} for g in self.storage.list_games()]

    def get_game(self, game_id: str) -> dict:
        return {**RECORD_DEFAULTS, **self._reconcile(self.storage.get_game(game_id))}

    def add_game(self, values: dict) -> dict:
        if not isinstance(values, dict):
            raise GameDockError("Datos del juego no válidos")
        if "name" not in values:
            raise GameDockError("Falta el nombre del juego")
        if "exe" not in values:
            raise GameDockError("Falta el ejecutable del juego")
        clean = self._validate(values)
        exe = Path(clean["exe"])
        platform = clean.get("platform") or ("windows" if exe.suffix.lower() == ".exe" else "linux")
        engine = clean.get("engine") or runner.detect_engine(exe)
        unreal = engine == "unreal"
        game_id = str(uuid.uuid4())
        state = self._state_dir(game_id)
        game = {
            "id": game_id,
            "name": clean["name"],
            "exe": str(exe),
            "platform": platform,
            "working_dir": clean.get("working_dir", str(exe.parent)),
            "args": clean.get("args", []),
            "engine": engine,
            "fullscreen": clean.get("fullscreen", unreal),
            "renderer": clean.get("renderer", "dx12" if unreal and platform == "windows" else "auto"),
            "runtime_id": clean.get("runtime_id", "auto"),
            "app_id": clean.get("app_id", ""),
            "prefix_path": clean.get("prefix_path", str(state / "prefix")),
            "userdata_path": clean.get("userdata_path", str(state / "userdata")),
            "writable_game_dir": clean.get("writable_game_dir", False),
            "cover_path": clean.get("cover_path", ""),
            **{key: clean.get(key, default) for key, default in RECORD_DEFAULTS.items()},
            "status": "new",
            "last_error": "",
        }
        self._check_exe(game)
        self.storage.insert_game(game_id, game)
        return dict(game)

    def update_game(self, game_id: str, values: dict) -> dict:
        current = self.storage.get_game(game_id)
        clean = self._validate(values)
        if "exe" in clean and "platform" not in clean:
            clean["platform"] = "windows" if clean["exe"].lower().endswith(".exe") else "linux"
        merged = {**current, **clean}
        self._check_exe(merged)
        return {**RECORD_DEFAULTS, **self._reconcile(self.storage.update_game(game_id, clean))}

    def remove_game(self, game_id: str) -> None:
        self.storage.get_game(game_id)
        with self._exclusive(game_id, "remove"):
            game = self.get_game(game_id)
            if game["status"] == "running":
                raise GameDockError(
                    "El juego está en ejecución; ciérrelo antes de quitar el registro"
                )
            removed_from = (self._applications_dir(), desktop_mod.desktop_dir())
            desktop_mod.remove_entries(game_id, *removed_from)
            self.storage.delete_game(game_id)

    # ---- runtimes -----------------------------------------------------------------------

    def list_runtimes(self) -> list[dict]:
        flatpak = shutil.which("flatpak") is not None
        found = runtimes.discover(home=Path.home(), flatpak_available=flatpak)
        # #13: runners only the software inventory sees (the Flatpak's data/Steam/compatibilitytools.d)
        known = {r["id"] for r in found}
        for extra in components.runners(Path.home(), flatpak_available=flatpak, versions=False):
            if extra["available"] and extra["id"] not in known:
                known.add(extra["id"])
                found.append({key: extra[key] for key in (
                    "id", "name", "backend", "proton_path", "runtime_path", "steam_root", "available")})
        # #13: the runner "auto" resolves to (the Settings default when usable) is flagged, and a
        # chosen default comes first, so "the first usable runner" names it for every reader
        resolved = runtimes.resolve_default(found, self._default_setting())
        for entry in found:
            entry["default"] = entry["id"] == resolved["id"]
        if resolved["setting"] and not resolved["missing"]:
            found.sort(key=lambda entry: not entry["default"])
        return found

    def _default_setting(self) -> str:
        """The runner chosen in Settings for games on "auto" ("" = the first usable one)."""
        return str(self.settings().get("default_runtime_id") or "")

    def default_runtime(self) -> dict:
        """What "auto" runs with: {"setting", "id", "name", "missing"} (#13)."""
        return runtimes.resolve_default(self.list_runtimes(), self._default_setting())

    def _runtime_for(self, game: dict) -> dict:
        found = self.list_runtimes()
        runtime = runtimes.pick(found, game["runtime_id"], self._default_setting())
        if runtime is None or not runtime["available"]:
            broken = [r["name"] for r in found if not r["available"]]
            hint = f" Hay runners incompletos: {', '.join(broken)}." if broken else ""
            raise GameDockError(
                "No hay un runtime Proton disponible. Instale Proton Experimental y su runtime "
                f"requerido desde Steam (Flatpak).{hint}"
            )
        return runtime

    def _command(self, game: dict) -> runner.Command:
        self._check_exe(game)
        if not Path(game["working_dir"]).is_dir():
            raise GameDockError(f"El directorio de trabajo no existe: {game['working_dir']}")
        runtime = self._runtime_for(game) if game["platform"] == "windows" else None
        readonly = game["platform"] == "linux" and not game.get("writable_game_dir")
        cmd = runner.build_command(
            game, runtime, self._state_dir(game["id"]), home=Path.home(),
            base_env=runner.session_env(os.environ), flatpak_bin=shutil.which("flatpak"),
            bwrap=runner.find_bwrap() if readonly else None,
        )
        if readonly:
            self._mkdirs(game)  # the writable binds must exist before probing the wrapper
            runner.verify_readonly(cmd)
        return cmd

    # ---- prepare ------------------------------------------------------------------------

    def prepare_game(self, game_id: str) -> dict:
        self.storage.get_game(game_id)
        # Held for the whole preparation: launches/removals of this game, from any process,
        # are refused meanwhile instead of sharing the prefix with a running installer.
        with self._exclusive(game_id, "prepare"):
            return self._prepare_locked(game_id)

    def _prepare_locked(self, game_id: str) -> dict:
        game = self.get_game(game_id)
        if game["status"] == "running":
            raise GameDockError("El juego está en ejecución; ciérrelo antes de prepararlo")
        checks: list[dict] = []

        def check(name: str, passed: bool, detail: str, action: str = "") -> bool:
            entry = {"name": name, "passed": passed, "detail": detail}
            if action:  # a GameService method the UI can offer as a button (redesign contract)
                entry["action"] = action
            checks.append(entry)
            return passed

        state = self._state_dir(game_id)
        log_path = state / "logs" / "prepare.log"
        try:
            self._check_exe(game)
            check("exe", True, game["exe"])
        except GameDockError as exc:
            check("exe", False, str(exc))
        if all(c["passed"] for c in checks):
            self._mkdirs(game)
            check("userdata", True, game["userdata_path"])
            if game["platform"] == "windows":
                self._prepare_windows(game, state, log_path, check)
        self._append_log(log_path, checks)
        failed = [c for c in checks if not c["passed"]]
        if failed:
            message = f"Preparación fallida: {failed[0]['detail']}"
            self.storage.update_game(game_id, {"status": "failed", "last_error": message,
                                               "last_action": failed[0].get("action", "")})
            status = "failed"
        else:
            message = "Preparado (no verificado en juego)."
            self.storage.update_game(game_id, {"status": "prepared", "last_error": "", "last_action": ""})
            status = "prepared"
        return {
            "game_id": game_id, "status": status, "message": message,
            "checks": checks, "log_path": str(log_path),
        }

    def _prepare_windows(self, game: dict, state: Path, log_path: Path, check) -> None:
        try:
            runtime = self._runtime_for(game)
        except GameDockError as exc:
            check("runtime", False, str(exc))
            return
        check("runtime", True, f"{runtime['name']} ({runtime['backend']})")
        flatpak = runtime["backend"] == "flatpak"
        portal_ok = True
        if flatpak:
            # Before any sandboxed step: a dead document portal makes every flatpak run fail in
            # bwrap, which used to surface as a failed VC++ installer (#7).
            health = self.sandbox_health()
            portal_ok = check(
                "portal", health["ok"], health["message"] or health["portal_path"],
                action="" if health["ok"] else "repair_sandbox",
            )
        check("prefix", Path(game["prefix_path"]).is_dir(), game["prefix_path"])
        if not portal_ok:
            return  # the VC++ step would only fail in the sandbox; nothing was run
        redist = runner.find_redist(runner.install_root(Path(game["exe"])))
        if redist is None:
            check("vc_redist", True, "VC++ x64 no incluido con el juego; no se instaló nada")
            return
        cmd = runner.build_redist_command(
            game, runtime, redist, state, home=Path.home(),
            base_env=runner.session_env(os.environ), flatpak_bin=shutil.which("flatpak"),
        )
        installer_log = state / "logs" / "vc-redist-install.log"
        installer_log.unlink(missing_ok=True)  # never classify from a previous run's log
        try:
            code = runner.run_captured(
                cmd.argv, env=cmd.env, cwd=cmd.cwd, log_path=log_path, timeout=900
            )
        except GameDockError as exc:
            check("vc_redist", False, str(exc))
            return
        real = runner.installer_exit_code(installer_log)
        kind = runner.classify_redist_exit(code, real)
        code = code if real is None else real
        if kind == "installed":
            check("vc_redist", True, f"VC++ x64 instalado en el prefix ({_msg(code)})")
        elif kind == "newer":
            check(
                "vc_redist", True,
                f"Ya hay una versión de VC++ igual o más reciente instalada ({_msg(code)}); no es un fallo",
            )
        elif line := runner.sandbox_failure(log_path):  # this run's output only (log rewritten)
            where = "de Flatpak" if flatpak else "del runtime de Steam"
            check("sandbox", False, f"El sandbox {where} no pudo iniciar: {line}",
                  action="repair_sandbox")
        else:
            check("vc_redist", False, f"El instalador de VC++ falló con {_msg(code)}; revise {log_path}")

    @staticmethod
    def _append_log(path: Path, checks: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n[gamedock] comprobaciones\n")
            for c in checks:
                fh.write(f"{'OK' if c['passed'] else 'FALLO'} {c['name']}: {runner.redact(c['detail'])}\n")

    # ---- run / launch / status ----------------------------------------------------------

    def _fail(self, game_id: str, message: str, exit_code: int | None = None) -> None:
        """Record a failure that happened before any launch generation was reserved."""
        self.storage.set_run(game_id, {"state": "failed", "exit_code": exit_code, "message": message})
        self.storage.update_game(game_id, {"status": "failed", "last_error": message, "last_action": ""})

    def run_game(self, game_id: str) -> int:
        """Synchronous worker. Used by ``_run`` (adopting the generation reserved by
        launch_game) or directly (reserving its own generation under the same lock)."""
        generation = os.environ.pop(RUN_GENERATION_ENV, None)
        game = self.storage.get_game(game_id)
        me = os.getpid()
        if generation:
            adopted = self.storage.update_owned(
                game_id, generation, {"worker_pid": me, "worker_start": runner.process_start(me)},
                states=("starting",),
            )
            if not adopted:
                raise GameDockError(
                    "Esta ejecución ya no es la vigente para el juego; no se inicia otra instancia"
                )
            try:
                cmd = self._command(game)
                self._mkdirs(game)
            except GameDockError as exc:
                self._finish(game_id, generation, "failed", str(exc), None)
                raise
        else:
            with self._exclusive(game_id, "run"):
                if self.get_game(game_id)["status"] == "running":
                    raise GameDockError("El juego ya está en ejecución; no se inicia otra instancia")
                try:
                    cmd = self._command(game)
                    self._mkdirs(game)
                except GameDockError as exc:
                    self._fail(game_id, str(exc))
                    raise
                generation = self._reserve(game_id, worker=True)
        log_path = self._log_path(game_id)

        def started(pid: int, start: str) -> None:
            self.storage.update_owned(
                game_id, generation, {"state": "running", "pid": pid, "pid_start": start}
            )

        try:
            code = runner.run_captured(
                cmd.argv, env=cmd.env, cwd=cmd.cwd, log_path=log_path, on_start=started
            )
        except GameDockError as exc:
            self._finish(game_id, generation, "failed", str(exc), None)
            raise
        if code == 0:
            self._finish(game_id, generation, "exited", "", 0)
        elif line := runner.sandbox_failure(log_path):  # run.log holds this run's output only
            if Path(cmd.argv[0]).name == "flatpak":
                where = "de Flatpak"
            elif game["platform"] == "linux":
                where = "de solo lectura (bwrap)"
            else:
                where = "del runtime de Steam"
            self._finish(game_id, generation, "failed", f"El sandbox {where} no pudo iniciar: {line}", code,
                         action="repair_sandbox")
        else:
            self._finish(game_id, generation, "failed", f"El proceso terminó con {_msg(code)}", code)
        return code

    def launch_game(self, game_id: str) -> dict:
        self.storage.get_game(game_id)
        log = str(self._log_path(game_id))
        try:
            with self._exclusive(game_id, "launch"):
                game = self.get_game(game_id)
                if game["status"] == "running":
                    return self._launch_result(game_id, "running", "Ya está en ejecución")
                try:
                    self._command(game)  # fail fast with an actionable message, nothing spawned
                    self._mkdirs(game)
                except GameDockError as exc:
                    self._fail(game_id, str(exc))
                    return {"game_id": game_id, "status": "failed", "pid": None,
                            "log_path": log, "message": str(exc)}
                generation = self._reserve(game_id, worker=False)
                argv = [*self._worker_argv, "--data-dir", str(self.data_dir), "_run", game_id]
                worker_env = {**runner.session_env(os.environ), RUN_GENERATION_ENV: generation}
                try:
                    with open(self._state_dir(game_id) / "logs" / "worker.log", "ab") as wlog:
                        proc = subprocess.Popen(
                            argv, stdin=subprocess.DEVNULL, stdout=wlog,
                            stderr=subprocess.STDOUT, start_new_session=True, env=worker_env,
                        )
                except OSError as exc:
                    message = f"No se pudo iniciar el proceso de ejecución: {exc}"
                    self._finish(game_id, generation, "failed", message, None)
                    return {"game_id": game_id, "status": "failed", "pid": None,
                            "log_path": log, "message": message}
                # Hand-off: from now on the worker (not this caller) keeps the run alive.
                self.storage.update_owned(game_id, generation, {
                    "worker_pid": proc.pid, "worker_start": runner.process_start(proc.pid),
                })
        except _Busy as exc:
            return {"game_id": game_id, "status": "failed", "pid": None,
                    "log_path": log, "message": str(exc)}
        deadline = time.time() + _LAUNCH_WAIT
        while time.time() < deadline:
            run = self.storage.get_run(game_id) or {}
            if run.get("state") != "starting" or proc.poll() is not None:
                break
            time.sleep(0.05)
        proc.poll()
        status = self.game_status(game_id)
        if status["status"] == "failed":
            return {"game_id": game_id, "status": "failed", "pid": None,
                    "log_path": status["log_path"], "message": status["message"]}
        run = self.storage.get_run(game_id) or {}
        return {
            "game_id": game_id, "status": "running", "pid": run.get("pid") or proc.pid,
            "log_path": status["log_path"],
            "message": status["message"] if status["status"] == "running"
            else "El proceso ya terminó sin errores",
        }

    def _launch_result(self, game_id: str, status: str, message: str) -> dict:
        st = self.game_status(game_id)
        return {"game_id": game_id, "status": status, "pid": st["pid"],
                "log_path": st["log_path"], "message": message}

    def _reconcile(self, game: dict) -> dict:
        run = self.storage.get_run(game["id"])
        if run and run.get("state") in ("starting", "running") and not self._run_alive(run):
            message = "El proceso terminó de forma inesperada"
            # Compare-and-set: never overwrite a newer generation reserved meanwhile.
            if self.storage.update_owned(
                game["id"], run.get("generation"),
                {"state": "failed", "message": message, "ended_at": time.time()},
                {"status": "failed", "last_error": message}, states=("starting", "running"),
            ):
                game = self.storage.get_game(game["id"])
        return dict(game)

    def game_status(self, game_id: str) -> dict:
        game = self.get_game(game_id)
        run = self.storage.get_run(game_id) or {}
        status = game["status"]
        pid = None
        if status == "running":
            if runner.is_alive(run.get("pid"), run.get("pid_start")):
                pid = run["pid"]
            elif runner.is_alive(run.get("worker_pid"), run.get("worker_start")):
                pid = run["worker_pid"]
        labels = {
            "new": "Sin preparar",
            "prepared": "Preparado (no verificado en juego)",
            "running": "Proceso en ejecución (no verificado como jugable)",
            "exited": "Cerrado",
            "failed": game["last_error"] or "Error",
        }
        return {
            "game_id": game_id, "status": status, "pid": pid, "exit_code": run.get("exit_code"),
            "log_path": run.get("log_path") or str(self._log_path(game_id)),
            "message": labels.get(status, status),
            "action": (game.get("last_action") or "") if status == "failed" else "",
        }

    # ---- diagnostics --------------------------------------------------------------------

    def diagnose_game(self, game_id: str) -> dict:
        game = self.get_game(game_id)
        checks: list[dict] = []

        def check(name: str, passed: bool, detail: str, action: str = "") -> None:
            entry = {"name": name, "passed": passed, "detail": detail}
            if action:
                entry["action"] = action
            checks.append(entry)

        sandbox = self.sandbox_health()  # cheap stat; reported for every game (#7)
        exe = Path(game["exe"])
        check("exe", exe.is_file(), str(exe))
        if game["platform"] == "linux":
            check("exec_permission", os.access(exe, os.X_OK), "permiso de ejecución del binario")
        check("working_dir", Path(game["working_dir"]).is_dir(), game["working_dir"])
        if game["platform"] == "windows":
            try:
                runtime = self._runtime_for(game)
                check("runtime", True, f"{runtime['name']} ({runtime['backend']})")
                if runtime["backend"] == "flatpak":
                    check("portal", sandbox["ok"], sandbox["message"] or sandbox["portal_path"],
                          action="" if sandbox["ok"] else "repair_sandbox")
            except GameDockError as exc:
                check("runtime", False, str(exc))
            check("prefix", Path(game["prefix_path"]).is_dir(), game["prefix_path"])
            check("userdata", Path(game["userdata_path"]).is_dir(), game["userdata_path"])
        log_path = self._log_path(game_id)
        shown = log_path if log_path.exists() else log_path.with_name("prepare.log")
        return {
            "game_id": game_id, "checks": checks, "sandbox": sandbox,
            "log_tail": runner.tail(shown), "log_path": str(log_path),
        }

    # ---- software (#13): runners, translation layers, a game's runner and renderer ----------

    def _runners(self) -> list[dict]:
        return components.runners(Path.home(), flatpak_available=shutil.which("flatpak") is not None)

    @staticmethod
    def _renderer_choices(game: dict, direct3d: dict) -> list[str]:
        """Renderers the next launch can pass: Unreal's flags, limited to the RHIs the game ships."""
        if game.get("engine") != "unreal" or game.get("platform") != "windows":
            return ["auto"]
        return ["auto", *(direct3d.get("renderers") or [r for r in _RENDERERS if r != "auto"])]

    def software_inventory(self, *, cancel=None) -> dict:
        """Every runner with its versions and the games that run on it, plus the translation layers."""
        found = self._runners()
        usable = self.list_runtimes()
        default = self._default_setting()
        resolved = runtimes.resolve_default(usable, default)
        by_id = {r["id"]: r for r in found}
        for r in found:
            r["games"] = []
            r["default"] = r["id"] == resolved["id"]
        unmatched = []
        for game in self.list_games():
            if cancel is not None and cancel.is_set():
                raise GameDockError("Cancelado")
            if game.get("platform") != "windows":
                continue
            picked = runtimes.pick(usable, game.get("runtime_id", "auto"), default)
            entry = {"id": game["id"], "name": game["name"],
                     "auto": game.get("runtime_id", "auto") in ("", "auto")}
            if picked is not None and picked["id"] in by_id:
                by_id[picked["id"]]["games"].append(entry)
            else:
                unmatched.append({**entry, "runtime_id": game.get("runtime_id", "")})
        return {"runners": found, "layers": components.layers(found), "unmatched": unmatched,
                "scanned_at": time.time()}

    def game_software(self, game_id: str) -> dict:
        """One game's software: runner and renderer in use (with versions), Direct3D, its prefix."""
        game = self.get_game(game_id)
        windows = game["platform"] == "windows"
        direct3d = components.exe_direct3d(game["exe"], engine=game.get("engine", "generic"))
        found = self._runners() if windows else []
        usable = self.list_runtimes() if windows else []
        default = runtimes.resolve_default(usable, self._default_setting() if windows else "")
        picked = runtimes.pick(usable, game.get("runtime_id", "auto"), default["setting"]) if windows else None
        current = next((r for r in found if picked and r["id"] == picked["id"]), None)
        choices = [{"id": r["id"], "name": r["name"], "version": r["version"], "backend": r["backend"],
                    "available": True} for r in found if r["available"]]
        configured = game.get("runtime_id", "auto")
        if windows and configured not in ("", "auto") and configured not in {c["id"] for c in choices}:
            choices.append({"id": configured, "name": configured.partition(":")[2] or configured,
                            "version": "", "backend": configured.partition(":")[0], "available": False})
        return {
            "game_id": game_id, "platform": game["platform"], "engine": game.get("engine", "generic"),
            "runtime_id": configured, "auto": configured in ("", "auto"), "runner": current,
            "default": default,  # #13: what "Por defecto" resolves to, and a missing saved default
            "runners": choices, "renderer": game.get("renderer", "auto"),
            "renderers": self._renderer_choices(game, direct3d), "direct3d": direct3d,
            "prefix": components.prefix_info(game["prefix_path"]) if windows else None,
        }

    def set_game_software(self, game_id: str, *, runtime_id: str | None = None,
                          renderer: str | None = None) -> dict:
        """Save the runner and/or renderer the next Jugar and Preparar use; returns the record."""
        game = self.get_game(game_id)
        values: dict[str, Any] = {}
        if runtime_id is not None:
            if game["platform"] != "windows":
                raise GameDockError("Este juego no usa Proton")
            usable = [r["id"] for r in self.list_runtimes() if r.get("available")]
            if runtime_id not in ("auto", *usable):
                raise GameDockError(f"Ese runner no está disponible: {runtime_id}")
            values["runtime_id"] = runtime_id
        if renderer is not None:
            direct3d = components.exe_direct3d(game["exe"], engine=game.get("engine", "generic"))
            if renderer not in self._renderer_choices(game, direct3d):
                raise GameDockError(f"Este juego no admite ese modo gráfico: {renderer}")
            values["renderer"] = renderer
        return self.update_game(game_id, values) if values else game

    def _runner_target(self) -> Path | None:
        """compatibilitytools.d of the Steam that runs games now (the one "auto" resolves to)."""
        found = self._runners()
        usable = [r for r in found if r["available"]]
        if usable or found:
            chosen = runtimes.pick(usable, "auto", self._default_setting()) or (usable or found)[0]
            return Path(chosen["steam_root"]) / "compatibilitytools.d"
        roots = components.steam_roots(Path.home(), shutil.which("flatpak") is not None)
        return roots[0][1] / "compatibilitytools.d" if roots else None

    def runner_releases(self, *, cancel=None) -> list[dict]:
        """GE-Proton releases that can be installed with a click (nothing is downloaded here)."""
        releases = components.ge_releases(cancel=cancel)
        installed = {r["folder"] for r in self._runners()}
        target = self._runner_target()
        for release in releases:
            release["installed"] = release["folder"] in installed
            release["target"] = str(target) if target else ""
        return releases

    def install_runner(self, tag: str, *, progress=None, cancel=None) -> dict:
        """Download, verify and extract GE-Proton ``tag`` into compatibilitytools.d; returns the runner."""
        if not _RUNNER_INSTALL.acquire(blocking=False):
            raise GameDockError("Ya se está instalando otra versión; espere a que termine")
        try:
            target = self._runner_target()
            if target is None:
                raise GameDockError("No se encontró Steam: instálelo para poder añadir versiones de Proton")
            release = next((r for r in components.ge_releases(cancel=cancel) if r["tag"] == tag), None)
            if release is None:
                raise GameDockError(f"No se encontró la versión {tag}")
            path = components.install_ge(release, target, progress=progress, cancel=cancel)
        finally:
            _RUNNER_INSTALL.release()
        found = next((r for r in self._runners() if r["path"] == str(path)), None)
        if found is None:
            raise GameDockError(f"{path.name} se instaló pero Steam no lo reconoce como runner")
        return found

    # ---- desktop ------------------------------------------------------------------------

    @staticmethod
    def _applications_dir() -> Path:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
        return Path(base) / "applications"

    def create_desktop(self, game_id: str, desktop: bool = True) -> dict:
        want = desktop
        game = self.get_game(game_id)
        content = desktop_mod.build_entry(
            name=game["name"], game_id=game_id, data_dir=self.data_dir,
            python=sys.executable, icon=game["cover_path"] or None,
        )
        return desktop_mod.write_entries(
            game_id, content, self._applications_dir(),
            desktop_mod.desktop_dir() if want else None, trust=want, desktop_requested=want,
        )

    # ---- import -------------------------------------------------------------------------

    def import_satisfactory(self, workspace: Path | str) -> dict | None:
        ws = Path(workspace).expanduser().absolute()
        exe = ws / "reference/satisfactory/FactoryGameSteam.exe"
        if not exe.is_file():
            return None
        for existing in self.storage.list_games():
            if existing["exe"] == str(exe):
                return self._reconcile(existing)
        app_id = _SATISFACTORY_APP_ID
        wrapper = ws / "tools/play-satisfactory.sh"
        try:
            match = re.search(r"STEAM_COMPAT_APP_ID=(\d+)", wrapper.read_text(encoding="utf-8"))
        except OSError:
            match = None
        if match:
            app_id = match.group(1)
        state = ws / ".tmp/satisfactory-linux/state"
        splash = ws / "reference/satisfactory/FactoryGame/Content/Splash/Splash.bmp"
        return self.add_game({
            "name": "Satisfactory (local)", "exe": str(exe), "app_id": app_id,
            "prefix_path": str(state / "compatdata"), "userdata_path": str(state / "userdata"),
            "engine": "unreal", "renderer": "dx12", "fullscreen": True,
            "cover_path": str(splash) if splash.is_file() else "",
        })

    # ---- redesign contract (docs/redesign-contract.md) ----------------------------------
    # Thin delegation only: each body lives in its owner's module, imported lazily so the
    # library keeps starting without the catalog, settings or update machinery.

    def settings(self) -> dict:
        from . import settings as settings_mod

        return settings_mod.Settings(self.data_dir).get()

    def update_settings(self, values: dict) -> dict:
        from . import settings as settings_mod

        store = settings_mod.Settings(self.data_dir)
        default = values.get("default_runtime_id") if isinstance(values, dict) else None
        if default and default != store.get().get("default_runtime_id"):
            # #13: a new default must be a runner that can run games now (a saved one that Steam
            # removed since is kept as it is, so it applies again once Steam installs it)
            usable = [r["id"] for r in self.list_runtimes() if r.get("available")]
            if default not in usable:
                raise GameDockError(f"Ese runner no está disponible: {default}")
        return store.update(values)

    def check_updates(self, *, progress=None, cancel=None) -> dict:
        from . import updates

        return updates.check_all(self, progress=progress, cancel=cancel)

    def apply_app_update(self, *, progress=None, cancel=None) -> dict:
        from . import selfupdate

        return selfupdate.apply_app_update(self, progress=progress, cancel=cancel)

    def restart_argv(self) -> list[str]:
        from . import selfupdate

        return selfupdate.restart_argv()

    def sandbox_health(self) -> dict:
        from . import sandbox

        return sandbox.portal_health()

    def repair_sandbox(self) -> dict:
        from . import sandbox

        return sandbox.repair_portal()

    def game_art(self, game_id: str, *, cancel=None) -> dict:
        from . import artwork

        return artwork.library_art(self, game_id, cancel=cancel)
