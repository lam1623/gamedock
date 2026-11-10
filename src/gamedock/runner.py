"""Command construction and process supervision. Stdlib only, no Qt."""

from __future__ import annotations

import os
import re
import selectors
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .errors import GameDockError
from .runtimes import FLATPAK_APP, to_sandbox_path

_SESSION_KEYS = (
    "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
)
_REDIST_NAME = "vc_redist.x64.exe"
_REDIST_DIRS = ("Engine/Extras/Redist/en-us", "Engine/Extras/Redist", "_CommonRedist/vcredist")
DEFAULT_LOG_BYTES = 5 * 1024 * 1024
DRAIN_GRACE = 2.0  # seconds to keep draining output after a timeout kill
_HRESULT_WIN32 = 0x80070000  # HRESULT_FROM_WIN32 severity + facility bits


@dataclass(frozen=True)
class Command:
    argv: list[str]
    env: dict[str, str]
    cwd: str


# ---- layout -----------------------------------------------------------------------------

def install_root(exe: Path) -> Path:
    exe = Path(exe)
    for parent in exe.parents:
        if (parent / "Engine").is_dir():
            return parent
    parts = exe.parts
    if "Binaries" in parts:
        idx = len(parts) - 1 - parts[::-1].index("Binaries")
        if idx >= 2:
            return Path(*parts[: idx - 1])
    return exe.parent


def detect_engine(exe: Path) -> str:
    exe = Path(exe)
    if (exe.parent / "Engine").is_dir() or "Binaries" in exe.parts:
        return "unreal"
    return "generic"


def find_redist(root: Path) -> Path | None:
    for rel in _REDIST_DIRS:
        candidate = Path(root) / rel / _REDIST_NAME
        if candidate.is_file():
            return candidate
    return None


def installer_exit_code(log: Path) -> int | None:
    """Last ``Exit code: 0x...`` reported by the VC++ installer's own log (not 8-bit truncated)."""
    try:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = re.findall(r"Exit code:\s*0x([0-9a-fA-F]+)", text)
    return int(found[-1], 16) if found else None


def _installer_code(code: int) -> int:
    """Unwrap ``HRESULT_FROM_WIN32(n)`` (0x8007nnnn, signed or unsigned) to ``n``.

    Any other high bits (other facilities, customer bit, ...) are kept, so unrelated
    HRESULTs never collapse onto a known Win32 result.
    """
    unsigned = code & 0xFFFFFFFF
    if unsigned & 0xFFFF0000 == _HRESULT_WIN32 and unsigned & 0xFFFF:
        return unsigned & 0xFFFF
    return code


def classify_redist_exit(code: int, log_code: int | None = None) -> str:
    """Success (0/3010/1641), ``newer`` (1638: equal or newer VC++ present) or ``failed``.

    A process exit status is only 8 bits wide, so 1638 reaches us as 102; the installer log
    carries the real value (possibly as HRESULT 0x80070666) and wins when present.
    """
    if log_code is not None:
        code = _installer_code(log_code)
    else:
        code = _installer_code(code)
    ok, newer = {0, 3010, 1641}, {1638}
    if code in ok or (log_code is None and code in {c & 0xFF for c in ok}):
        return "installed"
    if code in newer or (log_code is None and code in {c & 0xFF for c in newer}):
        return "newer"
    return "failed"


# ---- environment and commands -------------------------------------------------------------

def session_env(base: Mapping[str, str]) -> dict[str, str]:
    """Copy ``base`` and borrow missing desktop session variables from the user manager."""
    env = dict(base)
    missing = [k for k in _SESSION_KEYS if k not in env]
    if not missing:
        return env
    try:
        res = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return env
    for line in res.stdout.splitlines():
        key, _, value = line.partition("=")
        if key in missing and value:
            env[key] = value
    return env


def nvidia_present() -> bool:
    return Path("/proc/driver/nvidia/version").exists()


