#!/usr/bin/env bash
# The UI thread's longest gap in the second after a mark, with the background preparation, on a given build tree.
# Usage: gapdiag2.sh <src tree> <label> [runs]
T=/home/lino/AI/personal/games/.tmp/gamedock-wave2
TREE=$1; LABEL=$2; RUNS=${3:-3}
cd "$T" || exit 1
for i in $(seq 1 "$RUNS"); do
  D=live-20i/gapdiag/$LABEL-$i
  rm -rf "$D"
  env -u PYTHONPATH PYTHONPATH="$TREE" PROBE_MARK="Insurgency Sandstorm|insurgencysandstorm" QT_QPA_PLATFORM=offscreen \
    PYTHONDONTWRITEBYTECODE=1 timeout 300 /home/lino/.venv/bin/python probe20.py open live-20i/a/state "$D/state" "$D/out" "$TREE" \
    > "$D.out" 2>&1
  python3 - "$D/out/report-open.json" "$LABEL" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1])); am = r["after_mark"]; p = am["prepare"]
gaps = [c for c in (r["prepare"], am.get("prepare_after_steam") or {}) if c and not c.get("none")]
print(f'{sys.argv[2]:10} after mark: gap 1 s {am["gap_first_1s_ms"]:6} ms, preparation {p.get("took_s")} s gap {p.get("ui_longest_gap_ms")} ms'
      f' | first screen prep gap {r["prepare"].get("ui_longest_gap_ms")} ms | after steam gap {(am.get("prepare_after_steam") or {}).get("ui_longest_gap_ms")} ms')
EOF
done
