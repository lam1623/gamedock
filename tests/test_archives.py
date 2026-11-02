"""Archive preflight, safe extraction, executable discovery and explicit library registration."""

from __future__ import annotations

import hashlib
import io
import os
import tarfile
import threading
import time
import uuid
import warnings
import zipfile

import libarchive
import pytest

from gamedock import archives
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError
from gamedock.service import GameService

EXE = b"MZ" + b"\x90" * 64
ELF = b"\x7fELF" + b"\x00" * 64


def make_zip(entries: dict[str, bytes | tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, value in entries.items():
            data, mode = value if isinstance(value, tuple) else (value, 0o644)
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = mode << 16
            zf.writestr(info, data)
    return buffer.getvalue()


def good_zip() -> bytes:
    return make_zip(
        {
            "Game/Game.exe": EXE,
            "Game/Setup.exe": EXE,
            "Game/unins000.exe": EXE,
            "Game/_CommonRedist/vcredist_x64.exe": EXE,
            "Game/bin/native-run": (ELF, 0o755),
            "Game/bin/not-executable": (ELF, 0o644),
            "Game/fake.exe": b"<html>not a program</html>",
            "Game/data/pak0.bin": os.urandom(5000),
            "Game/readme.txt": b"hello",
        }
    )


@pytest.fixture
def svc(tmp_path):
    return CatalogService(tmp_path / "data")


def make_job(svc, data: bytes, name: str = "game.zip", status: str = "downloaded", title: str = "Test Game Free Download"):
    job_id = uuid.uuid4().hex
    job_dir = svc.root / "jobs" / job_id
    job_dir.mkdir(parents=True, mode=0o700)
    archive = job_dir / name
    archive.write_bytes(data)
    now = time.time()
    with svc.store.write() as conn:
        conn.execute(
            "INSERT INTO jobs (id, entry_id, title, source_url, mirror_url, status, bytes_done, bytes_total,"
            " archive_path, sha256, owner_pid, owner_start, created, updated)"
            " VALUES (?, 'e', ?, 'u', 'm', ?, ?, ?, ?, ?, 0, '', ?, ?)",
            (job_id, title, status, len(data), len(data), str(archive), hashlib.sha256(data).hexdigest(), now, now),
        )
    return job_id, job_dir, archive


def leftovers(job_dir):
    return [p.name for p in job_dir.iterdir() if p.name.startswith(".staging-") or p.name == "extracted"]


def test_extract_zip_publishes_atomically_keeps_archive_and_finds_real_executables(svc):
    data = good_zip()
    job_id, job_dir, archive = make_job(svc, data)
    events = []
    job = svc.extract(job_id, progress=events.append)
    root = job_dir / "extracted"
    assert job["status"] == "ready" and job["error"] == "" and job["extracted_dir"] == str(root)
    assert archive.read_bytes() == data and job["archive_path"] == str(archive)
    assert (root / "Game/readme.txt").read_bytes() == b"hello"
    assert (root / "Game/data/pak0.bin").stat().st_size == 5000
    assert oct(root.stat().st_mode & 0o777) == "0o700" and leftovers(job_dir) == ["extracted"]
    assert os.access(root / "Game/bin/native-run", os.X_OK) and not os.access(root / "Game/bin/not-executable", os.X_OK)
    names = [os.path.relpath(p, root) for p in job["executables"]]
    assert names == ["Game/Game.exe", "Game/bin/native-run", "Game/Setup.exe"]  # setup last, helpers and fakes out
    assert events and all(e["phase"] == "extract" for e in events) and events[-1]["done"] == events[-1]["total"] == 9
    assert svc.get_job(job_id) == job
    again = svc.extract(job_id)  # idempotent, nothing is re-extracted
    assert again == job


def test_is_installer_flags_setup_but_not_the_game():
    assert archives.is_installer("/x/Setup.exe") and archives.is_installer("/x/install_game.exe")
    assert archives.is_installer("/x/Game-Installer.exe")
    assert not archives.is_installer("/x/Game.exe") and not archives.is_installer("/x/bin/native-run")


def test_extract_7z_and_iso_with_libarchive(svc, tmp_path):
    for fmt, name in (("7zip", "g.7z"), ("iso9660", "g.iso")):
        out = tmp_path / name
        with libarchive.file_writer(str(out), fmt) as writer:
            writer.add_file_from_memory("Game/Game.exe", len(EXE), EXE)
            writer.add_file_from_memory("Game/data.bin", 4, b"data")
        job_id, job_dir, _ = make_job(svc, out.read_bytes(), name)
        job = svc.extract(job_id)
        assert job["status"] == "ready", name
        assert [os.path.relpath(p, job["extracted_dir"]).lower() for p in job["executables"]] == ["game/game.exe"]


def hostile_zips():
    return {
        "dotdot": make_zip({"../evil.txt": b"x"}),
        "nested-dotdot": make_zip({"a/../../evil.txt": b"x"}),
        "absolute": make_zip({"/abs/evil.txt": b"x"}),
        "drive-slash": make_zip({"C:/Windows/evil.exe": EXE}),
        "drive-only": make_zip({"c:evil.exe": EXE}),
        "backslash": make_zip({"..\\evil.txt": b"x"}),
        "duplicate": _dup_zip(),
        "case-duplicate": make_zip({"A.txt": b"1", "a.txt": b"2"}),
        "symlink": _zip_symlink(),
    }


def _dup_zip():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("same.txt", b"1")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            zf.writestr("same.txt", b"2")
    return buffer.getvalue()


def _zip_symlink() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc")
        zf.writestr("link/evil.txt", b"x")
    return buffer.getvalue()


def _tar(kind: int) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tf:
        ok = tarfile.TarInfo("ok.txt")
        ok.size = 2
        tf.addfile(ok, io.BytesIO(b"ok"))
        info = tarfile.TarInfo("bad")
        info.type = kind
        info.linkname = "/etc/passwd"
        info.devmajor, info.devminor = 1, 3
        tf.addfile(info)
    return buffer.getvalue()


HOSTILE = {**hostile_zips(), "tar-hardlink": _tar(tarfile.LNKTYPE), "tar-symlink": _tar(tarfile.SYMTYPE),
           "tar-chardev": _tar(tarfile.CHRTYPE), "tar-fifo": _tar(tarfile.FIFOTYPE)}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_hostile_archives_fail_visibly_and_write_nothing(svc, tmp_path, name):
    job_id, job_dir, archive = make_job(svc, HOSTILE[name], "h.tar" if name.startswith("tar-") else "h.zip")
    before = sorted(p.name for p in svc.root.rglob("*"))
    with pytest.raises(GameDockError):
        svc.extract(job_id)
    job = svc.get_job(job_id)
    assert job["status"] == "failed" and job["error"] and job["executables"] == [] and job["extracted_dir"] == ""
    assert leftovers(job_dir) == [] and archive.exists()
    assert sorted(p.name for p in svc.root.rglob("*")) == before  # not even a partial file inside the job
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path / "data" / "evil.txt").exists()
    assert not os.path.exists("/abs/evil.txt")


def test_zip_backslash_separator_is_normalised_by_libarchive_and_stays_inside(svc):
    job_id, job_dir, _ = make_job(svc, make_zip({"a\\b.txt": b"x"}))
    job = svc.extract(job_id)
    assert (job_dir / "extracted" / "a" / "b.txt").read_bytes() == b"x" and job["status"] == "ready"


def test_not_enough_space_is_a_preflight_failure(svc, monkeypatch):
    from types import SimpleNamespace

    job_id, job_dir, _ = make_job(svc, make_zip({"big.bin": b"\0" * 20_000_000}))
    monkeypatch.setattr(archives, "MIN_FREE_MARGIN", 0)
    monkeypatch.setattr(archives.shutil, "disk_usage", lambda p: SimpleNamespace(total=1, used=1, free=5_000_000))
    with pytest.raises(GameDockError, match="espacio"):
        svc.extract(job_id)
    assert svc.get_job(job_id)["status"] == "failed" and leftovers(job_dir) == []


def test_entry_count_limit(svc, monkeypatch):
    monkeypatch.setattr(archives, "MAX_ENTRIES", 3)
    job_id, job_dir, _ = make_job(svc, make_zip({f"f{i}.txt": b"x" for i in range(5)}))
    with pytest.raises(GameDockError, match="entradas"):
        svc.extract(job_id)
    assert leftovers(job_dir) == []


def test_encrypted_zip_fails_without_asking_for_a_password(svc, tmp_path):
    out = tmp_path / "enc.zip"
    with libarchive.file_writer(str(out), "zip", options="zip:encryption=aes256", passphrase="secret") as writer:
        writer.add_file_from_memory("Game/Game.exe", len(EXE), EXE)
    job_id, job_dir, _ = make_job(svc, out.read_bytes())
    with pytest.raises(GameDockError, match="cifrad|contraseña"):
        svc.extract(job_id)
    assert svc.get_job(job_id)["status"] == "failed" and leftovers(job_dir) == []


@pytest.mark.parametrize(
    ("name", "data", "match"),
    [
        ("html.zip", b"<!DOCTYPE html><html>wait 30s</html>", "archivo"),
        ("game.part1.rar", b"Rar!\x1a\x07\x00", "partes"),
        ("game.7z.001", b"7z\xbc\xaf\x27\x1c", "partes"),
    ],
)
def test_not_an_archive_or_multipart_fails(svc, name, data, match):
    job_id, job_dir, _ = make_job(svc, data, name)
    with pytest.raises(GameDockError, match=match):
        svc.extract(job_id)
    assert svc.get_job(job_id)["status"] == "failed" and leftovers(job_dir) == []


def test_cancel_during_extraction_cleans_staging_and_keeps_archive(svc):
    job_id, job_dir, archive = make_job(svc, good_zip())
    cancel = threading.Event()
    job = svc.extract(job_id, progress=lambda e: cancel.set() if e["done"] >= 1 else None, cancel=cancel)
    assert job["status"] == "cancelled" and archive.exists() and leftovers(job_dir) == []
    assert svc.extract(job_id)["status"] == "ready"  # an explicit retry works from the kept archive


def test_never_clobbers_an_existing_extracted_dir_or_follows_archive_symlinks(svc, tmp_path):
    job_id, job_dir, _ = make_job(svc, good_zip())
    (job_dir / "extracted").mkdir()
    (job_dir / "extracted" / "mine.txt").write_text("keep")
    with pytest.raises(GameDockError, match="existe"):
        svc.extract(job_id)
    assert (job_dir / "extracted" / "mine.txt").read_text() == "keep"
    other_id, other_dir, archive = make_job(svc, good_zip())
    outside = tmp_path / "outside.zip"
    outside.write_bytes(good_zip())
    archive.unlink()
    archive.symlink_to(outside)
    with pytest.raises(GameDockError):
        svc.extract(other_id)
    with svc.store.write() as conn:
        conn.execute("UPDATE jobs SET archive_path=? WHERE id=?", (str(outside), other_id))
    with pytest.raises(GameDockError):
        svc.extract(other_id)
    assert not (other_dir / "extracted").exists()


def test_extract_requires_a_downloaded_archive(svc):
    job_id, _, _ = make_job(svc, b"", "x.zip", status="downloading")
    with pytest.raises(GameDockError):
        svc.extract(job_id)
    with pytest.raises(GameDockError):
        svc.extract("missing")


@pytest.fixture
def ready(svc):
    job_id, job_dir, _ = make_job(svc, good_zip())
    return svc.extract(job_id)


@pytest.fixture
def library(tmp_path):
    return GameService(tmp_path / "data")


def exe_of(job, name):
    return next(p for p in job["executables"] if p.endswith(name))


def test_register_adds_the_game_once_and_is_idempotent(svc, library, ready):
    exe = exe_of(ready, "Game/Game.exe")
    game = svc.register(ready["id"], exe, library)
    assert game["exe"] == exe and game["name"] == "Test Game" and game["platform"] == "windows"
    assert library.get_game(game["id"]) == game and len(library.list_games()) == 1
    assert game["status"] == "new"  # registered, not prepared, not launched
    job = svc.get_job(ready["id"])
    assert job["status"] == "registered" and job["game_id"] == game["id"]
    assert svc.register(ready["id"], exe, library)["id"] == game["id"]
    assert len(library.list_games()) == 1
    library.remove_game(game["id"])  # the user removed the registration: register again is allowed
    again = svc.register(ready["id"], exe, library)
    assert again["id"] != game["id"] and len(library.list_games()) == 1
    assert svc.get_job(ready["id"])["game_id"] == again["id"]
    native = svc.register(ready["id"], exe_of(ready, "native-run"), library)
    assert native["platform"] == "linux" and len(library.list_games()) == 2


def test_register_marks_setup_as_installer_not_as_a_ready_game(svc, library, ready):
    game = svc.register(ready["id"], exe_of(ready, "Setup.exe"), library)
    assert game["name"] == "Test Game (instalador)" and game["status"] == "new"


def test_register_rejects_anything_that_is_not_a_discovered_job_executable(svc, library, ready, tmp_path):
    root = ready["extracted_dir"]
    outside = tmp_path / "evil.exe"
    outside.write_bytes(EXE)
    for bad in (
        str(outside),
        os.path.join(root, "Game", "unins000.exe"),  # a real file, but not a candidate
        os.path.join(root, "Game", "..", "..", "..", "evil.exe"),
        os.path.join(root, "Game", "readme.txt"),
        "",
    ):
        with pytest.raises(GameDockError):
            svc.register(ready["id"], bad, library)
    exe = exe_of(ready, "Game/Game.exe")
    os.unlink(exe)
    os.symlink(outside, exe)  # swapped after extraction
    with pytest.raises(GameDockError):
        svc.register(ready["id"], exe, library)
    assert library.list_games() == [] and svc.get_job(ready["id"])["status"] == "ready"


def test_register_needs_an_extracted_job(svc, library):
    job_id, _, _ = make_job(svc, good_zip())
    with pytest.raises(GameDockError):
        svc.register(job_id, "/x/Game.exe", library)


def test_library_failure_leaves_job_unregistered(svc, ready):
    class Broken:
        def add_game(self, values):
            raise GameDockError("rechazado")

        def get_game(self, game_id):
            raise GameDockError("no existe")

    with pytest.raises(GameDockError, match="rechazado"):
        svc.register(ready["id"], exe_of(ready, "Game/Game.exe"), Broken())
    job = svc.get_job(ready["id"])
    assert job["status"] == "ready" and job["game_id"] == ""


def test_restart_fails_an_abandoned_extraction_and_removes_its_staging(svc):
    job_id, job_dir, _ = make_job(svc, good_zip(), status="extracting")
    staging = job_dir / ".staging-abcd"
    staging.mkdir()
    (staging / "half.bin").write_bytes(b"half")
    restarted = CatalogService(svc.data_dir)
    job = restarted.get_job(job_id)
    assert job["status"] == "failed" and "interrump" in job["error"].lower() and not staging.exists()
    assert restarted.extract(job_id)["status"] == "ready"  # the archive was kept: retry works
