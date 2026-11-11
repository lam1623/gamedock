"""One-click install pipeline (owner: install child; docs/redesign-contract.md, "Install pipeline").

Stages: queued, resolving, downloading, extracting, installing, detecting, registering, preparing,
shortcut, then ready; or waiting / failed / cancelled. Every method runs synchronously (call it from
a worker) and reports ``Install`` snapshots through ``progress``.

The user's click (``start``, ``start_local`` or ``resume``) is what runs a stage: in ``auto`` mode
one click runs every stage, in ``steps`` mode each later stage waits for its own click. Nothing is
executed before that click, an ambiguous executable always waits for the user's choice, and every
process goes through the injectable runner seam (``installers.ProtonRunner`` by default).

Records live in ``<data_dir>/catalog/installs.sqlite3`` so they survive a restart. A record found
mid-stage without its owner (the process died) becomes ``failed`` with an "Interrumpido" message
and resumes from that stage; a finished download is never fetched again while its archive exists.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from . import archives, exe_detect, installers
from . import runner as runner_mod
from .downloads import ARCHIVE_EXTENSIONS, Cancelled, process_start
from .downloads import classify as classify_link
from .errors import GameDockError
from .settings import DEFAULTS, Settings

STAGES = (
    "queued", "resolving", "downloading", "extracting", "installing", "detecting",
    "registering", "preparing", "shortcut", "ready",
)
END_STATES = ("ready", "failed", "cancelled")
WORK_STAGES = STAGES[:-1]  # a record found in one of these without its owner was interrupted
EMIT_INTERVAL = 0.25  # at most one transfer snapshot per this many seconds
PERSIST_INTERVAL = 1.0  # transfer progress is written to SQLite at most this often
MAX_CHOICES = 10
CHOICE_FLOOR = 0.1  # below this a candidate is an installer, redistributable or helper: never the game
MAX_PROGRAM_FOLDERS = 256  # children of each Program Files-like folder looked at after an installer window
STAGE_LABELS = {
    "queued": "En cola", "resolving": "Buscando el enlace", "downloading": "Descargando",
    "extracting": "Extrayendo", "installing": "Instalando", "detecting": "Buscando el ejecutable",
    "registering": "Añadiendo a la biblioteca", "preparing": "Preparando",
    "shortcut": "Creando el acceso directo", "ready": "Listo para jugar",
}
FIRST_STAGE = {"catalog": "resolving", "archive": "extracting", "installer": "installing", "exe": "registering"}
_LOCAL_ARCHIVES = (*ARCHIVE_EXTENSIONS, ".tar.gz", ".tar.xz", ".tar.bz2", ".tbz2", ".txz", ".tar.zst")
_PROGRAM_BASES = ("Program Files", "Program Files (x86)", "Games", "GOG Games")
_WINE_DEFAULTS = {
    "common files", "internet explorer", "windows media player", "windows nt", "microsoft.net",
    "windowspowershell", "microsoft", "steam", "windows defender", "windows mail", "windows photo viewer",
}
_SANDBOX_LINE = re.compile(
    r"^.*(?:bwrap:|Transport endpoint is not connected|flatpak: error|error: .*portal).*$",
    re.MULTILINE | re.IGNORECASE,
)
_LABEL = re.compile(r"\bv?\d+(?:\.\d+)+[a-z]?\b", re.IGNORECASE)
_FREE_DOWNLOAD = re.compile(r"\s*free download.*$", re.IGNORECASE)
RUNNING_UPDATE = "El juego está en ejecución; ciérralo antes de actualizarlo"

# Install ids being driven by this process (one driver per record; threads share the process).
_ACTIVE: set[str] = set()
_ACTIVE_LOCK = threading.Lock()


class _StageError(GameDockError):
    """A stage failure that may offer the UI a GameService method as a button."""

    def __init__(self, message: str, action: str = "") -> None:
        super().__init__(message)
        self.action = action


_STOP = object()  # a stage handler asks the driver to stop (waiting for the user)


def _clean_title(raw: str) -> tuple[str, str]:
    """(display title, release label) from a page title such as 'Game v1.3.2 Free Download'."""
    text = _FREE_DOWNLOAD.sub("", raw or "").strip()
    match = _LABEL.search(text)
    label = match.group(0) if match else ""
    if match and text[: match.start()].strip():
        text = text[: match.start()].strip(" -–:")
    return text[:120], label


def _inside(path: Path | str, base: Path | str) -> bool:
    real, root = os.path.realpath(path), os.path.realpath(base)
    return real == root or real.startswith(root.rstrip(os.sep) + os.sep)


def _live(rec: dict) -> bool:
    return rec["stage"] in WORK_STAGES or rec.get("waiting_for") == "installer_window"


def _game_candidates(roots: list[str], title: str = "") -> list[dict]:
    """Executables that may be the game, best first: installers and helpers never are."""
    found: list[dict] = []
    for root in roots:
        found += [c for c in exe_detect.rank_executables(root, title) if c["score"] >= CHOICE_FLOOR]
    found.sort(key=lambda c: -c["score"])
    return found


class _Rate:
    """Bytes per second over the last few seconds of samples."""

    def __init__(self, window: float = 3.0) -> None:
        self.window = window
        self.samples: deque[tuple[float, int]] = deque(maxlen=4096)

    def add(self, done: int) -> float:
        now = time.monotonic()
        self.samples.append((now, done))
        while len(self.samples) > 2 and now - self.samples[0][0] > self.window:
            self.samples.popleft()
        first_time, first_done = self.samples[0]
        elapsed = now - first_time
        return max(0.0, (done - first_done) / elapsed) if elapsed > 0 else 0.0


class _Store:
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS installs (
        id TEXT PRIMARY KEY,
        record TEXT NOT NULL,
        state TEXT NOT NULL,
        owner_pid INTEGER NOT NULL DEFAULT 0,
        owner_start TEXT NOT NULL DEFAULT '',
        created REAL NOT NULL
    );
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as conn:
            conn.executescript(self.SCHEMA)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
        finally:
            conn.close()

    def insert(self, rec: dict, st: dict) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO installs (id, record, state, owner_pid, owner_start, created) VALUES (?, ?, ?, ?, ?, ?)",
                (rec["id"], json.dumps(rec), json.dumps(st), os.getpid(), process_start(os.getpid()), rec["created"]),
            )

    def save(self, rec: dict, st: dict) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE installs SET record=?, state=? WHERE id=?", (json.dumps(rec), json.dumps(st), rec["id"]))

    def own(self, install_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE installs SET owner_pid=?, owner_start=? WHERE id=?",
                         (os.getpid(), process_start(os.getpid()), install_id))

    def load(self, install_id: str):
        with self.connect() as conn:
            return conn.execute("SELECT * FROM installs WHERE id=?", (str(install_id),)).fetchone()

    def rows(self) -> list:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM installs ORDER BY created DESC, rowid DESC").fetchall()

    def delete(self, install_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM installs WHERE id=?", (str(install_id),))


def _default_runtime(game_service) -> str:
    """The Settings default runner (#13) of the app's own data dir, read at each install; "" = first usable."""
    settings = getattr(game_service, "settings", None)
    return str(settings().get("default_runtime_id") or "") if callable(settings) else ""


class InstallService:
    def __init__(self, data_dir, game_service, catalog_service, *, runner=None, settings=None) -> None:
        self.data_dir = Path(data_dir).expanduser().absolute()
        self.games = game_service
        self.catalog = catalog_service
        self.runner = runner if runner is not None else installers.ProtonRunner(
            default_runtime=lambda: _default_runtime(game_service))
        self.settings = settings
        self.store = _Store(self.data_dir / "catalog" / "installs.sqlite3")
        self._reconcile()

    # ---- public API -------------------------------------------------------------------------

    def start(self, key, entry_id, *, link_url=None, mode=None, shortcut=None, update_game_id=None,
              progress=None, cancel=None) -> dict:
        key = "" if key is None else str(key)
        if len(key) > 500 or any(c in key for c in "\r\n\x00"):
            raise GameDockError("Clave de juego del catálogo no válida")
        entry_id = str(entry_id or "")
        if not entry_id:
            raise GameDockError("Falta la página del catálogo que se va a instalar")
        self.catalog.get_entry(entry_id)  # unknown pages are refused before any record exists
        if link_url is not None and (not isinstance(link_url, str) or not link_url.strip()):
            raise GameDockError("Enlace de descarga no válido")
        if update_game_id:
            if self.games.get_game(str(update_game_id))["status"] == "running":
                raise GameDockError(RUNNING_UPDATE)
        mode, shortcut = self._mode(mode), self._shortcut(shortcut)
        title, label, cover, art = self._describe(key, entry_id)
        st = {"kind": "catalog", "link_url": link_url or "", "shortcut": shortcut,
              "update_game_id": str(update_game_id or ""), "art": art}
        rec = self._new(key=key, entry_id=entry_id, title=title, label=label, cover=cover, mode=mode, st=st)
        return self._launch(rec, st, progress, cancel, new=True)

    def start_local(self, path, *, name=None, mode=None, shortcut=None, progress=None,
                    cancel=None) -> dict:
        if not isinstance(path, (str, os.PathLike)) or not str(path):
            raise GameDockError("Falta el archivo que se va a instalar")
        source = Path(path).expanduser().absolute()
        if not source.is_file():
            raise GameDockError(f"El archivo no existe: {source}")
        real = Path(os.path.realpath(source))
        kind = self._local_kind(real)
        if name is not None and (not isinstance(name, str) or any(c in name for c in "\r\n\x00")):
            raise GameDockError("Nombre no válido")
        title = (name or "").strip() or self._local_title(real, kind)
        mode, shortcut = self._mode(mode), self._shortcut(shortcut)
        st = {"kind": kind, "shortcut": shortcut, "update_game_id": "", "source_path": str(real), "art": {}}
        st[{"archive": "archive", "installer": "installer", "exe": "exe"}[kind]] = str(real)
        _, label = _clean_title(title)
        rec = self._new(key="", entry_id="", title=title[:120], label=label, cover="", mode=mode, st=st)
        return self._launch(rec, st, progress, cancel, new=True)

    def resume(self, install_id, *, choice=None, progress=None, cancel=None) -> dict:
        self._reconcile()
        rec, st = self._load(install_id)
        if rec["stage"] == "ready":
            raise GameDockError("Esta instalación ya terminó")
        if _live(rec):
            raise GameDockError("Esta instalación ya está en curso")
        if runner_mod.is_alive(st.get("installer_pid"), st.get("installer_start")):
            raise GameDockError("El instalador anterior sigue abierto; ciérralo antes de reintentar")
        if rec["waiting_for"] == "choice":
            if not choice:
                raise GameDockError("Elige el ejecutable del juego")
            offered = {c["path"] for c in rec["candidates"]}
            chosen = str(choice)
            if chosen not in offered or os.path.islink(chosen) or not os.path.isfile(chosen):
                raise GameDockError("El ejecutable elegido no es uno de los propuestos")
            st["exe"] = chosen
            rec.update(candidates=[], next_stage="registering")
        rec.update(error="", action="")
        if rec["next_stage"] not in STAGES:
            rec["next_stage"] = FIRST_STAGE[st["kind"]]
        return self._launch(rec, st, progress, cancel, new=False)

    def list(self) -> list[dict]:
        self._reconcile()
        return [json.loads(row["record"]) for row in self.store.rows()]

    def get(self, install_id) -> dict:
        self._reconcile()
        return self._load(install_id)[0]

    def dismiss(self, install_id) -> None:
        self._reconcile()
        row = self.store.load(install_id)
        if row is None:
            return
        if _live(json.loads(row["record"])):
            raise GameDockError("La instalación sigue en curso; cancélala antes de descartarla")
        self.store.delete(install_id)  # the record only: downloads, installs and prefixes stay

    # ---- records ----------------------------------------------------------------------------

    def _load(self, install_id) -> tuple[dict, dict]:
        row = self.store.load(install_id)
        if row is None:
            raise GameDockError("Instalación no encontrada")
        return json.loads(row["record"]), json.loads(row["state"])

    def _new(self, *, key, entry_id, title, label, cover, mode, st) -> dict:
        now = time.time()
        return {
            "id": uuid.uuid4().hex, "key": key, "entry_id": entry_id, "title": title or "Juego",
            "label": label, "cover_path": cover, "mode": mode, "stage": "queued", "waiting_for": "",
            "next_stage": FIRST_STAGE[st["kind"]], "progress": 0.0, "bytes_done": 0, "bytes_total": None,
            "speed": 0.0, "eta_seconds": None, "message": STAGE_LABELS["queued"], "error": "", "action": "",
            "candidates": [], "game_id": "", "job_id": "", "created": now, "updated": now,
        }

    def _launch(self, rec: dict, st: dict, progress, cancel, *, new: bool) -> dict:
        with _ACTIVE_LOCK:
            if rec["id"] in _ACTIVE:
                raise GameDockError("Esta instalación ya está en curso")
            _ACTIVE.add(rec["id"])
        try:
            if new:
                self.store.insert(rec, st)
            else:
                self.store.own(rec["id"])
            run = _Run(self, rec, st, progress, cancel)
            try:
                run.drive()
            except Exception as exc:  # the caller's progress callback raised outside a stage body
                run.progress = None  # never call it again for this record
                if rec["stage"] in WORK_STAGES:
                    run._fail(rec["stage"], f"Error inesperado: {type(exc).__name__}")
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(rec["id"])
        return dict(rec)

    def _reconcile(self) -> None:
        """Fail records left mid-stage by a process that is gone (or by a crashed driver here)."""
        me = os.getpid()
        for row in self.store.rows():
            rec = json.loads(row["record"])
            if not _live(rec):
                continue
            if row["owner_pid"] == me:
                with _ACTIVE_LOCK:
                    if rec["id"] in _ACTIVE:
                        continue
            elif row["owner_start"] and process_start(row["owner_pid"]) == row["owner_start"]:
                continue
            stage = "installing" if rec["waiting_for"] == "installer_window" else rec["stage"]
            if stage == "queued":
                stage = rec["next_stage"] if rec["next_stage"] in STAGES else "queued"
            message = f"Interrumpido: GameDock se cerró durante «{STAGE_LABELS.get(stage, stage)}»"
            rec.update(stage="failed", next_stage=stage, waiting_for="", error=message, message=message,
                       speed=0.0, eta_seconds=None, updated=time.time())
            self.store.save(rec, json.loads(row["state"]))

    # ---- settings and descriptions ----------------------------------------------------------

    def _setting(self, key: str):
        source = self.settings
        if source is None:
            values = Settings(self.data_dir).get()
        elif isinstance(source, dict):
            values = {**DEFAULTS, **source}
        else:
            values = source.get()
        return values[key]

    def _mode(self, mode) -> str:
        if mode is None:
            return "auto" if self._setting("auto_install") else "steps"
        if mode not in ("auto", "steps"):
            raise GameDockError(f"Modo de instalación no válido: {mode}")
        return mode

    def _shortcut(self, shortcut) -> bool:
        return bool(self._setting("create_shortcut")) if shortcut is None else bool(shortcut)

    def _page(self, key: str) -> dict | None:
        """The grouped catalog page when the meta child's API is available, else None."""
        if not key:
            return None
        try:
            page = self.catalog.get_game(key)
        except (NotImplementedError, GameDockError, AttributeError):
            return None
        return page if isinstance(page, dict) else None

    @staticmethod
    def _version(page: dict | None, entry_id: str) -> dict | None:
        for version in (page or {}).get("versions") or []:
            if isinstance(version, dict) and version.get("entry_id") == entry_id:
                return version
        return None

    def _describe(self, key: str, entry_id: str) -> tuple[str, str, str, dict]:
        """(title, label, cover, art) from the grouped page when available, else the legacy entry."""
        try:
            entry = self.catalog.get_entry(entry_id)
        except GameDockError:
            entry = {}
        title, label = _clean_title(entry.get("title", ""))
        cover = entry.get("cover_path", "") or ""
        art: dict = {}
        page = self._page(key)
        version = self._version(page, entry_id)
        if page and version:  # a page that does not list this entry describes another game
            title = str(page.get("title") or title)
            if version.get("label"):
                label = str(version["label"])
            cover = str(page.get("cover_path") or cover)
            art = {k: str(page.get(k) or "") for k in ("hero_path", "logo_path", "art_appid")}
        return title, label, cover, art

    def _local_kind(self, path: Path) -> str:
        low = path.name.casefold()
        if low.endswith(_LOCAL_ARCHIVES):
            return "archive"
        try:
            with open(path, "rb") as handle:
                magic = handle.read(4)
        except OSError as exc:
            raise GameDockError(f"No se pudo leer el archivo: {exc.strerror or exc}") from exc
        if low.endswith(".msi"):
            if installers.classify(path) == "msi":
                return "installer"
            raise GameDockError("El archivo .msi no es un paquete de Windows Installer válido")
        if low.endswith(".exe"):
            if magic[:2] != b"MZ":
                raise GameDockError("El archivo .exe no es un programa de Windows")
            if installers.classify(path) != "unknown" or installers._is_setup_name(path.name):
                return "installer"
            return "exe"
        if magic == b"\x7fELF" and os.access(path, os.X_OK):
            return "exe"
        raise GameDockError(
            "Tipo de archivo no reconocido: elige un archivo comprimido, un instalador o un ejecutable")

    @staticmethod
    def _local_title(path: Path, kind: str) -> str:
        stem = path.name
        for ext in sorted(_LOCAL_ARCHIVES, key=len, reverse=True):
            if stem.casefold().endswith(ext):
                stem = stem[: -len(ext)]
                break
        else:
            stem = path.stem
        if kind == "installer" and installers._is_setup_name(path.name) and path.parent.name:
            stem = path.parent.name
        return re.sub(r"[_]+", " ", stem).strip() or "Juego"

    def _root(self, install_id: str) -> Path:
        return self.data_dir / "installs" / install_id


class _Run:
    """One drive of one record: runs stages until ready, a wait, a failure or a cancel."""

    def __init__(self, svc: InstallService, rec: dict, st: dict, progress, cancel) -> None:
        self.svc, self.rec, self.st = svc, rec, st
        self.progress, self.cancel = progress, cancel
        self.root = svc._root(rec["id"])
        self._last_emit = 0.0
        self._last_save = 0.0

    # ---- bookkeeping ------------------------------------------------------------------------

    def update(self, *, force: bool = True, **changes) -> None:
        """Apply changes, persist (throttled when not forced), then report a snapshot."""
        self.rec.update(changes)
        self.rec["updated"] = time.time()
        now = time.monotonic()
        if force or now - self._last_save >= PERSIST_INTERVAL:
            self.svc.store.save(self.rec, self.st)
            self._last_save = now
        if self.progress is not None and (force or now - self._last_emit >= EMIT_INTERVAL):
            self._last_emit = now
            self.progress({**self.rec, "candidates": [dict(c) for c in self.rec["candidates"]]})

    def cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    def _fail(self, stage: str, error: str, action: str = "") -> None:
        self.update(stage="failed", next_stage=stage, waiting_for="", error=error, action=action, message="",
                    speed=0.0, eta_seconds=None)

    def _cancelled(self, stage: str) -> None:
        self.update(stage="cancelled", next_stage=stage, waiting_for="", error="", action="",
                    message="Cancelado", speed=0.0, eta_seconds=None)

    # ---- driver -----------------------------------------------------------------------------

    def _applies(self, stage: str) -> bool:
        kind = self.st["kind"]
        if stage in ("resolving", "downloading"):
            return kind == "catalog"
        if stage == "extracting":
            return kind in ("catalog", "archive")
        if stage == "installing":
            return bool(self.st.get("installer"))
        if stage == "detecting":
            return kind != "exe"
        if stage == "shortcut":
            return bool(self.st.get("shortcut"))
        return stage in ("registering", "preparing", "ready")

    def _from(self, stage: str) -> str:
        index = STAGES.index(stage)
        while not self._applies(STAGES[index]):
            index += 1
        return STAGES[index]

    def _rewind(self, stage: str) -> str:
        """A finished download is reused; a missing one is fetched again before extraction."""
        if self.st["kind"] != "catalog":
            return stage
        if stage == "downloading" and self._archive_ok():
            return "extracting"
        if stage == "extracting" and not self._archive_ok() and not self._job_tree():
            return "downloading" if self.st.get("link_url") else "resolving"
        return stage

    def drive(self) -> None:
        stage = self.rec["next_stage"]
        ran = False
        while True:
            stage = self._from(stage)
            if stage == "ready":
                self.update(stage="ready", next_stage="", waiting_for="", progress=1.0, error="", action="",
                            message=STAGE_LABELS["ready"], speed=0.0, eta_seconds=None)
                return
            stage = self._rewind(stage)
            if self.cancelled():
                self._cancelled(stage)
                return
            if self.rec["mode"] == "steps" and ran:
                self.update(stage="waiting", waiting_for="next_stage", next_stage=stage, progress=0.0,
                            message=f"Siguiente paso: {STAGE_LABELS[stage]}", speed=0.0, eta_seconds=None)
                return
            self.update(stage=stage, next_stage=stage, waiting_for="", progress=0.0, error="", action="",
                        message=STAGE_LABELS[stage], speed=0.0, eta_seconds=None)
            try:
                outcome = getattr(self, f"_stage_{stage}")()
            except Cancelled:
                self._cancelled(stage)
                return
            except GameDockError as exc:
                if self.cancelled():
                    self._cancelled(stage)
                else:
                    self._fail(stage, str(exc), getattr(exc, "action", ""))
                return
            except OSError as exc:
                self._fail(stage, f"Error de disco: {exc.strerror or exc}")
                return
            except Exception as exc:  # an unexpected bug must still leave a resumable record
                self._fail(stage, f"Error inesperado: {type(exc).__name__}")
                return
            if outcome is _STOP:
                return
            ran = True
            stage = STAGES[STAGES.index(stage) + 1]

    # ---- helpers ----------------------------------------------------------------------------

    def _job(self) -> dict | None:
        job_id = self.st.get("job_id")
        if not job_id:
            return None
        try:
            return self.svc.catalog.get_job(job_id)
        except GameDockError:
            return None

    def _archive_ok(self) -> bool:
        if self.st["kind"] == "archive":
            return Path(self.st["archive"]).is_file()
        job = self._job()
        return bool(job and job["status"] not in ("downloading", "extracting") and job["archive_path"]
                    and Path(job["archive_path"]).is_file() and not Path(job["archive_path"]).is_symlink())

    def _job_tree(self) -> str:
        job = self._job()
        if job and job["status"] in ("ready", "registered") and job["extracted_dir"] and Path(job["extracted_dir"]).is_dir():
            return job["extracted_dir"]
        return ""

    def _on_extract(self, info: dict) -> None:
        total = info.get("total") or 0
        self.update(force=False, progress=(info.get("done", 0) / total) if total else 0.0)

    def _prefix_paths(self) -> tuple[str, str]:
        if self.st.get("update_game_id"):
            old = self.svc.games.get_game(self.st["update_game_id"])
            return old["prefix_path"], old["userdata_path"]
        return str(self.root / "prefix"), str(self.root / "userdata")

    def _guard_update(self) -> dict | None:
        """The record being updated, refused while it runs: its prefix must not be shared."""
        if not self.st.get("update_game_id"):
            return None
        old = self.svc.games.get_game(self.st["update_game_id"])
        if old["status"] == "running":
            raise GameDockError(RUNNING_UPDATE)
        return old

    def _process_error(self, what: str, log: Path) -> _StageError:
        match = _SANDBOX_LINE.search(runner_mod.tail(log))
        if match:
            return _StageError(f"El sandbox de Flatpak no pudo iniciar: {match.group(0).strip()[:300]}",
                               "repair_sandbox")
        return _StageError(f"{what}; revise {log}")

    def _roots(self) -> list[str]:
        return list(self.st.get("roots") or ([self.st["tree"]] if self.st.get("tree") else []))

    # ---- stages -----------------------------------------------------------------------------

    def _stage_resolving(self):
        catalog = self.svc.catalog
        entry = catalog.get_entry(self.rec["entry_id"])
        wanted = self.st.get("link_url") or ""

        def page_urls(page: dict) -> list[str]:
            return [link["url"] for link in page["links"]
                    if isinstance(link, dict) and isinstance(link.get("url"), str)]

        if not entry["details_loaded"] or (wanted and wanted not in page_urls(entry)):
            entry = catalog.details(entry["id"], cancel=self.cancel)
        urls = page_urls(entry)
        version = self.svc._version(self.svc._page(self.rec["key"]), self.rec["entry_id"])
        if wanted:
            if wanted not in urls:
                raise GameDockError("El enlace no pertenece a los enlaces de esta página")
            if classify_link(wanted)["kind"] == "manual":
                raise GameDockError(f"{classify_link(wanted)['host']} es un enlace manual: ábrelo en el navegador")
            link = wanted
        else:
            order = ([version["recommended_link"]] if version and version.get("recommended_link") else []) + urls
            link = next((u for u in order if u in urls and classify_link(u)["kind"] != "manual"), "")
            if not link:
                raise GameDockError("Esta página solo tiene enlaces manuales: ábrelos en el navegador")
        self.st.update(link_url=link, source_url=entry["url"])
        title, label, cover, art = self.svc._describe(self.rec["key"], self.rec["entry_id"])
        self.st["art"] = art
        self.update(title=title or self.rec["title"], label=label, cover_path=cover, progress=1.0)

    def _stage_downloading(self):
        if self._archive_ok():
            return None
        rate = _Rate()
        self.update(bytes_done=0, bytes_total=None)

        def on_progress(info: dict) -> None:
            done, total = int(info.get("done") or 0), info.get("total")
            speed = rate.add(done)
            eta = int((total - done) / speed) if total and speed > 0 else None
            self.update(force=done == total and done > 0, bytes_done=done, bytes_total=total, speed=speed,
                        eta_seconds=eta, progress=(done / total) if total else 0.0)

        job = self.svc.catalog.download(self.rec["entry_id"], self.st["link_url"], progress=on_progress,
                                        cancel=self.cancel)
        self.st.update(job_id=job["id"], archive=job["archive_path"])
        self.update(job_id=job["id"])
        if job["status"] == "cancelled":
            raise Cancelled
        self.update(progress=1.0, bytes_done=job["bytes_done"], bytes_total=job["bytes_total"], speed=0.0,
                    eta_seconds=0)
        return None

    def _stage_extracting(self):
        if self.st["kind"] == "catalog":
            tree = self._job_tree()
            if not tree:
                job = self.svc.catalog.extract(self.st["job_id"], progress=self._on_extract, cancel=self.cancel)
                if job["status"] == "cancelled":
                    raise Cancelled
                tree = job["extracted_dir"]
        else:
            tree = self._extract_local()
        self.st.update(tree=tree, roots=[tree])
        self.st.pop("installer", None)
        installer = installers.find_installer(tree)
        if installer and (installers.classify(installer) != "unknown"
                          or exe_detect.pick(exe_detect.rank_executables(tree, self.rec["title"])) is None):
            self.st["installer"] = installer
        self.update(progress=1.0)
        return None

    def _extract_local(self) -> str:
        archive = Path(self.st["archive"])
        final = self.root / "extracted"
        if os.path.lexists(final):
            if self.st.get("tree") == str(final) and final.is_dir() and not final.is_symlink():
                return str(final)
            if archives.adopt_published(archive, self.root, self.cancel):
                archives.release_publication(self.root)
                return str(final)
            raise GameDockError("Ya existe una carpeta extraída que no corresponde a este archivo")
        if not archive.is_file():
            raise GameDockError(f"El archivo ya no existe: {archive}")
        self.root.mkdir(parents=True, exist_ok=True)
        tree = archives.extract_archive(archive, self.root, self._on_extract, self.cancel)
        self.st["tree"] = str(tree)
        self.svc.store.save(self.rec, self.st)  # the tree is ours before the owner record goes
        archives.release_publication(self.root)
        return str(tree)

    def _stage_installing(self):
        installer = Path(self.st["installer"])
        if installer.is_symlink() or not installer.is_file():
            raise GameDockError("El instalador ya no existe; vuelve a descargar el juego")
        target = self.root / "game"
        target.mkdir(parents=True, exist_ok=True)
        kind = installers.classify(installer)
        exe, args = installers.install_invocation(kind, installer, target)
        prefix, userdata = self._prefix_paths()
        game = {
            "id": self.rec["id"], "name": self.rec["title"], "exe": str(installer),
            "working_dir": str(installer.parent), "platform": "windows", "prefix_path": prefix,
            "userdata_path": userdata, "writable_game_dir": _inside(installer, self.svc.data_dir),
            "app_id": "", "runtime_id": "auto", "args": [], "engine": "generic",
        }
        log = self.root / "logs" / "installer.log"
        window = args is None
        since = time.time()
        if window:
            self.update(stage="waiting", waiting_for="installer_window", next_stage="installing",
                        message="Completa el instalador en su ventana")

        def started(pid: int, start: str) -> None:
            # remembered so a resume after a crash never opens a second installer on this prefix
            self.st.update(installer_pid=pid, installer_start=start)
            self.svc.store.save(self.rec, self.st)

        self._guard_update()
        code = self.svc.runner.run_windows(
            game, exe, args or [], state_dir=self.root, log_path=log, cancel=self.cancel,
            timeout=installers.WINDOW_TIMEOUT if window else installers.SETUP_TIMEOUT, on_start=started)
        self.st.pop("installer_pid", None)
        self.st.pop("installer_start", None)
        if window:
            self.update(stage="installing", waiting_for="", message=STAGE_LABELS["installing"])
        if code != 0:
            raise self._process_error(f"El instalador terminó con código {code}", log)
        roots = [str(target)] if _game_candidates([str(target)]) else []
        if not roots and window:
            roots = self._new_program_folders(prefix, since)
        if not roots:
            raise GameDockError("El instalador terminó sin instalar el juego en su carpeta")
        self.st["roots"] = roots
        self.update(progress=1.0)
        return None

    @staticmethod
    def _new_program_folders(prefix: str, since: float) -> list[str]:
        """Program folders an interactive installer created inside the prefix during its run."""
        found: list[str] = []
        for drive in (Path(prefix) / "pfx" / "drive_c", Path(prefix) / "drive_c"):
            for base in _PROGRAM_BASES:
                folder = drive / base
                if folder.is_symlink() or not folder.is_dir():
                    continue
                children = sorted(folder.iterdir())[:MAX_PROGRAM_FOLDERS]
                for child in children:
                    try:
                        fresh = child.stat().st_mtime >= since - 2
                    except OSError:
                        continue
                    if (child.is_dir() and not child.is_symlink() and fresh
                            and child.name.casefold() not in _WINE_DEFAULTS
                            and _game_candidates([str(child)])):
                        found.append(str(child))
        return found

    def _stage_detecting(self):
        candidates = _game_candidates(self._roots(), self.rec["title"])
        chosen = exe_detect.pick(candidates)
        if chosen is None:
            shown = candidates[:MAX_CHOICES]
            if not shown:
                raise GameDockError(
                    "No se encontró el ejecutable del juego: solo hay instaladores o componentes")
            self.update(stage="waiting", waiting_for="choice", next_stage="detecting", candidates=shown,
                        message="Elige el ejecutable del juego", progress=0.0)
            return _STOP
        self.st["exe"] = chosen
        self.update(progress=1.0)
        return None

    def _install_dir(self, exe: Path) -> str:
        for root in self._roots():
            base = exe_detect.effective_root(Path(root))
            if _inside(exe, base):
                return str(base)
            if _inside(exe, root):
                return str(root)
        return str(exe.parent)

    def _art(self) -> dict:
        """Artwork the catalog already cached (existing files only) for the library record."""
        values: dict = {}
        cover = self.rec.get("cover_path") or ""
        art = self.st.get("art") or {}
        for key, path in (("cover_path", cover), ("hero_path", art.get("hero_path", "")),
                          ("logo_path", art.get("logo_path", ""))):
            if path and Path(path).is_absolute() and Path(path).is_file():
                values[key] = path
        if str(art.get("art_appid") or "").isdigit():
            values["art_appid"] = str(art["art_appid"])
        return values

    def _stage_registering(self):
        games = self.svc.games
        exe = Path(self.st["exe"])
        if exe.is_symlink() or not exe.is_file():
            raise GameDockError(f"El ejecutable ya no existe: {exe}")
        owned = self.st["kind"] != "exe"
        install_dir = self._install_dir(exe) if owned else ""
        common = {
            "exe": str(exe), "working_dir": str(exe.parent), "installed_label": self.rec["label"],
            "installed_at": time.time(), "install_dir": install_dir,
            "installed_by": "gamedock" if owned else "", "source_key": self.rec["key"],
            "source_entry_id": self.rec["entry_id"], "source_url": self.st.get("source_url", ""),
            **self._art(),
        }
        update_id = self.st.get("update_game_id")
        if update_id:
            old = self._guard_update() or games.get_game(update_id)
            values: dict = dict(common, writable_game_dir=bool(owned or old["writable_game_dir"]))
            if old["exe"] != str(exe):  # never overwrite the kept root with the new one on a retry
                values["previous_install_dir"] = old.get("install_dir") or str(
                    runner_mod.install_root(Path(old["exe"])))
            game = games.update_game(update_id, values)
        else:
            game = self._existing_game(exe)
            if game is None:
                prefix, userdata = self._prefix_paths()
                game = games.add_game({"name": self.rec["title"] or "Juego", "prefix_path": prefix,
                                       "userdata_path": userdata, "writable_game_dir": owned, **common})
        self.update(game_id=game["id"], progress=1.0)
        return None

    def _existing_game(self, exe: Path) -> dict | None:
        """The record this install already added (a resumed registration adds nothing twice)."""
        games = self.svc.games
        if self.rec.get("game_id"):
            try:
                return games.get_game(self.rec["game_id"])
            except GameDockError:
                pass
        prefix, _ = self._prefix_paths()
        for game in games.list_games():
            if game["exe"] == str(exe) and game["prefix_path"] == prefix:
                return game
        return None

    def _stage_preparing(self):
        games = self.svc.games
        self._guard_update()
        game = games.get_game(self.rec["game_id"])
        if game["platform"] == "windows":
            self._run_redists(game)
        result = games.prepare_game(game["id"])
        failed = [c for c in result.get("checks", []) if not c.get("passed")]
        if failed or result.get("status") == "failed":
            first = failed[0] if failed else {}
            raise _StageError(str(first.get("detail") or result.get("message") or "La preparación falló"),
                              str(first.get("action") or ""))
        self.update(progress=1.0)
        return None

    def _run_redists(self, game: dict) -> None:
        exe = Path(game["exe"])
        base = Path(game["install_dir"]) if game.get("install_dir") else runner_mod.install_root(exe)
        known = runner_mod.find_redist(runner_mod.install_root(exe))  # prepare_game installs that one
        items = [r for r in installers.find_redistributables(base) if not known or r["path"] != str(known)]
        for index, item in enumerate(items, 1):
            if self.cancelled():
                raise Cancelled
            self.update(message=f"Instalando {item['label']}", progress=(index - 1) / len(items))
            log = self.root / "logs" / f"redist-{index}.log"
            code = self.svc.runner.run_windows(game, item["path"], item["args"], state_dir=self.root,
                                               log_path=log, cancel=self.cancel,
                                               timeout=installers.REDIST_TIMEOUT)
            ok = runner_mod.classify_redist_exit(code) != "failed" if item["kind"] == "vcredist" else code == 0
            if not ok:
                raise self._process_error(f"{item['label']} falló con código {code}", log)

    def _stage_shortcut(self):
        self.svc.games.create_desktop(self.rec["game_id"])
        self.update(progress=1.0)
        return None
