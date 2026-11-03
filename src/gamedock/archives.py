"""Validated archive extraction with libarchive-c. No shell commands, no Qt imports.

Two passes: a header-only preflight (paths, types, sizes, free space), then extraction into a new
private staging directory that is published with a rename. Nothing is ever written outside the
staging directory, nothing is overwritten, and symlinks, hardlinks and devices are refused.

Before the rename, a small owner record naming the staging directory's inode and the archive is
made durable in the job directory. If the process dies after the rename but before the job is
marked ready, a later retry adopts ``extracted/`` only when it is that very inode and still
matches the archive's headers; any other existing directory is refused and left untouched.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

import libarchive
from libarchive.exception import ArchiveError

from .downloads import Cancelled
from .errors import GameDockError

MAX_ENTRIES = 200_000
MAX_DEPTH = 64
MAX_PATH = 4000
MIN_FREE_MARGIN = 64 * 1024 * 1024
BLOCK = 1024 * 1024
MAX_EXECUTABLES = 100
OWNER_RECORD = ".extract-owner.json"  # never an archive name: downloads.safe_name strips dots

_MULTIPART = re.compile(r"(\.part\d+\.rar|\.r\d{2}|\.z\d{2}|\.(7z|zip|rar)\.\d{3}|\.\d{3})$", re.IGNORECASE)
_DRIVE = re.compile(r"^[A-Za-z]:")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_HELPER_NAME = re.compile(
    r"^(unins\d*|uninstall.*|vc_?redist.*|dxsetup|dxwebsetup|dotnet.*|oalinst|physx.*|ue4prereq.*"
    r"|unitycrashhandler.*|crashreport.*|crashpad.*|notification_helper|dxwebsetup)\.exe$",
    re.IGNORECASE,
)
_HELPER_DIR = re.compile(r"redist|directx|dotnet|prereq|__installer", re.IGNORECASE)
_SHARED_LIB = re.compile(r"\.so(\.\d+)*$")


@dataclass(frozen=True)
class Member:
    parts: tuple[str, ...]
    is_dir: bool
    size: int
    executable: bool


def _member_path(raw: str | None) -> tuple[str, ...]:
    """Validated path components; () for the archive root ('.'). Raises on anything unsafe."""
    if not raw or _CONTROL.search(raw):
        raise GameDockError("El archivo contiene un nombre vacío o con caracteres de control")
    if "\\" in raw:
        raise GameDockError(f"Ruta con barra invertida rechazada: {raw[:80]!r}")
    if raw.startswith("/") or _DRIVE.match(raw):
        raise GameDockError(f"Ruta absoluta o de unidad rechazada: {raw[:80]!r}")
    parts = tuple(p for p in raw.split("/") if p not in ("", "."))
    if any(p == ".." for p in parts) or any(_DRIVE.match(p) for p in parts[:1]):
        raise GameDockError(f"Ruta con '..' rechazada: {raw[:80]!r}")
    if len(parts) > MAX_DEPTH or len(raw) > MAX_PATH or any(len(p) > 255 for p in parts):
        raise GameDockError(f"Ruta demasiado larga rechazada: {raw[:80]!r}")
    return parts


def _kind(entry) -> str:
    if entry.issym:
        return "enlace simbólico"
    if entry.islnk:
        return "enlace duro"
    if entry.isdev or entry.isfifo or entry.issock:
        return "dispositivo"
    if entry.isdir:
        return "dir"
    if entry.isreg:
        return "file"
    return "tipo desconocido"


def _libarchive_error(exc: ArchiveError) -> GameDockError:
    text = str(exc)
    if re.search(r"passphrase|encrypt|password", text, re.IGNORECASE):
        return GameDockError("El archivo está cifrado o requiere contraseña; GameDock no pide credenciales")
    return GameDockError(f"No es un archivo comprimido válido o no está soportado: {text.split(' (')[0]}")


def _members(archive: Path, cancel) -> list[Member]:
    members: list[Member] = []
    seen: dict[tuple[str, ...], bool] = {}
    try:
        with libarchive.file_reader(str(archive)) as reader:
            for entry in reader:
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                if len(members) >= MAX_ENTRIES:
                    raise GameDockError(f"Demasiadas entradas (máximo {MAX_ENTRIES})")
                kind = _kind(entry)
                if kind not in ("dir", "file"):
                    raise GameDockError(f"Entrada no permitida ({kind}): {str(entry.pathname)[:80]!r}")
                parts = _member_path(entry.pathname)
                if not parts:
                    continue
                folded = tuple(p.casefold() for p in parts)
                is_dir = kind == "dir"
                if folded in seen and not (seen[folded] and is_dir):
                    raise GameDockError(f"Entrada duplicada en el archivo: {'/'.join(parts)[:80]!r}")
                seen[folded] = is_dir
                size = 0 if is_dir else int(entry.size or 0)
                members.append(Member(parts, is_dir, size, bool(entry.mode & 0o111)))
    except ArchiveError as exc:
        raise _libarchive_error(exc) from exc
    return members


def _check_space(directory: Path, needed: int) -> None:
    free = shutil.disk_usage(directory).free
    if needed + MIN_FREE_MARGIN > free:
        raise GameDockError(
            f"No hay espacio suficiente: se necesitan {needed // 2**20} MiB y quedan {free // 2**20} MiB libres"
        )


def _write(archive: Path, staging: Path, members: list[Member], progress, cancel) -> None:
    index = 0
    total = len(members)
    try:
        with libarchive.file_reader(str(archive)) as reader:
            for entry in reader:
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                parts = _member_path(entry.pathname)
                if not parts:
                    continue
                member = members[index]
                if member.parts != parts:
                    raise GameDockError("El archivo cambió entre la revisión y la extracción")
                target = staging.joinpath(*parts)
                if member.is_dir:
                    target.mkdir(mode=0o755, parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o755 if member.executable else 0o644)
                    written = 0
                    with os.fdopen(fd, "wb") as out:
                        for block in entry.get_blocks(BLOCK):
                            if cancel is not None and cancel.is_set():
                                raise Cancelled
                            written += len(block)
                            if written > member.size:
                                raise GameDockError("El contenido supera el tamaño declarado en el archivo")
                            out.write(block)
                    if written != member.size:
                        raise GameDockError("El archivo está truncado o dañado")
                index += 1
                if progress:
                    progress({"phase": "extract", "done": index, "total": total, "message": "/".join(parts)[:80]})
    except ArchiveError as exc:
        raise _libarchive_error(exc) from exc
    except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
        raise GameDockError(f"Entradas en conflicto en el archivo: {exc.filename!r}") from exc
    if index != total:
        raise GameDockError("El archivo cambió entre la revisión y la extracción")


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _owner_fields(job_dir: Path, archive: Path, tree: os.stat_result) -> dict:
    held = os.stat(archive)
    return {
        "job": job_dir.name, "archive": archive.name, "archive_size": held.st_size,
        "archive_mtime_ns": held.st_mtime_ns, "dev": tree.st_dev, "ino": tree.st_ino,
    }


def _record_owner(job_dir: Path, archive: Path, staging: Path) -> None:
    """Durably name the staging tree (by inode) as this job's extraction before publishing it."""
    body = json.dumps(_owner_fields(job_dir, archive, os.lstat(staging))).encode()
    temp = job_dir / f"{OWNER_RECORD}.{secrets.token_hex(4)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, job_dir / OWNER_RECORD)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    _fsync_dir(job_dir)


