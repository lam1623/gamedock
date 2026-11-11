"""Installers, shipped redistributables and running Windows setup tools in a prefix. No Qt.

Nothing here decides *when* to run anything: the install pipeline calls these helpers only after
the user's Instalar click. Classification reads file signatures (bounded), never executes the file.
Every process goes through :class:`ProtonRunner` (the pipeline's injectable seam), which builds the
same Steam/Proton chain as ``runner.build_redist_command`` and supervises the process in its own
session so a cancel kills exactly the group it started.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from . import exe_detect, runner, runtimes
from .archives import is_installer
from .downloads import Cancelled
from .errors import GameDockError
from .settings import Settings, default_data_dir

CHUNK = 1024 * 1024
SCAN_LIMIT = 16 * 1024 * 1024  # bytes of an installer read while looking for its signature
MAX_REDISTS = 16
MAX_REDIST_ENTRIES = 20_000
SETUP_TIMEOUT = 4 * 3600.0  # a silent installer of a big game can take long; cancel still works
REDIST_TIMEOUT = 900.0
WINDOW_TIMEOUT = 24 * 3600.0  # an installer window waits for the user; cancel still works
CANCEL_GRACE = 5.0  # after a cancel kill, stop waiting for output an escaped child keeps open

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # MSI databases are OLE compound files
_INNO = (b"Inno Setup Setup Data", b"rDlPtS", b"JR.Inno.Setup", b"Inno Setup Messages")
_NSIS = (b"NullsoftInst", b"Nullsoft.NSIS.exehead")
_OVERLAP = max(len(m) for m in _INNO + _NSIS)
_REDIST_FOLDERS = {"_commonredist", "redist", "_redist", "redistributables", "directx", "vcredist"}
_VC_MODERN = re.compile(r"^vc_redist\.(x64|x86|arm64)$")
_VC_ANY = re.compile(r"^(vc_?redist|vcredist)[_.\-]?(\d{4})?.*?(x64|x86|arm64)?$")
_YEAR = re.compile(r"(?<!\d)(20[01]\d|202\d)(?!\d)")
_DOTNET = re.compile(r"dotnet|ndp\d|netfx|windowsdesktop-runtime")


# ---- classification ---------------------------------------------------------------------------


def classify(path: Path | str) -> str:
    """``inno``, ``nsis`` or ``msi`` from the file's own signature, else ``unknown``.

    Reads at most SCAN_LIMIT bytes in CHUNK-sized blocks; the name plays no part.
    """
    found: set[str] = set()
    try:
        with open(path, "rb") as handle:
            head = handle.read(max(CHUNK, 0x40))
            if head[:8] == _OLE:
                return "msi"
            if head[:2] != b"MZ":
                return "unknown"
            if head[0x30:0x34] == b"Inno":
                return "inno"
            data, read = head, len(head)
            while True:
                if any(m in data for m in _INNO):
                    found.add("inno")
                    break
                if any(m in data for m in _NSIS):
                    found.add("nsis")
                if read >= SCAN_LIMIT:
                    break
                block = handle.read(min(CHUNK, SCAN_LIMIT - read))
                if not block:
                    break
                read += len(block)
                data = data[-_OVERLAP:] + block
    except OSError:
        return "unknown"
    if "inno" in found:
        return "inno"
    return "nsis" if "nsis" in found else "unknown"


def win_path(path: Path | str) -> str:
    """The Windows view of a host path inside Proton (``Z:`` is the host root)."""
    text = str(path)
    if not text.startswith("/"):
        raise GameDockError(f"Se esperaba una ruta absoluta: {text}")
    return "Z:" + text.replace("/", "\\")


def silent_args(kind: str, target_win_path: str) -> list[str] | None:
    """Unattended switches installing into ``target_win_path``; None means an interactive window."""
    if kind == "inno":
        return ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", f"/DIR={target_win_path}"]
    if kind == "nsis":
        # NSIS reads /D= raw to the end of the command line: last, unquoted, so no whitespace.
        if any(ch.isspace() or ch == '"' for ch in target_win_path):
            return None
        return ["/S", f"/D={target_win_path}"]
    if kind == "msi":
        return ["/qn", "/norestart", f"TARGETDIR={target_win_path}"]
    return None


def install_invocation(kind: str, installer: Path | str, target: Path | str) -> tuple[str, list[str] | None]:
    """(program, args) for an installer; args None = run it with no switches in a window."""
    target_win = win_path(target)
    if kind == "msi":
        return "msiexec", ["/i", win_path(installer), *(silent_args("msi", target_win) or [])]
    return str(installer), silent_args(kind, target_win)


def _is_setup_name(name: str) -> bool:
    stem = Path(name).stem.casefold()
    if exe_detect._UNINSTALLER.match(stem) or exe_detect._REDIST_NAME.match(stem):
        return False
    if exe_detect._ANTICHEAT.search(stem):
        return False
    return is_installer(name)


def find_installer(root: Path | str) -> str | None:
    """The installer at the top level of an extracted tree (wrapper folder skipped), or None.

    MSI databases and setup-named executables count; a recognised signature wins, then the plain
    name ``setup.exe``. Nested setups (tools, redistributables, anti-cheat) never count.
    """
    base = exe_detect.effective_root(Path(root))
    candidates: list[tuple[int, int, str, str]] = []
    try:
        entries = sorted(os.scandir(base), key=lambda e: e.name.casefold())
    except OSError:
        return None
    for entry in entries:
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            continue
        name = entry.name.casefold()
        if name.endswith(".msi"):
            if classify(entry.path) == "msi":
                candidates.append((0, 0, name, entry.path))
        elif name.endswith(".exe") and _is_setup_name(entry.name):
            kind = classify(entry.path)
            if kind == "msi":
                continue
            try:
                with open(entry.path, "rb") as handle:
                    if handle.read(2) != b"MZ":
                        continue
            except OSError:
                continue
            candidates.append((0 if kind != "unknown" else 1, 0 if name == "setup.exe" else 1, name, entry.path))
    candidates.sort()
    return candidates[0][3] if candidates else None


# ---- redistributables shipped with a game -----------------------------------------------------


def _redist_entry(path: Path, rel_dirs: list[str]) -> dict | None:
    stem = path.stem.casefold()
    if _DOTNET.search(stem) or any(_DOTNET.search(d) for d in rel_dirs):
        return None  # Proton ships Wine Mono
    if stem == "dxsetup":
        return {"path": str(path), "kind": "directx", "args": ["/silent"], "label": "DirectX"}
    match = _VC_ANY.match(stem)
    if not match:
        return None
    years = [int(y) for d in [*rel_dirs, stem] for y in _YEAR.findall(d)]
    year = years[-1] if years else None
    modern = year >= 2015 if year is not None else bool(_VC_MODERN.match(stem))
    arch = "x86" if "x86" in stem else "arm64" if "arm64" in stem else "x64"
    span = "2015+" if modern else (str(year) if year else "2005-2013")
    args = ["/install", "/quiet", "/norestart"] if modern else ["/q", "/norestart"]
    return {"path": str(path), "kind": "vcredist", "args": args, "label": f"Visual C++ {span} ({arch})"}


def find_redistributables(root: Path | str) -> list[dict]:
    """Redistributable installers inside the game's redist folders, with their silent switches.

    ``[{"path", "kind": "vcredist" | "directx", "args", "label"}]``, sorted by path, at most
    MAX_REDISTS. Only real MZ files inside ``_CommonRedist``, ``Redist``, ``DirectX`` or ``vcredist``
    folders; symlinks are neither listed nor followed.
    """
    root = Path(root)
    found: list[dict] = []
    visited = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs.sort(key=str.casefold)
        rel_dirs = [p.casefold() for p in Path(current).relative_to(root).parts]
        if len(rel_dirs) >= exe_detect.MAX_DEPTH:
            dirs[:] = []
        visited += len(files) + len(dirs)
        if visited > MAX_REDIST_ENTRIES:
            break
        if not _REDIST_FOLDERS.intersection(rel_dirs):
            continue
        for name in sorted(files, key=str.casefold):
            if not name.casefold().endswith(".exe"):
                continue
            path = Path(current) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                with open(path, "rb") as handle:
                    if handle.read(2) != b"MZ":
                        continue
            except OSError:
                continue
            entry = _redist_entry(path, rel_dirs)
            if entry:
                found.append(entry)
    found.sort(key=lambda r: r["path"].casefold())
    return found[:MAX_REDISTS]


# ---- commands and processes -------------------------------------------------------------------


def build_windows_command(
    game: dict, runtime: dict, exe: str, args: list[str], state_dir: Path, *, home: Path,
    base_env: Mapping[str, str], nvidia: bool | None = None, flatpak_bin: str | None = None,
) -> runner.Command:
    """Run ``exe`` with ``args`` inside ``game``'s prefix, through the same chain as
    ``runner.build_redist_command`` (and with the same read-only guard)."""
    state_dir = Path(state_dir)
    runner._check_readonly_paths(game, state_dir)
    nvidia = runner.nvidia_present() if nvidia is None else nvidia
    return runner._wrap_proton(game, runtime, state_dir, Path(home), base_env, nvidia, flatpak_bin,
                               [str(exe), *args])


def _kill_group(pid: int, start: str) -> None:
    """SIGKILL the session started for ``pid``, only while it is still that same process."""
    if not runner.is_alive(pid, start):
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_setup(
    cmd: runner.Command, *, log_path: Path, timeout: float, cancel: threading.Event | None = None,
    on_start: Callable[[int, str], None] | None = None, poll: float = 0.2,
) -> int:
    """Run a setup tool to completion and return its exit code; raises Cancelled on cancel.

    The process runs in its own session (``runner.run_captured`` with a timeout), its output is
    redacted and bounded in ``log_path``, and a cancel kills exactly that session's group.
    """
    if cancel is not None and cancel.is_set():
        raise Cancelled
    owner: dict = {}
    outcome: dict = {}

    def started(pid: int, start: str) -> None:
        owner.update(pid=pid, start=start)
        if on_start:
            on_start(pid, start)

    def work() -> None:
        try:
            outcome["code"] = runner.run_captured(cmd.argv, env=cmd.env, cwd=cmd.cwd, log_path=log_path,
                                                  timeout=timeout, on_start=started)
        except BaseException as exc:  # handed to the calling thread below
            outcome["error"] = exc

    thread = threading.Thread(target=work, name="gamedock-setup", daemon=True)
    thread.start()
    killed_at: float | None = None
    while thread.is_alive():
        thread.join(poll)
        if killed_at is None and cancel is not None and cancel.is_set() and "pid" in owner:
            _kill_group(owner["pid"], owner["start"])
            killed_at = time.monotonic()
        if killed_at is not None and time.monotonic() - killed_at >= CANCEL_GRACE:
            # A descendant that left the session still holds the output pipe: the owned group is
            # dead, so stop waiting; the daemon reader ends when that pipe closes or at its timeout.
            break
    if "error" in outcome:
        raise outcome["error"]
    if killed_at is not None or (cancel is not None and cancel.is_set()):
        raise Cancelled
    return outcome["code"]


_UNSET = object()


class ProtonRunner:
    """The pipeline's default runner seam: Windows programs in a record's prefix through Proton.

    ``discover`` (runtime list), ``execute`` (process supervision), ``flatpak_bin`` and ``base_env``
    are injectable so tests never look at the host's Steam or start Proton.
    """

    def __init__(self, *, home: Path | None = None, discover: Callable[[], list] | None = None,
                 execute: Callable[..., int] = run_setup, flatpak_bin=_UNSET,
                 base_env: Mapping[str, str] | None = None,
                 default_runtime: Callable[[], str] | None = None) -> None:
        # #13: the Settings default runner ("Proton por defecto") of the data dir GameService uses
        self._default_runtime = default_runtime or (lambda: str(Settings(default_data_dir(home)).get().get(
            "default_runtime_id") or ""))
        self.home = Path(home) if home else Path.home()
        self.flatpak_bin: str | None = shutil.which("flatpak") if flatpak_bin is _UNSET else flatpak_bin  # type: ignore[assignment]
        self._discover = discover or (lambda: runtimes.discover(
            home=self.home, flatpak_available=self.flatpak_bin is not None))
        self._execute = execute
        self._base_env = base_env

    def runtime_for(self, game: dict) -> dict:
        found = self._discover()
        runtime = runtimes.pick(found, game.get("runtime_id") or "auto", self._default_runtime())
        if runtime is None or not runtime.get("available"):
            raise GameDockError(
                "No hay un runtime Proton disponible. Instale Proton Experimental y su runtime "
                "requerido desde Steam (Flatpak)."
            )
        return runtime

    def run_windows(self, game: dict, exe: str, args: list[str], *, state_dir: Path, log_path: Path,
                    cancel: threading.Event | None = None, timeout: float = SETUP_TIMEOUT,
                    on_start: Callable[[int, str], None] | None = None) -> int:
        """Run ``exe args`` in ``game["prefix_path"]`` and wait for it; returns the exit code."""
        runtime = self.runtime_for(game)
        base_env = self._base_env if self._base_env is not None else runner.session_env(os.environ)
        state_dir = Path(state_dir)
        cmd = build_windows_command(game, runtime, exe, args, state_dir, home=self.home,
                                    base_env=base_env, flatpak_bin=self.flatpak_bin)
        for sub in ("logs", "cache", "tmp"):
            (state_dir / sub).mkdir(parents=True, exist_ok=True)
        Path(game["prefix_path"]).mkdir(parents=True, exist_ok=True)
        Path(game["userdata_path"]).mkdir(parents=True, exist_ok=True)
        return self._execute(cmd, log_path=Path(log_path), timeout=timeout, cancel=cancel, on_start=on_start)
