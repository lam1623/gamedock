"""Post-install probe of a GameDock package, run by the bundled interpreter as an ordinary user.

It checks what the unit tests cannot: that the installed bundle imports its Qt modules against this
distribution's libraries, extracts an archive through the system libarchive and finds bubblewrap.
packaging/verify.sh runs it after installing the package and checks the real window separately.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BUNDLE = "/opt/gamedock/python/"


def main() -> int:
    if not sys.executable.startswith(BUNDLE):
        raise SystemExit(f"not the bundled interpreter: {sys.executable}")

    import libarchive.ffi
    from PySide6 import QtCore, QtGui, QtSvg, QtWidgets  # noqa: F401  (the modules the app loads)
    from PySide6 import __version__ as pyside_version

    import gamedock
    from gamedock import archives, runner

    payload = b"GameDock package probe\n"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        archive = root / "probe.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as stream:
            stream.writestr("Game/readme.txt", payload)
        job = root / "job"
        job.mkdir()
        extracted = archives.extract_archive(archive, job)
        if (extracted / "Game" / "readme.txt").read_bytes() != payload:
            raise SystemExit("libarchive extraction returned different bytes")

    bwrap = runner.find_bwrap()
    if not bwrap:
        raise SystemExit("bwrap (bubblewrap) not found")
    bwrap_version = subprocess.run(
        [bwrap, "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()

    print(
        f"gamedock {gamedock.__version__}; python {sys.version.split()[0]}; "
        f"PySide6 {pyside_version}; Qt {QtCore.qVersion()}; "
        f"libarchive {libarchive.ffi.version_number()}; {bwrap_version}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