def release_publication(job_dir: Path) -> None:
    """The job's ready state is committed: the owner record is no longer needed."""
    (Path(job_dir) / OWNER_RECORD).unlink(missing_ok=True)


def adopt_published(archive: Path, job_dir: Path, cancel=None) -> Path | None:
    """Return job_dir/extracted when it is provably the tree this job published, else None.

    Proof: the durable owner record names this job, this archive (size and mtime) and the inode of
    the staging directory that was renamed into place; the tree is still a real directory with that
    inode and every archive member is present with its declared type and size, without symlinks.
    Runs in the caller's worker thread; the member pass reads archive headers only.
    """
    archive, job_dir = Path(archive), Path(job_dir)
    final = job_dir / "extracted"
    record_path = job_dir / OWNER_RECORD
    try:
        tree = os.lstat(final)
        if not stat.S_ISDIR(tree.st_mode) or os.path.islink(record_path):
            return None
        record = json.loads(record_path.read_bytes())
    except (OSError, ValueError):
        return None
    if record != _owner_fields(job_dir, archive, tree):
        return None
    root = os.path.realpath(final)
    for member in _members(archive, cancel):
        path = final.joinpath(*member.parts)
        try:
            held = os.lstat(path)
        except OSError:
            return None
        if os.path.realpath(path) != os.path.join(root, *member.parts):
            return None  # a component was swapped for a symlink
        if member.is_dir:
            if not stat.S_ISDIR(held.st_mode):
                return None
        elif not stat.S_ISREG(held.st_mode) or held.st_size != member.size:
            return None
    return final


def extract_archive(archive: Path, job_dir: Path, progress=None, cancel=None) -> Path:
    """Extract into job_dir/extracted via a private staging directory; return the final path."""
    archive, job_dir = Path(archive), Path(job_dir)
    if _MULTIPART.search(archive.name):
        raise GameDockError("Los archivos en varias partes no están soportados: junta las partes antes")
    final = job_dir / "extracted"
    if os.path.lexists(final):
        raise GameDockError("Ya existe una carpeta extraída para esta descarga; no se sobrescribe")
    members = _members(archive, cancel)
    if not members:
        raise GameDockError("El archivo está vacío")
    _check_space(job_dir, sum(m.size for m in members))
    staging = job_dir / f".staging-{secrets.token_hex(4)}"
    os.mkdir(staging, 0o700)
    try:
        _write(archive, staging, members, progress, cancel)
        if os.path.lexists(final):
            raise GameDockError("Ya existe una carpeta extraída para esta descarga; no se sobrescribe")
        _record_owner(job_dir, archive, staging)
        os.rename(staging, final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        release_publication(job_dir)
        raise
    _fsync_dir(job_dir)  # the rename itself is durable before the caller commits ready
    return final


def is_installer(path: str) -> bool:
    """True for setup/installer executables: a candidate, never a verified game."""
    stem = Path(path).stem.casefold()
    return (
        stem.startswith(("setup", "install"))
        or stem.endswith(("setup", "installer"))
        or bool(re.search(r"[-_ .](setup|installer)", stem))
    )


def _magic(path: Path, size: int) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(size)


def find_executables(root: Path) -> list[str]:
    """Real .exe (MZ header) and native ELF candidates under root, helpers excluded, setup last."""
    root = Path(root)
    found: list[Path] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _HELPER_DIR.search(d))
        for name in sorted(files):
            path = Path(current) / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if name.lower().endswith(".exe"):
                    ok = not _HELPER_NAME.match(name) and _magic(path, 2) == b"MZ"
                else:
                    ok = bool(path.stat().st_mode & 0o111) and not _SHARED_LIB.search(name) and _magic(path, 4) == b"\x7fELF"
            except OSError:
                continue
            if ok:
                found.append(path)
    found.sort(key=lambda p: (is_installer(str(p)), len(p.relative_to(root).parts), str(p).casefold()))
    return [str(p) for p in found[:MAX_EXECUTABLES]]
