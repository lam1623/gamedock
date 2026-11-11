"""More runner versions (#13, milestone 4): GE-Proton releases, verified download, safe extraction.

A local HTTP server on 127.0.0.1 plays GitHub (API, release download redirect, asset host) with
fixture tarballs built here. The host allowlist is pointed at 127.0.0.1 for the test; the public
address check of the catalog transport is relaxed for loopback only, as the catalog tests do.
Nothing downloaded is ever executed.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_components import FLATPAK
from test_components import home as steam_home  # noqa: F401  (fixture re-exported on purpose)

from gamedock import catalog_http, components, runner
from gamedock.errors import GameDockError
from gamedock.service import GameService

TAG = "GE-Proton11-12"
FOLDER = f"{TAG}-x86_64"


def build_tarball(folder: str = FOLDER, *, extra: list[tarfile.TarInfo] | None = None,
                  with_proton: bool = True) -> bytes:
    files = {
        "version": f"1762000000 {TAG}\n",
        "toolmanifest.vdf": '"manifest"\n{\n  "version" "2"\n  "commandline" "/proton %verb%"\n'
                            '  "require_tool_appid" "1628350"\n}\n',
        "compatibilitytool.vdf": f'"compatibilitytools"\n{{\n "compat_tools"\n {{\n  "{FOLDER}"\n  {{\n'
                                 f'   "install_path" "."\n   "display_name" "{TAG}"\n  }}\n }}\n}}\n',
        "files/lib/wine/dxvk/version": " abc dxvk (v2.7.1-30-gabcdef12)\n",
        "files/lib/wine/vkd3d-proton/version": " abc vkd3d-proton (v2.14.1-5-g1234567)\n",
        "files/lib/wine/x86_64-unix/ntdll.so": "\x7fELF....wine-11.0-GE\x00....",
    }
    if with_proton:
        files["proton"] = "#!/usr/bin/env python3\n"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        top = tarfile.TarInfo(folder)
        top.type = tarfile.DIRTYPE
        top.mode = 0o755
        tar.addfile(top)
        for rel, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{folder}/{rel}")
            info.size = len(data)
            info.mode = 0o755 if rel == "proton" else 0o644
            tar.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo(f"{folder}/files/lib/wine/dxvk/current")
        link.type = tarfile.SYMTYPE
        link.linkname = "version"
        tar.addfile(link)
        for info in extra or []:
            tar.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    return buf.getvalue()


class Fake:
    """Routes, request log and the server's base URL."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, dict, bytes]] = {}
        self.hits: list[str] = []
        self.base = ""

    def release(self, tarball: bytes, *, sha512: str | None = None, sha256: str | None = None,
                name: str = f"{FOLDER}.tar.gz", tag: str = TAG, redirect_to: str = "") -> dict:
        base = name[: -len(".tar.gz")]
        sha512 = sha512 or hashlib.sha512(tarball).hexdigest()
        self.routes[f"/cdn/{name}"] = (200, {"Content-Length": str(len(tarball))}, tarball)
        target = redirect_to or f"{self.base}/cdn/{name}"
        self.routes[f"/download/{tag}/{name}"] = (302, {"Location": target}, b"")
        self.routes[f"/download/{tag}/{base}.sha512sum"] = (200, {}, f"{sha512}  {name}\n".encode())
        digest = sha256 if sha256 is not None else hashlib.sha256(tarball).hexdigest()
        return {"tag_name": tag, "name": tag, "draft": False, "prerelease": False,
                "published_at": "2026-11-03T07:19:38Z", "assets": [
                    {"name": f"{base.replace('x86_64', 'aarch64')}.tar.gz", "size": 1,
                     "browser_download_url": f"{self.base}/nope"},
                    {"name": name, "size": len(tarball), "digest": f"sha256:{digest}",
                     "browser_download_url": f"{self.base}/download/{tag}/{name}"},
                    {"name": f"{base}.sha512sum", "size": 160,
                     "browser_download_url": f"{self.base}/download/{tag}/{base}.sha512sum"}]}

    def publish(self, releases: list[dict]) -> None:
        self.routes["/releases"] = (200, {"Content-Type": "application/json"}, json.dumps(releases).encode())


