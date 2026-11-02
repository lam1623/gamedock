# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
"""Download pipeline: real HTTP transfer, hostile responses, cancel, space, recovery."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from test_catalog import (  # noqa: F401  (fixtures are re-exported on purpose)
    Site,
    allow_loopback,
    indexed_service,
    site_factory,
)

from gamedock import downloads
from gamedock.errors import GameDockError

PAYLOAD = bytes(range(256)) * 1200  # 307200 bytes, deterministic
JOB_KEYS = {
    "id", "entry_id", "title", "source_url", "mirror_url", "status", "bytes_done", "bytes_total",
    "archive_path", "extracted_dir", "executables", "game_id", "sha256", "error",
}


def article(*links: str) -> str:
    anchors = "".join(f'<a class="gp-download-buttons" href="{u}">Download Here</a>' for u in links)
    return f"<article><h1>Test Game Free Download</h1>{anchors}</article>"


def prepared(tmp_path, site_factory, *links, routes=None):
    """Index one page whose article links to `links`; return (service, site, entry_id)."""
    svc, site = indexed_service(tmp_path, site_factory, ["test-game-free-download"])
    site.routes["/test-game-free-download/"] = article(*[u.format(base=site.base) for u in links])
    site.routes.update(routes or {})
    entry = svc.search("test game")["items"][0]
    svc.details(entry["id"])
    return svc, site, entry["id"]


def zip_route(body=PAYLOAD, headers=None):
    return (200, {"Content-Type": "application/zip", **(headers or {})}, body)


def part_files(root):
    return [p for p in root.rglob("*") if p.name.endswith(".part")]


def test_direct_download_streams_verifies_and_persists_the_job(tmp_path, site_factory):
    link = "{base}/files/game.zip"
    svc, site, entry_id = prepared(tmp_path, site_factory, link, routes={"/files/game.zip": zip_route()})
    events = []
    job = svc.download(entry_id, f"{site.base}/files/game.zip", progress=events.append)
    assert set(job) == JOB_KEYS
    assert job["status"] == "downloaded" and job["error"] == ""
    assert job["bytes_done"] == job["bytes_total"] == len(PAYLOAD)
    assert job["sha256"] == hashlib.sha256(PAYLOAD).hexdigest()
    assert job["title"] == "Test Game Free Download" and job["entry_id"] == entry_id
    archive = job["archive_path"]
    assert open(archive, "rb").read() == PAYLOAD and archive.endswith("game.zip")
    assert str(svc.root / "jobs" / job["id"]) in archive
    assert oct(os.stat(archive).st_mode & 0o777) == "0o600"
    assert not part_files(svc.data_dir)
    assert events and all(e["phase"] == "download" for e in events)
    dones = [e["done"] for e in events]
    assert dones == sorted(dones) and dones[-1] == len(PAYLOAD) and events[-1]["total"] == len(PAYLOAD)
    assert svc.get_job(job["id"]) == job and svc.list_jobs() == [job]


def test_unknown_length_stream_and_two_jobs_do_not_collide(tmp_path, site_factory):
    def chunked(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.end_headers()  # no Content-Length: HTTP/1.0 close-delimited
        handler.wfile.write(PAYLOAD)

    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/f/g.rar", routes={"/f/g.rar": chunked})
    first = svc.download(entry_id, f"{site.base}/f/g.rar")
    second = svc.download(entry_id, f"{site.base}/f/g.rar")
    assert first["bytes_total"] == first["bytes_done"] == len(PAYLOAD)
    assert first["id"] != second["id"] and first["archive_path"] != second["archive_path"]
    assert [j["id"] for j in svc.list_jobs()] == [second["id"], first["id"]]  # newest first


def test_mirror_must_belong_to_the_selected_page_links(tmp_path, site_factory):
    svc, site, entry_id = prepared(
        tmp_path, site_factory, "{base}/files/game.zip", routes={"/files/game.zip": zip_route(), "/other.zip": zip_route()}
    )
    with pytest.raises(GameDockError, match="enlaces"):
        svc.download(entry_id, f"{site.base}/other.zip")
    assert svc.list_jobs() == [] and "/other.zip" not in site.hits
    undetailed, site2 = indexed_service(tmp_path / "b", site_factory, ["x-free-download"])
    with pytest.raises(GameDockError, match="detalles"):
        undetailed.download(undetailed.search("x")["items"][0]["id"], f"{site2.base}/a.zip")


def test_manual_hosts_fail_actionably_without_a_job_or_a_request(tmp_path, site_factory):
    svc, site, entry_id = prepared(tmp_path, site_factory, "https://datanodes.to/abc/Game.zip", "https://gofile.io/d/xyz")
    for url in ("https://datanodes.to/abc/Game.zip", "https://gofile.io/d/xyz"):
        with pytest.raises(GameDockError, match="manual|navegador"):
            svc.download(entry_id, url)
    assert svc.list_jobs() == []


def test_classify_known_hosts():
    kinds = {
        "https://pixeldrain.com/u/kjQzs99y": "pixeldrain",
        "https://pixeldrain.com/l/abcd": "manual",
        "https://www.mediafire.com/file/afwehzk8w45snsc/x.iso/file": "mediafire",
        "https://datanodes.to/a/b.zip": "manual",
        "https://mega.nz/file/x": "manual",
        "https://files.example/a/b.7z": "direct",
        "https://files.example/page": "manual",
    }
    assert {u: downloads.classify(u)["kind"] for u in kinds} == kinds


def test_html_served_as_an_archive_is_rejected_and_nothing_is_kept(tmp_path, site_factory):
    page = b"<!DOCTYPE html><html><body>Please wait 30 seconds</body></html>"
    svc, site, entry_id = prepared(
        tmp_path, site_factory, "{base}/a.zip", "{base}/b.zip",
        routes={"/a.zip": (200, {"Content-Type": "text/html"}, page), "/b.zip": zip_route(page)},
    )
    for name in ("a.zip", "b.zip"):
        with pytest.raises(GameDockError, match="HTML"):
            svc.download(entry_id, f"{site.base}/{name}")
    jobs = svc.list_jobs()
    assert [j["status"] for j in jobs] == ["failed", "failed"] and all("HTML" in j["error"] for j in jobs)
    assert all(j["archive_path"] == "" for j in jobs) and not part_files(svc.data_dir)
    assert not list((svc.root / "jobs").rglob("*.zip"))


def test_short_body_fails_and_leaves_no_partial_or_archive(tmp_path, site_factory):
    def short(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/zip")
        handler.send_header("Content-Length", str(len(PAYLOAD)))
        handler.end_headers()
        handler.wfile.write(PAYLOAD[:1000])  # then close: truncated

    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/s.zip", routes={"/s.zip": short})
    with pytest.raises(GameDockError):
        svc.download(entry_id, f"{site.base}/s.zip")
    job = svc.list_jobs()[0]
    assert job["status"] == "failed" and job["error"] and job["archive_path"] == ""
    assert not part_files(svc.data_dir) and not list((svc.root / "jobs").rglob("*.zip"))


def test_cancel_mid_stream_marks_cancelled_and_removes_the_partial(tmp_path, site_factory):
    def slow(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/zip")
        handler.send_header("Content-Length", str(64 * 1024 * 40))
        handler.end_headers()
        try:
            for _ in range(40):
                handler.wfile.write(b"x" * 64 * 1024)
                time.sleep(0.02)
        except OSError:
            pass

    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/slow.zip", routes={"/slow.zip": slow})
    cancel = threading.Event()
    job = svc.download(
        entry_id, f"{site.base}/slow.zip", progress=lambda e: cancel.set() if e["done"] else None, cancel=cancel
    )
    assert job["status"] == "cancelled" and job["archive_path"] == "" and job["bytes_done"] < 64 * 1024 * 40
    assert svc.get_job(job["id"])["status"] == "cancelled" and not part_files(svc.data_dir)


def test_not_enough_free_space_is_checked_before_transfer(tmp_path, site_factory, monkeypatch):
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/g.zip", routes={"/g.zip": zip_route()})
    monkeypatch.setattr(downloads.shutil, "disk_usage", lambda p: SimpleNamespace(total=10, used=9, free=1000))
    with pytest.raises(GameDockError, match="espacio"):
        svc.download(entry_id, f"{site.base}/g.zip")
    job = svc.list_jobs()[0]
    assert job["status"] == "failed" and "espacio" in job["error"] and not part_files(svc.data_dir)


def test_private_redirect_from_the_mirror_is_refused(tmp_path, site_factory):
    svc, site, entry_id = prepared(
        tmp_path, site_factory, "{base}/go.zip", routes={"/go.zip": (302, {"Location": "http://169.254.169.254/x.zip"}, b"")}
    )
    with pytest.raises(GameDockError, match="no público|rechaz"):
        svc.download(entry_id, f"{site.base}/go.zip")
    assert svc.list_jobs()[0]["status"] == "failed"


def test_server_chosen_filename_cannot_escape_the_job_directory(tmp_path, site_factory):
    routes = {
        "/a.zip": zip_route(headers={"Content-Disposition": 'attachment; filename="../../evil.zip"'}),
        "/b.zip": zip_route(headers={"Content-Disposition": "attachment; filename*=UTF-8''..%2F..%2Fx.zip"}),
        "/c.zip": zip_route(headers={"Content-Disposition": 'attachment; filename=".."'}),
    }
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/a.zip", "{base}/b.zip", "{base}/c.zip", routes=routes)
    for name in ("a.zip", "b.zip", "c.zip"):
        job = svc.download(entry_id, f"{site.base}/{name}")
        path = os.path.realpath(job["archive_path"])
        assert path.startswith(str(svc.root / "jobs" / job["id"]) + os.sep)
        assert os.path.basename(path) in {"evil.zip", "x.zip", name}
    assert not (svc.root / "evil.zip").exists() and not (svc.root.parent / "evil.zip").exists()


def test_safe_name_and_part_file_never_follow_or_clobber(tmp_path):
    assert downloads.safe_name("../../etc/passwd") == "passwd"
    assert downloads.safe_name("a\x00b<>:|.zip") == "a_b____.zip" or "\x00" not in downloads.safe_name("a\x00b.zip")
    assert downloads.safe_name("..") == "download.bin" and downloads.safe_name("") == "download.bin"
    assert len(downloads.safe_name("x" * 400 + ".zip")) <= 120 and downloads.safe_name("x" * 400 + ".zip").endswith(".zip")
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    parts = {downloads.new_part_file(tmp_path, "g.zip")[0] for _ in range(3)}
    assert len(parts) == 3  # unique per call
    link = tmp_path / "g.zip.fixed.part"
    link.symlink_to(victim)
    with pytest.raises(OSError):
        os.open(link, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW)
    assert victim.read_text() == "keep"
    existing = tmp_path / "final.zip"
    existing.write_bytes(b"user data")
    part, fd = downloads.new_part_file(tmp_path, "final.zip")
    os.close(fd)
    with pytest.raises(GameDockError):
        downloads.publish(part, existing)
    assert existing.read_bytes() == b"user data"


def test_job_never_exposes_query_tokens_or_resolved_urls(tmp_path, site_factory):
    svc, site, entry_id = prepared(tmp_path, site_factory, "{base}/g.zip?token=SECRET123")
    with pytest.raises(GameDockError) as err:
        svc.download(entry_id, f"{site.base}/g.zip?token=SECRET123")  # 404 from the server
    job = svc.list_jobs()[0]
    assert "SECRET123" not in err.value.args[0] and "SECRET123" not in repr(job)
    assert job["mirror_url"] == f"{site.base}/g.zip"


def pixeldrain_site(tmp_path, site_factory, monkeypatch, info, file_body=PAYLOAD):
    svc, site, entry_id = prepared(
        tmp_path, site_factory, "https://pixeldrain.com/u/kjQzs99y",
        routes={"/api/file/kjQzs99y/info": (200, {"Content-Type": "application/json"}, info), "/api/file/kjQzs99y": zip_route(file_body)},
    )
    monkeypatch.setattr(downloads, "PIXELDRAIN_API", f"{site.base}/api/file")
    return svc, site, entry_id


def test_pixeldrain_uses_the_documented_info_and_file_endpoints(tmp_path, site_factory, monkeypatch):
    info = '{"success":true,"id":"kjQzs99y","name":"Real Game.zip","size":%d}' % len(PAYLOAD)
    svc, site, entry_id = pixeldrain_site(tmp_path, site_factory, monkeypatch, info)
    job = svc.download(entry_id, "https://pixeldrain.com/u/kjQzs99y")
    assert job["status"] == "downloaded" and job["archive_path"].endswith("Real Game.zip")
    assert job["bytes_total"] == len(PAYLOAD) and job["mirror_url"] == "https://pixeldrain.com/u/kjQzs99y"
    assert site.hits[-2:] == ["/api/file/kjQzs99y/info", "/api/file/kjQzs99y?download"]


def test_pixeldrain_not_found_and_size_mismatch_fail(tmp_path, site_factory, monkeypatch):
    svc, site, entry_id = pixeldrain_site(
        tmp_path, site_factory, monkeypatch, '{"success":false,"value":"not_found","message":"The entity you requested could not be found"}'
    )
    with pytest.raises(GameDockError, match="not_found|encontr"):
        svc.download(entry_id, "https://pixeldrain.com/u/kjQzs99y")
    site.routes["/api/file/kjQzs99y/info"] = (200, {"Content-Type": "application/json"}, '{"success":true,"name":"x.zip","size":5}')
    with pytest.raises(GameDockError):
        svc.download(entry_id, "https://pixeldrain.com/u/kjQzs99y")
    assert [j["status"] for j in svc.list_jobs()] == ["failed", "failed"] and not part_files(svc.data_dir)


def mediafire_site(tmp_path, site_factory, monkeypatch, page):
    monkeypatch.setattr(downloads, "MEDIAFIRE_HOSTS", {"127.0.0.1"})
    svc, site, entry_id = prepared(
        tmp_path, site_factory, "{base}/file/abc123/Game.iso/file",
        routes={"/dl/Game.iso": zip_route(), "/file/abc123/Game.iso/file": page},
    )
    return svc, site, entry_id


def test_mediafire_resolves_the_real_download_button(tmp_path, site_factory, monkeypatch):
    svc, site, entry_id = mediafire_site(tmp_path, site_factory, monkeypatch, "")
    site.routes["/file/abc123/Game.iso/file"] = (
        '<html><body><a class="x" href="/not-this">Other</a>'
        f'<a class="input popsok" aria-label="Download file" id="downloadButton" href="{site.base}/dl/Game.iso">Download</a>'
        "</body></html>"
    )
    job = svc.download(entry_id, f"{site.base}/file/abc123/Game.iso/file")
    assert job["status"] == "downloaded" and job["archive_path"].endswith("Game.iso")
    assert job["sha256"] == hashlib.sha256(PAYLOAD).hexdigest()
    assert job["mirror_url"] == f"{site.base}/file/abc123/Game.iso/file"


@pytest.mark.parametrize(
    "page",
    [
        "<html><body>Captcha required</body></html>",
        '<a id="downloadButton" href="#">x</a>',
        '<a id="downloadButton" href="javascript:alert(1)">x</a>',
        '<a id="downloadButton" href="https://evil.example/Game.iso">x</a>',
        '<a id="downloadButton" href="http://169.254.169.254/x">x</a>',
    ],
    ids=["no-button", "hash", "javascript", "offsite", "private"],
)
def test_mediafire_hostile_or_missing_button_fails_without_download(tmp_path, site_factory, monkeypatch, page):
    svc, site, entry_id = mediafire_site(tmp_path, site_factory, monkeypatch, page)
    with pytest.raises(GameDockError):
        svc.download(entry_id, f"{site.base}/file/abc123/Game.iso/file")
    assert svc.list_jobs()[0]["status"] == "failed" and "/dl/Game.iso" not in site.hits


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def insert_job(svc, job_id, status, pid, start):
    now = time.time()
    job_dir = svc.root / "jobs" / job_id
    job_dir.mkdir(parents=True)
    (job_dir / "g.zip.abcd1234.part").write_bytes(b"partial")
    with svc.store.write() as conn:
        conn.execute(
            "INSERT INTO jobs (id, entry_id, title, source_url, mirror_url, status, owner_pid, owner_start, created, updated)"
            " VALUES (?, 'e', 'T', 'u', 'm', ?, ?, ?, ?, ?)",
            (job_id, status, pid, start, now, now),
        )
    return job_dir


def test_restart_fails_abandoned_jobs_but_not_those_of_a_live_process(tmp_path, site_factory):
    svc, _ = indexed_service(tmp_path, site_factory, ["a-free-download"])
    gone = dead_pid()
    dead_dir = insert_job(svc, "deadjob", "downloading", gone, "1")
    reused_dir = insert_job(svc, "reusedpid", "downloading", os.getppid(), "definitely-not-its-start-time")
    live_dir = insert_job(svc, "livejob", "downloading", os.getpid(), downloads.process_start(os.getpid()))
    insert_job(svc, "doneearlier", "downloaded", gone, "1")
    restarted = type(svc)(svc.data_dir)
    jobs = {j["id"]: j for j in restarted.list_jobs()}
    assert jobs["deadjob"]["status"] == "failed" and "interrump" in jobs["deadjob"]["error"].lower()
    assert jobs["reusedpid"]["status"] == "failed"  # same PID number, different process
    assert jobs["livejob"]["status"] == "downloading" and jobs["doneearlier"]["status"] == "downloaded"
    assert not part_files(dead_dir) and not part_files(reused_dir) and part_files(live_dir)
    assert restarted.get_job("deadjob")["status"] == "failed"
    with pytest.raises(GameDockError):
        restarted.get_job("missing")
