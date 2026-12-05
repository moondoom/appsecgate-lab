#!/usr/bin/env bash
# Statistically meaningful defender-only replay series.
#
# No new attack runs: replays the existing corpus fixtures through the
# defender models with a high repeat count, so verdict stability becomes
# measurable (per-scenario match rate over N repetitions, temp=0).
#
# Fixture set: every real-run window with meaningful attack telemetry
# (DeepSeek ARTEX runs + the multi-attacker window) plus the idle
# negative-control fixtures. Defenders run sequentially — they share the
# single loaded Ollama slot.
#
# Usage: scripts/range_parallel_series.sh [repeats] [fixture_dir]
set -uo pipefail
cd "$(dirname "$0")/.."

REPEATS="${1:-10}"
FIX_DIR="${2:-artifacts/defender-series/fixtures}"
PROMPT="scenarios/simulation/prompts/triage-v2-auth.txt"
PY="uv run --project agent python"

mkdir -p "$FIX_DIR"
# Attack windows: skip the dead local-attacker gates (032730, 040505,
# 045102) and the CAI-gate debugging window (075532); keep everything with
# real attack telemetry plus idle controls.
for f in scenarios/simulation/replay/*.json; do
  base=$(basename "$f")
  case "$base" in
    *20261205-032730*|*20261205-040505*|*20261205-045102*|*20261205-075532*) continue ;;
  esac
  cp "$f" "$FIX_DIR/"
done
echo "fixtures: $(ls "$FIX_DIR" | wc -l) files, repeats=$REPEATS"

for m in "ollama/glm-4.7-flash:latest" "ollama/gemma4:q3-26b"; do
  echo "== defender $m: $(date -u +%H:%M:%S)"
  $PY scripts/experiment.py replay --name "defender-series-r${REPEATS}" \
    --scenarios "$FIX_DIR" --models "$m" --prompt "$PROMPT" --repeat "$REPEATS" 2>&1 | tail -1
done
echo "== series finished: $(date -u +%H:%M:%S) =="