@pytest.fixture
def github(monkeypatch):
    fake = Fake()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            fake.hits.append(self.path.split("?")[0])
            status, headers, body = fake.routes.get(self.path.split("?")[0], (404, {}, b""))
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if "Content-Length" not in headers:
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.base = f"http://127.0.0.1:{server.server_address[1]}"
    real_public = catalog_http._is_public
    monkeypatch.setattr(catalog_http, "_is_public", lambda ip: ip == "127.0.0.1" or real_public(ip))
    monkeypatch.setattr(components, "GE_HOSTS", frozenset({"127.0.0.1"}))
    monkeypatch.setattr(components, "GE_RELEASES_URL", f"{fake.base}/releases?per_page=10")
    yield fake
    server.shutdown()
    server.server_close()


def _left(target: Path) -> list[str]:
    return sorted(p.name for p in target.iterdir()) if target.exists() else []


# ---- releases -----------------------------------------------------------------------------------


def test_releases_offer_only_verifiable_x86_64_builds(github):
    tarball = build_tarball()
    good = github.release(tarball)
    legacy = github.release(build_tarball("GE-Proton9-20"), name="GE-Proton9-20.tar.gz", tag="GE-Proton9-20")
    unverifiable = github.release(tarball, tag="GE-Proton11-11", name="GE-Proton11-11-x86_64.tar.gz")
    unverifiable["assets"] = [a for a in unverifiable["assets"] if not a["name"].endswith(".sha512sum")]
    draft = {**github.release(tarball, tag="GE-Proton11-13", name="GE-Proton11-13-x86_64.tar.gz"), "draft": True}
    github.publish([draft, good, unverifiable, legacy])
    releases = components.ge_releases()
    assert [r["tag"] for r in releases] == [TAG, "GE-Proton9-20"]
    first = releases[0]
    assert first["folder"] == FOLDER and first["size"] == len(tarball) and first["date"] == "2026-11-03"
    assert first["sha256"] == hashlib.sha256(tarball).hexdigest()
    assert releases[1]["folder"] == "GE-Proton9-20"
    assert github.hits == ["/releases"]  # listing downloads nothing


def test_install_verifies_extracts_and_the_runner_appears(github, steam_home, tmp_path):  # noqa: F811
    github.publish([github.release(build_tarball())])
    release = components.ge_releases()[0]
    target = steam_home / FLATPAK / "compatibilitytools.d"
    seen = []
    path = components.install_ge(release, target, progress=seen.append)
    assert path == target / FOLDER and (path / "proton").is_file()
    assert (path / "files/lib/wine/dxvk/current").is_symlink()
    phases = [p["phase"] for p in seen]
    assert phases[0] == "verify" and "download" in phases and "extract" in phases and phases[-1] == "done"
    assert sorted(_left(target)) == sorted(["GE-Proton10-25", FOLDER])  # no .part, no staging
    found = {r["folder"]: r for r in components.runners(steam_home, flatpak_available=True)}
    ge = found[FOLDER]
    assert ge["available"] and ge["kind"] == "ge-proton" and ge["name"] == TAG
    assert ge["dxvk"] == "v2.7.1-30-gabcdef12" and ge["wine"] == "11.0-GE"
    assert github.hits.count(f"/cdn/{FOLDER}.tar.gz") == 1


@pytest.mark.parametrize("bad", ["sha512", "sha256"])
def test_a_download_that_does_not_match_its_checksum_is_not_installed(github, tmp_path, bad):
    tarball = build_tarball()
    wrong = "0" * (128 if bad == "sha512" else 64)
    github.publish([github.release(tarball, **{bad: wrong})])
    target = tmp_path / "compat"
    with pytest.raises(GameDockError, match="suma de comprobación"):
        components.install_ge(components.ge_releases()[0], target)
    assert _left(target) == []


