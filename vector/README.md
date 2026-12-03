# Vector central/sensor architecture

Range telemetry is a two-tier Vector pipeline (pinned Vector 0.51.0):

```
range hosts (sensors)                lab-detector (central)
file/journald/syslog sources         vector v2 receiver :6000
  -> envelope remap (raw +             -> route by .source
     source_host/zone/file/              -> per-source parsers (typing,
     journal timestamp)                     filtering, auditd reduce,
  -> vector sink, native v2,                WAF/modsec, TLS/JA3 fields)
     disk buffer + acks,               -> enrich_* pass-through hooks
     ~2 s batches                    -> ClickHouse sinks (only place
sensors: NO ClickHouse credentials        with credentials)
```

The sensor–central link is the native vector v2 protocol on TCP 6000 with
end-to-end acknowledgements (enabled sink-side in `sensor/forward.yaml`).
The router reaches lab-detector directly over base-net; targets forward via
the router's nftables rule for detector:6000. Range segments have no route
to ClickHouse :8123 and no credentials for it.

## Envelope contract (sensor -> central)

| Field | Meaning |
| :--- | :--- |
| `raw` | original log line, untouched |
| `source` | routing key: `suricata_eve`, `network_flow`, `firewall`, `http_access`, `app_auth`, `auth_journald`, `host_container`, `auditd_raw`, `waf`, `heartbeat` |
| `source_host` | sensor identity — preserved, never overwritten centrally |
| `zone` | range zone (may be empty; flow zone is derived from the file name) |
| `file` | source file path |
| `source_ts` | source-side timestamp (journald / file read time) |
| `sensor_time` | sensor ingest timestamp (heartbeat_time) |

Types survive the native protocol (timestamps stay timestamps).

## Files

`sensor/` (deployed to range hosts; `forward.yaml` always included):

| Config | Source | `source` key |
| :--- | :--- | :--- |
| `suricata_eve.yaml` | `/var/log/suricata/eve.json` | `suricata_eve` |
| `flow_logs.yaml` | `/var/log/flow/*.jsonl` (GoFlow2) | `network_flow` |
| `http_access.yaml` | `/var/log/nginx/access.json` | `http_access` |
| `modsec_audit.yaml` | `/var/log/nginx/modsec_audit.log` | `waf` |
| `auditd_execve.yaml` | `/var/log/audit/audit.log` (raw text) | `auditd_raw` |
| `auth_journald.yaml` | journal `ssh.service`/`sshd.service` | `auth_journald` |
| `firewall_syslog.yaml` | UDP syslog (`FIREWALL_SYSLOG_PORT`) | `firewall` |
| `app_auth.yaml` / `host_container.yaml` | generic JSON emitters | `app_auth` / `host_container` |
| `heartbeats.yaml` | `internal_metrics` (uptime gauge) | `heartbeat` |

`central/` (deployed to lab-detector only, `vector_mode=central`):

| Config | Role |
| :--- | :--- |
| `receiver.yaml` | vector v2 source on 0.0.0.0:6000 + `route_source` by envelope `.source` |
| `suricata_eve.yaml` | all EVE types (alert/anomaly/http/dns/tls/ssh); TLS rows extract `tls_sni`, `tls_version`, `ja3_hash`, `ja3_string`, `ja3s_hash`, `ja3s_string`; `ja4_hash`/`ja4s_hash` only when the sensor Suricata emits them (Nullable, NULL otherwise) |
| `modsec_waf.yaml` | ModSecurity JSON audit log -> `waf_events` (transaction_id, rule_ids, message, anomaly_score, intervention, method/path/status_code/user_agent); missing optional fields fall back to table defaults, never invented |
| `auditd_execve.yaml` | SYSCALL/EXECVE `reduce` grouped by `(source_host, serial)`, hex argv decode |
| `heartbeats.yaml` | heartbeat envelopes -> `source_heartbeats` |
| `flow_logs`, `firewall_syslog`, `http_access`, `app_auth`, `auth_journald`, `host_container` | parsers for the remaining tables |

Every parser: deterministic `event_id` (record ID when present, else content
SHA-1), original line in `raw`, `parser_version` per row (in-file constant,
env-overridable via `VECTOR_PARSER_VERSION`). Bad JSON / unparseable
timestamps abort the remap and are dropped with a Vector error metric —
never silently re-timestamped. Unrouted envelopes land in
`route_source._unmatched` and are dropped.

Each parsed pipeline ends in an `enrich_*` pass-through remap before the
sink — the designated hook for future lookup enrichment (e.g. Vector
enrichment tables); adding one never requires restructuring.

## Deployment (ansible/roles/vector_shipper)

One role, two modes (`vector_mode`, default `sensor`):

- `sensor`: configs from `vector/sensor/`, config dir `/etc/vector`, data
  dir `/var/lib/vector`, unit `vector.service`, env `/etc/default/vector`.
  Env: `VECTOR_CENTRAL_ADDRESS`, `VECTOR_CENTRAL_PORT`,
  `VECTOR_SOURCE_HOST`, `VECTOR_SOURCE_ZONE`, `VECTOR_HEARTBEAT_SOURCE`.
- `central` (lab-detector only): configs from `vector/central/`, config dir
  `/etc/vector-central`, data dir `/var/lib/vector-central`, unit
  `vector-central.service`, env `/etc/default/vector-central` — the only env
  file carrying `VECTOR_CH_USER`/`VECTOR_CH_PASSWORD`/`CLICKHOUSE_HOST`.

The ClickHouse sink **drops** user/password embedded in the endpoint URL, so
credentials use the structured `auth: {strategy: basic, user, password}`
block; values come from the environment, never from the config files.

## Verification status

`vector validate --skip-healthchecks` passes for both config dirs under
Vector 0.51.0 (2026-12-03). An end-to-end local run (real sensor Vector ->
real central Vector -> fake ClickHouse HTTP capture) confirmed parsed rows
for suricata alert/tls(JA3)/http, network_flow (zone from file name),
http_access, auditd execve (SYSCALL+EXECVE reduce), waf_events (rule IDs,
intervention, UA; malformed-timestamp record dropped) and
source_heartbeats.

Known warning: the UDP `firewall_syslog` source cannot honour
acknowledgements (UDP has no ack path); file/journald sources are fully
ack-covered.
