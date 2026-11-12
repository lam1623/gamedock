#!/usr/bin/env bash
# After-mark gaps on the branch at several thread switch intervals (PROBE_SWITCH_MS overrides the app's).
T=/home/lino/AI/personal/games/.tmp/gamedock-wave2
TREE=/home/lino/AI/personal/games/apps/worktrees/gamedock/perf-20-free-ranking-data-gradually/src
cd "$T" || exit 1
for sw in 0.2 0.5 1; do
  for i in 1 2 3 4; do
    D=live-20i/gapdiag/sw$sw-$i
    rm -rf "$D"
    env -u PYTHONPATH PYTHONPATH="$TREE" PROBE_SWITCH_MS=$sw PROBE_MARK="Insurgency Sandstorm|insurgencysandstorm" \
      QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 timeout 300 /home/lino/.venv/bin/python probe20.py open \
      live-20i/a/state "$D/state" "$D/out" "$TREE" > "$D.out" 2>&1
    python3 - "$D/out/report-open.json" "$sw" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1])); am = r["after_mark"]; p = am["prepare"]
print(f'switch {sys.argv[2]:>4} ms: after mark gap 1 s {am["gap_first_1s_ms"]:6} ms, prep {p.get("took_s")} s | first screen prep {r["prepare"]["took_s"]} s gap {r["prepare"]["ui_longest_gap_ms"]} ms')
EOF
  done
done
