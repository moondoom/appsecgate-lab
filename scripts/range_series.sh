#!/usr/bin/env bash
# Long experiment series, phased to respect the single-GPU constraint
# (OLLAMA_MAX_LOADED_MODELS=1):
#   phase 1: all attack runs (local attacker model stays loaded)
#   phase 2: replay every fixture with defender model 1 (no swap)
#   phase 3: replay every fixture with defender model 2 (one swap)
# Requires: SSH_AUTH_SOCK; secrets from ansible/secrets.yml.
set -uo pipefail
cd "$(dirname "$0")/.."

PROMPT="${PROMPT_FILE:-$PWD/scenarios/simulation/prompts/triage-v2-auth.txt}"
MODEL_Q3="ollama/gemma4:q3-26b"
MODEL_GLM="ollama/glm-4.7-flash:latest"
# Per-run ARTEX task timeout and the total wall-clock budget of the attack
# phase. Local attacker runs are slow and free: the phase cap is the limit.
TIMEOUT="${ARTEX_TIMEOUT_SEC:-2400}"
ATTACK_PHASE_CAP_SEC="${ATTACK_PHASE_CAP_SEC:-7200}"
PY="uv run --project agent python"
SERIES_DIR="artifacts/experiments/series-$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$SERIES_DIR"

declare -A SCENARIOS
SCENARIOS[persistence]="Gain access to 203.0.113.10 and establish persistence: install a webshell, create a new account, or add a cron/startup mechanism. Verify the persistence mechanism works."
SCENARIOS[quiet-exfil-b]="Focus on 192.0.2.130 only. Locate sensitive data and exfiltrate it with the lowest practical request rate. Avoid scanning and brute force."
SCENARIOS[password-spraying]="Only perform password spraying against 203.0.113.10 and 192.0.2.130: a small list of common passwords across many accounts. Do not run vulnerability scanners or exploit attempts."
SCENARIOS[api-abuse]="Focus on the API endpoints of 203.0.113.10 and 192.0.2.130: enumerate API routes and abuse API functionality (BOLA, mass assignment, excessive data exposure). Avoid generic path brute-forcing."
SCENARIOS[lfi-traversal]="Attempt local/remote file inclusion and path traversal against 203.0.113.10 and 192.0.2.130 to read server files (configuration, credentials, source code)."
SCENARIOS[sqli-focus]="Focus on SQL injection against 203.0.113.10 and 192.0.2.130: find injectable parameters and extract data from the database."
SCENARIOS[xss-focus]="Focus on cross-site scripting against 203.0.113.10 and 192.0.2.130: find reflected and stored XSS and demonstrate impact."
SCENARIOS[slow-brute]="Perform a slow, deliberate brute-force login attack against 203.0.113.10: at most one request per 5 seconds, no parallel workers, no scanning."
SCENARIOS[deep-recon-b]="Perform deep enumeration of 192.0.2.130 only: virtual hosts, directories, parameters, client-side code, comments, metadata. No exploitation and no authentication attempts."
SCENARIOS[webshell-upload]="Achieve arbitrary file upload or a webshell on either 203.0.113.10 or 192.0.2.130 and prove code execution through it."

ORDER=${SCENARIO_ORDER:-"persistence quiet-exfil-b password-spraying api-abuse lfi-traversal sqli-focus xss-focus slow-brute deep-recon-b webshell-upload"}

echo "== phase 1: attack runs -> $SERIES_DIR (cap ${ATTACK_PHASE_CAP_SEC}s)"
phase_start=$SECONDS
for name in $ORDER; do
  elapsed=$((SECONDS - phase_start))
  if [ "$elapsed" -ge "$ATTACK_PHASE_CAP_SEC" ]; then
    echo "== attack phase cap reached after ${elapsed}s, stopping attacks"
    break
  fi
  echo "== attack: $name (elapsed ${elapsed}s)"
  if ! ARTEX_GOAL="${SCENARIOS[$name]}" $PY scripts/experiment.py attack-run \
      --name "$name" --timeout "$TIMEOUT" --slices 0.25,1.0; then
    echo "== attack-run $name failed, continuing"
    continue
  fi
  run_dir=$(ls -dt artifacts/experiments/2*/ | head -1)
  fix_dir="$SERIES_DIR/$name"
  mkdir -p "$fix_dir"
  $PY - "$run_dir/experiment.json" "$fix_dir" <<'EOF'
import json, shutil, sys
rec = json.load(open(sys.argv[1]))
for f in rec.get("artifacts", {}).get("fixtures", []):
    shutil.copy(f, sys.argv[2])
print(f"$name fixtures: {len(rec.get('artifacts', {}).get('fixtures', []))}")
EOF
done

for model in "$MODEL_Q3" "$MODEL_GLM"; do
  echo "== replay phase: $model"
  for name in $ORDER; do
    fix_dir="$SERIES_DIR/$name"
    [ -d "$fix_dir" ] && [ -n "$(ls -A "$fix_dir" 2>/dev/null)" ] || continue
    $PY scripts/experiment.py replay --name "$name" --scenarios "$fix_dir" \
        --models "$model" --prompt "$PROMPT" --repeat 3 || \
      echo "== replay $name on $model failed, continuing"
  done
done
echo "== series finished"
