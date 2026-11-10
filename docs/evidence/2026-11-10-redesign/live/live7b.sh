#!/usr/bin/env bash
# Live check 2 for GameDock #7 on the INSTALLED build, over a copy of the owner's game record:
#  a) a real dead portal mount (private runtime dir): `gamedock prepare` must fail on the portal check with the
#     repair action, run nothing (no VC++ step), and `status` must carry the action;
#  b) his REAL, healthy portal: `repair-sandbox` must touch nothing (fusermount3, fusermount and systemctl are
#     logging shims, so even a bug could not unmount or restart his portal).
# Prepare is not re-run after the repair: with a working portal it would run the VC++ installer through Proton.
set -u
L=/home/lino/.hermes/cache/scratch/gd-live7b
GAMEDOCK=/home/lino/.venv/bin/gamedock
GAME=909c3010-67e6-418e-842a-757f40cb450d
rm -rf "$L" 2>/dev/null
mkdir -p -m 700 "$L/xrt" "$L/bin" "$L/shim-all" "$L/data" "$L/home"
python3 - "$L/data" <<'EOF'
import sqlite3, sys
from pathlib import Path
src = Path.home() / ".local/share/gamedock/gamedock.db"
with sqlite3.connect(src.as_uri() + "?mode=ro", uri=True) as s, sqlite3.connect(Path(sys.argv[1]) / "gamedock.db") as d:
    s.backup(d)
EOF
for t in systemctl; do printf '#!/bin/sh\necho "%s $*" >> "${GD_LIVE7_CALLS:?}"\nexit 0\n' "$t" > "$L/bin/$t"; done
for t in systemctl fusermount3 fusermount; do printf '#!/bin/sh\necho "%s $*" >> "${GD_LIVE7_CALLS:?}"\nexit 0\n' "$t" > "$L/shim-all/$t"; done
chmod +x "$L"/bin/* "$L"/shim-all/*
PREFIX=$(env -u PYTHONPATH /home/lino/.venv/bin/python -c "
from gamedock.service import GameService; g = GameService('$L/data').get_game('$GAME'); print(g['prefix_path'])")
prefix_sig() { find "$PREFIX" -maxdepth 2 -printf '%p %T@ %s\n' 2>/dev/null | sort | sha256sum | cut -c1-16; }
real_state() {
  echo "$(systemctl --user show xdg-document-portal.service -p MainPID -p ActiveEnterTimestamp --value | tr '\n' ' ')$(stat -c %F "/run/user/$(id -u)/doc" 2>&1)"
}
PREFIX_BEFORE=$(prefix_sig); REAL_BEFORE=$(real_state)
echo "prefix: $PREFIX sig=$PREFIX_BEFORE"
echo "real portal before: $REAL_BEFORE"

# a) dead private portal
env -i HOME="$L/home" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$L/xrt" \
  setsid dbus-run-session -- sh -c "/usr/libexec/xdg-document-portal & echo \$! > '$L/portal.pid'; sleep 600" \
  > "$L/portal.log" 2>&1 &
RUNNER=$!
for _ in $(seq 1 60); do mountpoint -q "$L/xrt/doc" && break; sleep 0.1; done
kill -9 "$(cat "$L/portal.pid")" 2>/dev/null; sleep 0.5
echo "dead mount: $(stat "$L/xrt/doc" 2>&1 | head -n 1 | sed 's/^stat: //')"
dead() {
  env XDG_RUNTIME_DIR="$L/xrt" DBUS_SESSION_BUS_ADDRESS="unix:path=$L/no-bus" PATH="$L/bin:/usr/bin:/bin" \
    GD_LIVE7_CALLS="$L/calls-dead" "$GAMEDOCK" --data-dir "$L/data" "$@"
}
echo "== gamedock prepare (dead portal)"; dead prepare "$GAME"; echo "rc=$?"
echo "== prepare.log tail"; tail -n 12 "$L/data/games/$GAME/logs/prepare.log" 2>/dev/null
echo "== gamedock status"; dead status "$GAME"; echo "rc=$?"
echo "== vc-redist log exists? $(ls "$L/data/games/$GAME/logs/" 2>/dev/null | tr '\n' ' ')"
echo "== gamedock repair-sandbox (dead portal)"; dead repair-sandbox | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], [(s['name'], s['ok']) for s in d['steps']])"
echo "calls (dead): $(cat "$L/calls-dead" 2>/dev/null | tr '\n' ';')"
kill -- "-$RUNNER" 2>/dev/null; sleep 0.3; mountpoint -q "$L/xrt/doc" && fusermount3 -u -z "$L/xrt/doc"

# b) the owner's real, healthy portal: nothing may be touched
echo "== gamedock repair-sandbox (real healthy portal, every tool shimmed)"
env PATH="$L/shim-all:/usr/bin:/bin" GD_LIVE7_CALLS="$L/calls-healthy" "$GAMEDOCK" --data-dir "$L/data" repair-sandbox; echo "rc=$?"
echo "calls (healthy): $(cat "$L/calls-healthy" 2>/dev/null | tr '\n' ';' || true)$( [ -s "$L/calls-healthy" ] || echo none)"
REAL_AFTER=$(real_state); PREFIX_AFTER=$(prefix_sig)
echo "real portal after:  $REAL_AFTER"
[ "$REAL_BEFORE" = "$REAL_AFTER" ] && echo "REAL PORTAL UNTOUCHED" || echo "REAL PORTAL CHANGED"
[ "$PREFIX_BEFORE" = "$PREFIX_AFTER" ] && echo "PREFIX UNTOUCHED (depth 2 names, mtimes, sizes)" || echo "PREFIX CHANGED"
echo "probe processes left: $(pgrep -s "$RUNNER" 2>/dev/null | wc -l)"
