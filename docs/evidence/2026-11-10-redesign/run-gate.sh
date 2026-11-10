#!/usr/bin/env bash
# run-gate.sh <child> <worktree> [pytest args...]
# Run the GameDock suite (default: the whole tests/ tree) as a queued systemd user unit, one suite at a
# time on this machine, niced, offscreen. Prints the unit's log tail and exits with pytest's code.
set -euo pipefail
[ $# -ge 2 ] || { echo "usage: $0 <child> <worktree> [pytest args...]" >&2; exit 2; }
child="$1"; wt="$(readlink -f "$2")"; shift 2
[ $# -gt 0 ] || set -- tests
logs=/home/lino/AI/personal/games/.tmp/gamedock-redesign/logs
scratch=/home/lino/AI/personal/games/.tmp/gamedock-redesign/$child/tmp
mkdir -p "$logs" "$scratch"
unit="gdgate-$child-$(date +%H%M%S)"
log="$logs/$unit.log"
# one GameDock suite at a time: wait while any other gdgate-* unit is active
while [ "$(systemctl --user list-units --state=active --no-legend --plain 'gdgate-*' | grep -c .)" != 0 ]; do
  sleep 15
done
set +e
systemd-run --user --unit="$unit" --collect --wait --quiet \
  -p WorkingDirectory="$wt" -p StandardOutput=file:"$log" -p StandardError=inherit \
  --setenv=QT_QPA_PLATFORM=offscreen --setenv=PYTHONPATH=src --setenv=HOME="$HOME" \
  --setenv=TMPDIR="$scratch" --setenv=PYTHONDONTWRITEBYTECODE=1 \
  /usr/bin/nice -n 10 /home/lino/.venv/bin/python -m pytest -q -p no:cacheprovider "$@"
rc=$?
set -e
tail -n 25 "$log"
echo "gate_unit=$unit gate_log=$log gate_exit=$rc"
exit $rc
