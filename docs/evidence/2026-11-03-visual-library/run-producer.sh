#!/usr/bin/env bash
# Execute one bounded, owned producer in its isolated feature worktree.
set -euo pipefail
role="${1:?role}"
base=/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-visual-library/docs/evidence/2026-11-03-visual-library
case "$role" in
 ui) worktree=/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-visual-ui; model=opus ;;
 media) worktree=/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-4-visual-media; model=sonnet ;;
 *) exit 2 ;;
esac
export PATH="/home/lino/.venv/bin:/home/lino/.local/bin:$PATH"
export TMPDIR="/home/lino/.hermes/cache/scratch/gamedock-visual-$role"
export QT_QPA_PLATFORM=offscreen
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR"
cd "$worktree"
exec /home/lino/.local/bin/claude --model "$model" --effort high --permission-mode bypassPermissions --output-format json -p "$(<"$base/$role-brief.md")"