def _check_flatpak_path(path: str) -> str:
    if ":" in path:
        raise GameDockError(f"La ruta contiene dos puntos y Flatpak no puede exponerla: {path}")
    return path


def _win(path: str) -> str:
    return "Z:" + path


def _overrides_readonly(path: str, root: str) -> bool:
    """True when a writable ``path`` equals or contains the protected install ``root``."""
    real, root = os.path.realpath(path), os.path.realpath(root)
    return real == root or root.startswith(real.rstrip(os.sep) + os.sep)


def _check_readonly_paths(game: dict, state_dir: Path) -> None:
    """With ``writable_game_dir=false`` no mutable path may re-grant the whole install root.

    Explicit subdirectories of the root keep working; equal or containing paths are refused
    instead of silently undoing the read-only protection.
    """
    if game.get("writable_game_dir"):
        return
    root = str(install_root(Path(game["exe"])))
    paths = [("userdata_path", game["userdata_path"]), ("estado", str(state_dir))]
    if game["platform"] == "windows":
        paths.insert(0, ("prefix_path", game["prefix_path"]))
    for name, path in paths:
        if _overrides_readonly(path, root):
            raise GameDockError(
                f"La carpeta del juego es de solo lectura, pero «{name}» ({path}) es esa carpeta "
                "o la contiene. Elija una ruta fuera de ella o una subcarpeta, o active "
                "«escribir en la carpeta del juego»."
            )


def _proton_env(game: dict, runtime: dict, state_dir: Path, home: Path, nvidia: bool) -> dict[str, str]:
    flatpak = runtime["backend"] == "flatpak"
    steam_root = to_sandbox_path(runtime["steam_root"], home) if flatpak else runtime["steam_root"]
    root = install_root(Path(game["exe"]))
    env = {
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": steam_root,
        "STEAM_COMPAT_DATA_PATH": game["prefix_path"],
        "STEAM_COMPAT_INSTALL_PATH": str(root),
        "STEAM_COMPAT_LIBRARY_PATHS": str(root),
        "PROTON_LOG_DIR": str(state_dir / "logs"),
        "DXVK_LOG_PATH": str(state_dir / "logs"),
        "XDG_CACHE_HOME": str(state_dir / "cache"),
        "TMPDIR": str(state_dir / "tmp"),
    }
    rw = [game["prefix_path"], game["userdata_path"], str(state_dir)]
    if game.get("writable_game_dir"):
        # Explicit opt-in: the inner pressure-vessel runtime must match the outer :rw grant.
        rw.insert(0, str(root))
    else:
        env["PRESSURE_VESSEL_FILESYSTEMS_RO"] = str(root)
    env["PRESSURE_VESSEL_FILESYSTEMS_RW"] = ":".join(rw)
    if game.get("app_id"):
        env.update({
            "STEAM_COMPAT_APP_ID": game["app_id"],
            "SteamAppId": game["app_id"],
            "SteamGameId": game["app_id"],
        })
    if nvidia:
        env.update({
            "__NV_PRIME_RENDER_OFFLOAD": "1",
            "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
            "__VK_LAYER_NV_optimus": "NVIDIA_only",
        })
    return env


def _game_args(game: dict, state_dir: Path, windows: bool) -> list[str]:
    extra = list(game.get("args", []))
    if game.get("engine") != "unreal":
        return extra
    userdir = game["userdata_path"].rstrip("/") + "/"
    abslog = str(state_dir / "logs" / "unreal.log")
    out = [
        f"-UserDir={_win(userdir) if windows else userdir}",
        f"-abslog={_win(abslog) if windows else abslog}",
    ]
    renderer = game.get("renderer", "auto")
    if renderer in ("dx12", "dx11") and windows:
        out.append(f"-{renderer}")
    elif renderer == "vulkan":
        out.append("-vulkan")
    if game.get("fullscreen"):
        out.append("-fullscreen")
    return out + extra


