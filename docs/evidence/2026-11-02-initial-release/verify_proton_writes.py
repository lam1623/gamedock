"""Verify actual Proton installation-directory permissions with Wine's own harmless cmd.exe."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import uuid
from pathlib import Path

from gamedock.service import GameService


def execute(service: GameService, game_id: str) -> dict:
    command = [sys.executable, "-m", "gamedock", "--data-dir", str(service.data_dir), "_run", game_id]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=10)
        raise RuntimeError("The owned Proton fixture timed out; its launcher group was stopped") from None
    return {"return_code": proc.returncode, "stdout": stdout[-1000:], "stderr": stderr[-1000:],
            "status": service.game_status(game_id)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    base = args.state_dir.expanduser().absolute()
    fixture = base / "fixture"
    fixture.mkdir(parents=True, exist_ok=True)
    service = GameService(base / "library")
    runtime = next(r for r in service.list_runtimes() if r["available"] and r["backend"] == "flatpak")
    source = Path(runtime["proton_path"]).parent / "files/lib/wine/x86_64-windows/cmd.exe"
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    exe = fixture / "cmd.exe"
    if exe.is_symlink():
        raise RuntimeError("Refusing a symlink as the owned executable fixture")
    if not exe.exists():
        shutil.copy2(source, exe)
    if hashlib.sha256(exe.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("The fixture does not match this installed Wine cmd.exe")
    existing = service.list_games()
    if any(Path(g["exe"]) != exe for g in existing):
        raise RuntimeError("The requested fixture library contains unrelated entries; refusing to modify it")
    game = existing[0] if existing else service.add_game({
        "name": "Proton integration fixture (not a game)", "exe": str(exe),
        "platform": "windows", "engine": "generic", "args": ["/c", "exit", "0"],
    })
    original = {key: game[key] for key in ("args", "writable_game_dir")}
    prepared = service.prepare_game(game["id"])
    if prepared["status"] != "prepared":
        raise RuntimeError(json.dumps(prepared, ensure_ascii=False))
    marker = fixture / f"gamedock-write-{uuid.uuid4().hex}.txt"
    checks = []
    try:
        for writable in (False, True):
            service.update_game(game["id"], {"writable_game_dir": writable,
                "args": ["/c", f"echo gamedock-write-proof>{marker.name}"]})
            result = execute(service, game["id"])
            exists = marker.is_file()
            checks.append({"name": "Explicit writable opt-in works" if writable else "Read-only installation blocks writes",
                "passed": exists == writable and (not writable or result["return_code"] == 0),
                "writable_game_dir": writable, "marker_exists": exists, "execution": result})
    finally:
        service.update_game(game["id"], original)
    checks.append({"name": "Original installed Wine binary unchanged",
        "passed": hashlib.sha256(source.read_bytes()).hexdigest() == source_hash})
    report = {"scope": "Real installed Steam Flatpak/Proton permission checks in private fixture state, not gameplay.",
        "runtime": runtime["name"], "preparation": prepared, "checks": checks}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(row["passed"] for row in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