def _member(name: str, *, kind=tarfile.REGTYPE, link: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = link
    info.size = 3 if kind == tarfile.REGTYPE else 0
    return info


@pytest.mark.parametrize("extra", [
    _member(f"{FOLDER}/../escape.txt"),
    _member("elsewhere/file.txt"),
    _member(f"{FOLDER}/files/abs", kind=tarfile.SYMTYPE, link="/etc/passwd"),
    _member(f"{FOLDER}/files/up", kind=tarfile.SYMTYPE, link="../../../outside"),
    _member(f"{FOLDER}/dev", kind=tarfile.CHRTYPE),
])
def test_unsafe_archives_are_refused_and_leave_nothing(github, tmp_path, extra):
    github.publish([github.release(build_tarball(extra=[extra]))])
    target = tmp_path / "compat"
    with pytest.raises(GameDockError):
        components.install_ge(components.ge_releases()[0], target)
    assert _left(target) == []
    assert not (tmp_path / "escape.txt").exists()


def test_an_archive_without_the_proton_script_is_not_installed(github, tmp_path):
    github.publish([github.release(build_tarball(with_proton=False))])
    with pytest.raises(GameDockError, match="proton"):
        components.install_ge(components.ge_releases()[0], tmp_path / "compat")
    assert _left(tmp_path / "compat") == []


def test_cancel_during_the_download_leaves_nothing(github, tmp_path, monkeypatch):
    big = build_tarball(extra=[_member(f"{FOLDER}/files/pad{i}") for i in range(10)])
    github.publish([github.release(big)])
    monkeypatch.setattr(components, "PROGRESS_EVERY", 0.0)
    cancel = threading.Event()

    def on_progress(snapshot):
        if snapshot["phase"] == "download":
            cancel.set()

    target = tmp_path / "compat"
    with pytest.raises(GameDockError, match="Cancelado"):
        components.install_ge(components.ge_releases()[0], target, progress=on_progress, cancel=cancel)
    assert _left(target) == []


def test_not_enough_space_stops_before_any_download(github, tmp_path, monkeypatch):
    github.publish([github.release(build_tarball())])
    release = components.ge_releases()[0]
    monkeypatch.setattr(components, "_free_space", lambda folder: 10)
    with pytest.raises(GameDockError, match="espacio"):
        components.install_ge(release, tmp_path / "compat")
    assert github.hits == ["/releases"]


def test_an_installed_version_is_not_downloaded_again(github, tmp_path):
    github.publish([github.release(build_tarball())])
    (tmp_path / "compat" / FOLDER).mkdir(parents=True)
    with pytest.raises(GameDockError, match="ya está instalado"):
        components.install_ge(components.ge_releases()[0], tmp_path / "compat")
    assert github.hits == ["/releases"]


def test_a_redirect_off_the_allowlist_is_refused(github, tmp_path):
    tarball = build_tarball()
    port = github.base.rsplit(":", 1)[1]
    github.publish([github.release(tarball, redirect_to=f"http://localhost:{port}/cdn/{FOLDER}.tar.gz")])
    with pytest.raises(GameDockError, match="no permitido"):
        components.install_ge(components.ge_releases()[0], tmp_path / "compat")
    assert f"/cdn/{FOLDER}.tar.gz" not in github.hits and _left(tmp_path / "compat") == []


# ---- through GameService ------------------------------------------------------------------------


@pytest.fixture
def svc(steam_home, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(steam_home))
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/flatpak" if name == "flatpak"
                        else real_which(name, *a, **k))
    monkeypatch.setattr(runner, "session_env", lambda base: dict(base))
    return GameService(tmp_path / "data")


def test_the_service_installs_into_the_steam_that_runs_games_and_offers_it(github, svc, steam_home):  # noqa: F811
    github.publish([github.release(build_tarball())])
    listed = svc.runner_releases()
    target = steam_home / FLATPAK / "compatibilitytools.d"
    assert listed[0]["installed"] is False and listed[0]["target"] == str(target)
    installed = svc.install_runner(TAG)
    assert installed["id"] == f"flatpak:{FOLDER}" and installed["available"]
    assert f"flatpak:{FOLDER}" in [r["id"] for r in svc.list_runtimes()]
    assert svc.runner_releases()[0]["installed"] is True
    exe = steam_home / "game" / "g.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    game = svc.add_game({"name": "G", "exe": str(exe)})
    assert f"flatpak:{FOLDER}" in [c["id"] for c in svc.game_software(game["id"])["runners"]]
    svc.set_game_software(game["id"], runtime_id=f"flatpak:{FOLDER}")
    cmd = svc._command(svc.get_game(game["id"]))
    assert any(a.endswith(f"compatibilitytools.d/{FOLDER}/proton") for a in cmd.argv)


def test_an_unknown_tag_is_refused(github, svc):
    github.publish([github.release(build_tarball())])
    with pytest.raises(GameDockError, match="No se encontró la versión"):
        svc.install_runner("GE-Proton1-1")
