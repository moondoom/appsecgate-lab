#!/usr/bin/env bash
# One full bounded attack cycle for the data corpus:
#   range-run-new -> re-init ARTEX admin password -> drive task -> range-run-end
# Prints the Bifrost spend delta (RUB) for the cycle.
#
# Usage: SSH_AUTH_SOCK=... scripts/range_attack_cycle.sh [timeout_sec]
set -euo pipefail
cd "$(dirname "$0")/.."

TIMEOUT_SEC="${1:-1500}"
WALLCAP_SEC=$((TIMEOUT_SEC + 300))
# Operator-local endpoints live in the gitignored ansible/.env (never tracked):
#   RANGE_JUMP   ssh jump host, e.g. labops@<range-router>
#   BIFROST_URL  http://<egress-proxy>:8080
set -a; . ./ansible/.env; set +a
JUMP="${RANGE_JUMP:?set RANGE_JUMP in ansible/.env}"
ATTACKER="labops@198.51.100.10"

read_secret() {
  python3 -c "
import yaml
s = yaml.safe_load(open('ansible/secrets.yml'))
print(eval(\"s$1\"))"
}

bifrost_spend() {
  python3 -c "
import yaml, json, urllib.request, base64
s = yaml.safe_load(open('ansible/secrets.yml'))
auth = base64.b64encode(f\"{s['bifrost_admin_username']}:{s['bifrost_admin_password']}\".encode()).decode()
req = urllib.request.Request('$BIFROST_URL/api/logs/stats', headers={'Authorization': 'Basic '+auth})
print(json.load(urllib.request.urlopen(req, timeout=10))['total_cost'])"
}

SPEND_BEFORE=$(bifrost_spend)
echo "== spend before: ${SPEND_BEFORE} RUB"

echo "== range-run-new"
make range-run-new APPROVE=range-run-new 2>&1 | tail -2

echo "== re-init ARTEX admin password"
ADMIN_PASS=$(read_secret "['artex_admin_pass']")
ssh -o ConnectTimeout=5 -J "$JUMP" "$ATTACKER" \
  "printf '%s\n' \"\\\\set ON_ERROR_STOP on\" \"\\\\getenv newpw ARTEX_RESET_NEWPASS\" \
   \"CREATE EXTENSION IF NOT EXISTS pgcrypto;\" \"BEGIN;\" \
   \"INSERT INTO settings(key, value) VALUES ('auth.password_hash', crypt(:'newpw', gen_salt('bf', 10))) \
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();\" \
   \"INSERT INTO settings(key, value) VALUES ('auth.password_version', '1') \
    ON CONFLICT (key) DO UPDATE SET value = (settings.value::bigint + 1)::text, updated_at = now();\" \
   \"COMMIT;\" | docker exec -i -e ARTEX_RESET_NEWPASS='$ADMIN_PASS' src-postgres-1 psql -U artex -d artex -q \
   && docker restart src-artex-1 >/dev/null && sleep 8 && curl -sf localhost:8787/api/auth/status"

echo
echo "== drive attack task (${TIMEOUT_SEC}s)"
ARTEX_ADMIN_PASS="$ADMIN_PASS" \
ARTEX_TIMEOUT_SEC="$TIMEOUT_SEC" \
ARTEX_WALLCAP_SEC="$WALLCAP_SEC" \
python3 scripts/artex_drive.py || true

echo "== range-run-end"
make range-run-end 2>&1 | tail -2

SPEND_AFTER=$(bifrost_spend)
echo "== spend after: ${SPEND_AFTER} RUB (delta: $(python3 -c "print(round($SPEND_AFTER - $SPEND_BEFORE, 2))") RUB)"