def _wrap_proton(
    game: dict, runtime: dict, state_dir: Path, home: Path, base_env: Mapping[str, str],
    nvidia: bool, flatpak_bin: str | None, proton_tail: list[str],
) -> Command:
    """Chain: runtime _v2-entry-point -> proton waitforexitandrun -> ``proton_tail``."""
    game_env = _proton_env(game, runtime, state_dir, home, nvidia)
    flatpak = runtime["backend"] == "flatpak"
    proton = to_sandbox_path(runtime["proton_path"], home) if flatpak else runtime["proton_path"]
    entry = runtime["runtime_path"]
    if flatpak:
        entry = to_sandbox_path(entry, home) if entry else ""
    chain = ["--verb=waitforexitandrun", "--", proton, "waitforexitandrun", *proton_tail]
    cwd = game["working_dir"]
    if not flatpak:
        argv = [entry, *chain] if entry else [proton, "waitforexitandrun", *proton_tail]
        return Command(argv, {**base_env, **game_env}, cwd)
    if flatpak_bin is None:
        raise GameDockError("Steam Flatpak requiere el comando flatpak, que no está instalado")
    root = install_root(Path(game["exe"]))
    mode = "rw" if game.get("writable_game_dir") else "ro"
    grants = [(str(root), mode), (game["prefix_path"], "rw"), (game["userdata_path"], "rw"),
              (str(state_dir), "rw")]
    argv = [flatpak_bin, "run"]
    for path, perm in grants:
        argv.append(f"--filesystem={_check_flatpak_path(path)}:{perm}")
    argv.append(f"--cwd={cwd}")
    argv += [f"--env={k}={v}" for k, v in game_env.items()]
    if entry:
        argv += [f"--command={entry}", FLATPAK_APP, *chain]
    else:
        argv += [f"--command={proton}", FLATPAK_APP, "waitforexitandrun", *proton_tail]
    return Command(argv, dict(base_env), cwd)


def find_bwrap() -> str | None:
    """bubblewrap binary used to mount a native game's installation read-only."""
    found = shutil.which("bwrap")
    if found:
        return found
    for candidate in ("/usr/bin/bwrap", "/bin/bwrap"):
        if os.access(candidate, os.X_OK):
            return candidate
    return None


_NO_BWRAP = (
    "No se puede proteger la carpeta del juego en solo lectura: falta bwrap (bubblewrap). "
    "Instale bubblewrap, o active «escribir en la carpeta del juego» si el juego lo necesita."
)


def _readonly_wrapper(bwrap: str, game: dict, state_dir: Path) -> list[str]:
    """Same filesystem view as the user, with the installation folder mounted read-only.

    Private state and userdata stay writable even when configured inside that folder.
    """
    root = os.path.realpath(install_root(Path(game["exe"])))
    argv = [bwrap, "--dev-bind", "/", "/", "--ro-bind", root, root]
    for path in (game["userdata_path"], str(state_dir)):
        real = os.path.realpath(path)
        if real == root or real.startswith(root + os.sep):
            argv += ["--bind", real, real]
    return [*argv, "--"]


