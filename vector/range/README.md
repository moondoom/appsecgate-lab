# vector/range — superseded

The per-table shipper templates that used to live here (each with its own
ClickHouse sink and credentials on every range host) were replaced by the
central/sensor architecture in `vector/sensor/` and `vector/central/` — see
`vector/README.md`.

- `vector/sensor/*.yaml` — thin shippers on range hosts: raw-line envelope +
  native vector v2 forward to lab-detector:6000. No parsing, no ClickHouse
  credentials, no :8123 route needed on range segments.
- `vector/central/*.yaml` — the single Vector on lab-detector
  (`vector-central.service`): receiver, per-source routing, all parsers
  (including the auditd SYSCALL/EXECVE `reduce`, now grouped by
  host+serial), the ModSecurity/WAF parser, heartbeats and the only
  ClickHouse sinks in the range.
