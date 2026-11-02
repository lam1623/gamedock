"""Command construction and process supervision. Stdlib only, no Qt."""

from __future__ import annotations

import os
import re
import subprocess
import threading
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


def classify_redist_exit(code: int, log_code: int | None = None) -> str:
    """Success (0/3010/1641), ``newer`` (1638: equal or newer VC++ present) or ``failed``.

    A process exit status is only 8 bits wide, so 1638 reaches us as 102; the installer log
    carries the real value and wins when present.
    """
    if log_code is not None:
        code = log_code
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
        "PRESSURE_VESSEL_FILESYSTEMS_RO": str(root),
        "PRESSURE_VESSEL_FILESYSTEMS_RW": ":".join(
            [game["prefix_path"], game["userdata_path"], str(state_dir)]
        ),
    }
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


def build_command(
    game: dict, runtime: dict | None, state_dir: Path, *, home: Path, base_env: Mapping[str, str],
    nvidia: bool | None = None, flatpak_bin: str | None = None,
) -> Command:
    state_dir = Path(state_dir)
    if game["platform"] == "linux":
        return Command(
            [game["exe"], *_game_args(game, state_dir, windows=False)],
            dict(base_env), game["working_dir"],
        )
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


def run_captured(
    argv: list[str], *, env: Mapping[str, str], cwd: str, log_path: Path,
    max_log_bytes: int = DEFAULT_LOG_BYTES, timeout: float | None = None,
    on_start: Callable[[int, str], None] | None = None,
) -> int:
    """Run ``argv`` (never through a shell), writing redacted bounded output to ``log_path``."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        raise GameDockError(f"No se pudo iniciar el proceso: {exc}") from exc
    if on_start:
        on_start(proc.pid, process_start(proc.pid) or "")
    timer = None
    if timeout:
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
    written = 0
    truncated = False
    with open(log_path, "w", encoding="utf-8", errors="replace") as out:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            if truncated:
                continue
            line = redact(raw.decode("utf-8", errors="replace"))
            if written + len(line) > max_log_bytes:
                out.write("\n[registro truncado: límite de tamaño alcanzado]\n")
                truncated = True
                continue
            out.write(line)
            out.flush()
            written += len(line)
    code = proc.wait()
    if timer:
        timer.cancel()
    return code