def verify_readonly(cmd: Command, timeout: float = 15) -> None:
    """Prove the read-only wrapper of ``cmd`` can actually be set up; never silently skip it."""
    if "--" not in cmd.argv:
        return
    probe = [*cmd.argv[: cmd.argv.index("--") + 1], "/bin/sh", "-c", "exit 0"]
    try:
        res = subprocess.run(
            probe, capture_output=True, text=True, timeout=timeout, check=False,
            env=dict(cmd.env), cwd=cmd.cwd,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise GameDockError(f"bwrap no pudo proteger la carpeta del juego: {exc}") from exc
    if res.returncode != 0:
        detail = redact(res.stderr.strip())[-300:] or f"código {res.returncode}"
        raise GameDockError(
            f"bwrap no pudo montar la carpeta del juego en solo lectura ({detail}). "
            "Revise que bubblewrap funcione, o active «escribir en la carpeta del juego»."
        )


def build_command(
    game: dict, runtime: dict | None, state_dir: Path, *, home: Path, base_env: Mapping[str, str],
    nvidia: bool | None = None, flatpak_bin: str | None = None, bwrap: str | None = None,
) -> Command:
    state_dir = Path(state_dir)
    _check_readonly_paths(game, state_dir)
    if game["platform"] == "linux":
        argv = [game["exe"], *_game_args(game, state_dir, windows=False)]
        if not game.get("writable_game_dir"):
            if not bwrap:
                raise GameDockError(_NO_BWRAP)
            argv = [*_readonly_wrapper(bwrap, game, state_dir), *argv]
        return Command(argv, dict(base_env), game["working_dir"])
    if runtime is None:
        raise GameDockError("No hay un runtime Proton disponible para este juego")
    nvidia = nvidia_present() if nvidia is None else nvidia
    tail = [game["exe"], *_game_args(game, state_dir, windows=True)]
    return _wrap_proton(game, runtime, state_dir, Path(home), base_env, nvidia, flatpak_bin, tail)


def build_redist_command(
    game: dict, runtime: dict, redist: Path, state_dir: Path, *, home: Path,
    base_env: Mapping[str, str], nvidia: bool | None = None, flatpak_bin: str | None = None,
) -> Command:
    state_dir = Path(state_dir)
    _check_readonly_paths(game, state_dir)
    log = _win(str(state_dir / "logs" / "vc-redist-install.log"))
    tail = [str(redist), "/install", "/quiet", "/norestart", "/log", log]
    nvidia = nvidia_present() if nvidia is None else nvidia
    return _wrap_proton(game, runtime, state_dir, Path(home), base_env, nvidia, flatpak_bin, tail)


# ---- process identity ---------------------------------------------------------------------

def process_start(pid: int) -> str | None:
    """Start time in clock ticks since boot (field 22 of /proc/PID/stat), or None."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    return fields[19] if len(fields) > 19 else None


def is_alive(pid: int | None, start: str | None) -> bool:
    if not pid or not start:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    fields = stat.rpartition(")")[2].split()
    return len(fields) > 19 and fields[19] == start and fields[0] != "Z"


# ---- logs ---------------------------------------------------------------------------------

_SECRET_RES = (
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)(://[^/\s:@]+:)[^@\s/]+@"),
    re.compile(
        r"(?i)\b([\w.-]*(?:token|secret|passw(?:or)?d|passwd|api[_-]?key|authorization|credential)"
        r"[\w.-]*)(\s*[=:]\s*)(?:\"[^\"]*\"|'[^']*'|\S+)"
    ),
)


def redact(text: str) -> str:
    text = _SECRET_RES[0].sub(r"\1 [REDACTED]", text)
    text = _SECRET_RES[1].sub(r"\1[REDACTED]@", text)
    return _SECRET_RES[2].sub(r"\1\2[REDACTED]", text)


# ---- failure classification (issue #7) ------------------------------------------------------

# Lines that show the sandbox itself failed to start, before Proton or the game ran: bwrap's own
# fatal errors, a dead FUSE mount (the document portal), and flatpak's own run errors. Kept narrow
# on purpose: a game that prints "error: ..." and crashes must not read as a sandbox failure.
_SANDBOX_LINE_RES = (
    re.compile(r"^bwrap: \S"),
    re.compile(r"Transport endpoint is not connected"),
    re.compile(
        r"^error: (?:\S+/\S+ not installed\b|Failed to (?:execute child process|start command"
        r"|sync with dbus proxy|determine parts from ref)|ldconfig failed|Unable to allocate "
        r"instance id|.*\b(?:bwrap|bubblewrap|document portal)\b)"
    ),
)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SANDBOX_SCAN_BYTES = 64 * 1024
_SANDBOX_LINE_CHARS = 300


def sandbox_failure(output: str | Path, *, max_bytes: int = SANDBOX_SCAN_BYTES) -> str | None:
    """First line of ``output`` showing the sandbox failed to start, or None.

    ``output`` is captured text, or the path of a log written for one run (only its first
    ``max_bytes`` are read: a sandbox fails before the game prints anything).
    """
    if isinstance(output, Path):
        try:
            with open(output, "rb") as fh:
                output = fh.read(max_bytes).decode("utf-8", errors="replace")
        except OSError:
            return None
    for raw in output[:max_bytes].splitlines():
        line = _ANSI_RE.sub("", raw).strip()
        if line and any(rx.search(line) for rx in _SANDBOX_LINE_RES):
            return line if len(line) <= _SANDBOX_LINE_CHARS else line[: _SANDBOX_LINE_CHARS - 3] + "..."
    return None


def tail(path: Path, max_bytes: int = 16 * 1024) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read()
    except OSError:
        return ""
    return redact(data.decode("utf-8", errors="replace"))


def _kill_owned_group(proc: subprocess.Popen) -> None:
    """SIGKILL the session/process group created for ``proc`` and nothing else.

    ``proc`` has not been reaped yet, so its PID (the group id) cannot have been reused.
    """
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def run_captured(
    argv: list[str], *, env: Mapping[str, str], cwd: str, log_path: Path,
    max_log_bytes: int = DEFAULT_LOG_BYTES, timeout: float | None = None,
    on_start: Callable[[int, str], None] | None = None, drain_grace: float = DRAIN_GRACE,
) -> int:
    """Run ``argv`` (never through a shell), writing redacted bounded output to ``log_path``.

    With ``timeout`` (setup tools) the process runs in its own session; on expiry only that
    owned group is killed and output draining stops ``drain_grace`` seconds later even if an
    escaped descendant keeps the pipe open. Without ``timeout`` (games) nothing changes: the
    process stays in our session and is waited for as long as it runs.
    """
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=timeout is not None,
        )
    except OSError as exc:
        raise GameDockError(f"No se pudo iniciar el proceso: {exc}") from exc
    if on_start:
        on_start(proc.pid, process_start(proc.pid) or "")
    deadline = time.monotonic() + timeout if timeout is not None else None
    killed_at: float | None = None
    written = 0
    truncated = False
    pending = b""
    assert proc.stdout is not None
    fd = proc.stdout.fileno()

    with open(log_path, "w", encoding="utf-8", errors="replace") as out:

        def emit(raw: bytes) -> None:
            nonlocal written, truncated
            if truncated:
                return
            line = redact(raw.decode("utf-8", errors="replace"))
            if written + len(line) > max_log_bytes:
                out.write("\n[registro truncado: límite de tamaño alcanzado]\n")
                truncated = True
                return
            out.write(line)
            out.flush()
            written += len(line)

        with selectors.DefaultSelector() as sel:
            sel.register(fd, selectors.EVENT_READ)
            while True:
                wait = None
                if deadline is not None:
                    now = time.monotonic()
                    if killed_at is None and now >= deadline:
                        _kill_owned_group(proc)
                        killed_at = now
                        out.write(f"\n[tiempo de espera agotado tras {timeout:g} s]\n")
                    if killed_at is not None:
                        wait = killed_at + drain_grace - now
                        if wait <= 0:
                            out.write("\n[salida abandonada: un proceso hijo mantiene la salida]\n")
                            break
                    else:
                        wait = deadline - now
                if not sel.select(wait):
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                pending += chunk
                *lines, pending = pending.split(b"\n")
                for raw in lines:
                    emit(raw + b"\n")
        if pending:
            emit(pending)
    proc.stdout.close()
    if killed_at is None and deadline is not None:
        # Output ended (or was closed) before the leader exited: the deadline still applies.
        try:
            return proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            _kill_owned_group(proc)
            killed_at = time.monotonic()
            with open(log_path, "a", encoding="utf-8") as out:
                out.write(f"\n[tiempo de espera agotado tras {timeout:g} s]\n")
    if killed_at is None:
        return proc.wait()
    try:
        return proc.wait(timeout=drain_grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait()
