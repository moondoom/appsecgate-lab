# Vector range templates

These are **templates**, not the deployed config. The deployed
`vector/vector.yaml` remains the only active pipeline (local audit.log
collection). Each template here is a self-contained Vector config that a
target-side shipper (on a range sensor, firewall collector, or proxy host)
would run with environment placeholders substituted at deploy time.

## Templates and their tables

| Template | Target table | Source |
| :--- | :--- | :--- |
| `suricata_eve.yaml` | `suricata_eve_events` | file `/var/log/suricata/eve.json` |
| `firewall_syslog.yaml` | `firewall_events` | UDP syslog listener |
| `http_access.yaml` | `http_access_events` | file `/var/log/nginx/access.json` |
| `flow_logs.yaml` | `network_flows` | file `/var/log/flow/flows.json` (external collector output) |
| `app_auth.yaml` | `app_auth_events` | file `/var/log/app/auth.json` |
| `auth_journald.yaml` | `app_auth_events` | systemd journal, ssh unit (auth results only) |
| `host_container.yaml` | `host_container_events` | file `/var/log/host/events.json` |
| `auditd_execve.yaml` | `host_container_events` | file `/var/log/audit/audit.log` (auditd text) |
| `heartbeats.yaml` | `source_heartbeats` | Vector `internal_metrics` |

## Deployed topology (ansible/roles/vector_shipper)

Each host group deploys a subset (`vector_configs` in group_vars); the role
removes configs not in the list:

- `router` (range-router): `suricata_eve`, `flow_logs`, `heartbeats`.
  softflowd exports NetFlow v9 to one local GoFlow2 collector per range
  interface (netflow://127.0.0.1:2055-2057); each `goflow2-<zone>` unit
  streams JSONL straight to `/var/log/flow/<zone>.jsonl` (systemd
  `StandardOutput=append:`), and Vector takes the zone from the file name.
  Vector 0.51 has no `netflow` source (verified with `vector list`), hence
  the external streaming collector.
- `targets` (target-a, target-b): `http_access`, `auditd_execve`,
  `auth_journald`, `heartbeats`. `app_auth.yaml` and `host_container.yaml`
  stay generic templates for JSON-emitting apps; on the range targets the
  real emitters are auditd (text) and sshd (journal), covered by the two
  dedicated templates. The shipper user is in `adm` (audit.log,
  /var/log/nginx) and `systemd-journal` (journald source).

`auditd_execve.yaml` merges the SYSCALL/EXECVE line pair of each audit event
with the `reduce` transform (group by audit serial, 3 s expiry) and decodes
auditd's hex-encoded argv values (base16, even length, >= 6 chars) so
reverse-shell indicators hidden by hex encoding still match rule 14.

Every event template preserves the original input line in `raw` (captured
before any remap mutation) and builds a deterministic `event_id` (source +
content SHA-1, or the record's own request/flow/event ID when present), so
re-ingested duplicates land on the same ID. Every shipper also runs
`heartbeats.yaml` with `VECTOR_HEARTBEAT_SOURCE` set to a value matching a
row in `security_logs.range_expected_sources`, so rule 18 sees a live
heartbeat per expected source.

Records with malformed JSON or unparseable timestamps fail the remap and
are dropped with a Vector error metric — timestamps are never silently
substituted with `now()`.

## Placeholders and pseudonyms

- `${CLICKHOUSE_HOST}`, `${VECTOR_CH_USER}`, `${VECTOR_CH_PASSWORD}` —
  ClickHouse sink target. The shipper authenticates as the ClickHouse user
  `vector`, which has INSERT-only grants on the range tables (see
  `clickhouse/init/02_users.sql`). Reference tables
  `range_allowed_flows` / `range_expected_sources` are operator-populated
  configuration and intentionally not granted to the shipper. Populate exact
  flow tuples at deployment; set `suppress_beaconing=true` only for routine
  telemetry destinations, never for a scenario C2 allowance. Never hardcode
  credentials or internal addresses in these files.
- `${VECTOR_SOURCE_HOST}`, `${VECTOR_SOURCE_ZONE}` — logical identity of the
  shipping host and range zone. `VECTOR_SOURCE_ZONE` is required
  (`get_env_var!`, fail-fast at runtime if unset); `VECTOR_SOURCE_HOST` has
  a pseudonym fallback. All host names in the templates
  (`range-sensor-01`, `range-fw-01`, `range-proxy-01`, `range-flow-col-01`,
  `range-app-01`, `range-host-01`) are pseudonyms.
- `${VECTOR_PARSER_VERSION}` — bump on every parser change; stored per row so
  detections can distinguish old-parser evidence.
- `${VECTOR_HEARTBEAT_SOURCE}` — logical source name for the heartbeat row.
- `${FIREWALL_SYSLOG_PORT}` — UDP listen port for firewall syslog.

## Sink authentication

Vector's `clickhouse` sink **drops** user/password query parameters embedded
in the endpoint URL (requests silently fall back to the `default` user), so
credentials use the structured `auth` block instead:

```yaml
auth:
  strategy: basic
  user: ${VECTOR_CH_USER}
  password: ${VECTOR_CH_PASSWORD}
```

Values still come from the environment, never from the config file.

## Coverage notes

- `flow_logs.yaml` expects JSON lines from an external collector; the file
  path is a deployment placeholder. The collector should emit `src_zone`
  (`attacker-vlan`, `target-a-vlan`, or `target-b-vlan`) based on the input
  interface. `VECTOR_SOURCE_ZONE` is only a fallback for a single-zone
  collector. Exact exported destination addresses are inserted into the
  private `range_allowed_flows` policy at deployment.
- Application/auth and host/container events likewise assume target-side
  JSON emitters; no Vector transform here invents fields the sources do not
  emit. The app/auth, host/container, and flow remaps normalize raw outcomes
  to `success`, `failure`, `alert`, or `unknown`, matching the Python contract. `agent/src/agent/range_normalize.py` provides the record-level
  contract helpers (timestamp parsing, outcome mapping, deterministic IDs,
  evidence sanitization) for emitters that want the same semantics.

## Verification status

All seven templates pass `vector validate` (with `--skip-healthchecks`,
since the placeholder sink endpoint cannot resolve during validation) under
**Vector 0.51.0**
(`/tmp/vector-0.51.0/vector-x86_64-unknown-linux-gnu/bin/vector`) on
2026-12-02, using the env vars documented above. Configs use only documented
Vector features (`file`, `syslog`, `internal_metrics`, `remap`, `filter`,
`clickhouse` sink with `skip_unknown_fields: true`) and VRL stdlib functions
(`parse_json!`, `parse_timestamp!`, `parse_key_value`, `to_string`,
`to_int`, `sha1`, `join!`, `truncate`, `exists`, `get_env_var`).

Deployment compatibility still required: re-run the same validation against
the Vector version actually deployed on each shipper before rollout —
VRL fallibility checks differ between versions.

Validation caveat: `vector validate` checks config and VRL compilation, not
runtime behavior. The `%+` timestamp format expects RFC 3339/ISO 8601 with
colon-separated offsets; emitters producing other formats must either
normalize upstream or adjust the format token.
