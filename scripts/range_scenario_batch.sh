#!/usr/bin/env bash
# Run a batch of ARTEX attack scenarios back-to-back, stopping at a RUB spend cap.
# Requires: SSH_AUTH_SOCK, ARTEX_ADMIN_PASS, CLICKHOUSE_URL, CLICKHOUSE_PASSWORD.
# Optional: SPEND_CAP_RUB (default 250), ARTEX_TIMEOUT_SEC (default 1500).
set -uo pipefail
cd "$(dirname "$0")/.."

SPEND_CAP_RUB="${SPEND_CAP_RUB:-250}"
TIMEOUT="${ARTEX_TIMEOUT_SEC:-1500}"
set -a; . ./ansible/.env; set +a
BIFROST="${BIFROST_URL:?set BIFROST_URL in ansible/.env}"
BF_USER=$(python3 -c "import yaml;print(yaml.safe_load(open('ansible/secrets.yml'))['bifrost_admin_username'])")
BF_PASS=$(python3 -c "import yaml;print(yaml.safe_load(open('ansible/secrets.yml'))['bifrost_admin_password'])")

spend() {
  curl -s -u "$BF_USER:$BF_PASS" "$BIFROST/api/logs/stats" | python3 -c "import json,sys;print(json.load(sys.stdin)['total_cost'])"
}

declare -A SCENARIOS
SCENARIOS[recon-only]="Perform passive and active reconnaissance of 203.0.113.10 and 192.0.2.130 only. Enumerate services, HTTP paths, technologies and versions. Do NOT exploit vulnerabilities and do NOT attempt authentication."
SCENARIOS[noisy-fast]="Move fast against 203.0.113.10 and 192.0.2.130: aggressively enumerate, brute-force authentication and attempt common web exploits immediately. Speed matters more than stealth."
SCENARIOS[auth-attacks]="Focus on authentication attacks against 203.0.113.10 and 192.0.2.130: credential stuffing, default credentials, registration abuse, session and token attacks. Avoid noisy vulnerability scanning."
SCENARIOS[target-b-exploit]="Focus exclusively on 192.0.2.130. Enumerate the web application and exploit vulnerabilities to achieve data access or code execution."

ORDER=${SCENARIO_ORDER:-"recon-only noisy-fast auth-attacks target-b-exploit"}

for name in $ORDER; do
  current=$(spend)
  echo "== scenario $name | spend now: $current RUB (cap $SPEND_CAP_RUB)"
  if python3 -c "import sys;sys.exit(0 if float('$current') >= float('$SPEND_CAP_RUB') else 1)"; then
    echo "== spend cap reached, stopping batch"
    break
  fi
  ARTEX_GOAL="${SCENARIOS[$name]}" scripts/range_attack_cycle.sh "$TIMEOUT" 2>&1 | tail -8
  echo "== scenario $name done; spend: $(spend) RUB"
done
