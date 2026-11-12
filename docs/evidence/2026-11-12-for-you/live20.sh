#!/usr/bin/env bash
# #20 live check on the INSTALLED build (apps/gamedock = 646dcaf), copies of the owner's data only.
set -u
T=/home/lino/AI/personal/games/.tmp/gamedock-wave2
INST=/home/lino/AI/personal/games/apps/gamedock/src
L=$T/live-20i
rm -rf "$L" && mkdir -p "$L"
cd "$T" || exit 1
run() { env -u PYTHONPATH QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 "$@"; }
# B: a catalog classified by 6ab2948 (tags without weights)
run timeout 400 /home/lino/.venv/bin/python probe20.py open live-20/classified "$L/b/state" "$L/b/open" "$INST" > "$L/b-open.out" 2>&1
echo "b open rc=$?"
run timeout 400 /home/lino/.venv/bin/python probe20.py restart "$L/b/state" "$L/b/restart" "$INST" > "$L/b-restart.out" 2>&1
echo "b restart rc=$?"
# A: a fresh copy of his data, opened as he will: the catalog classifies itself, the preparation follows
SRC=/home/lino/.local/share/gamedock
PROBE_AUTO=1 run timeout 2400 /home/lino/.venv/bin/python probe20.py open "$SRC" "$L/a/state" "$L/a/open" "$INST" > "$L/a-open.out" 2>&1
echo "a open rc=$?"
run timeout 400 /home/lino/.venv/bin/python probe20.py restart "$L/a/state" "$L/a/restart" "$INST" > "$L/a-restart.out" 2>&1
echo "a restart rc=$?"
grep -a -E 'Traceback|Error' "$L"/*.out | grep -v -E 'qt\.|propagateSizeHints' | head -5
