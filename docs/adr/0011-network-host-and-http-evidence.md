# ADR-0011: Streaming Network, Host, Authentication, and HTTP Evidence

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 45, 47–48, 50, 52

## Context

Detection rules initially referenced files and protocols with no real producer.
Batch NetFlow conversion delayed evidence and proved fragile. Synthetic fixture
writers would make detection results misleading, while Vector 0.51 has no native
NetFlow source.

## Decision

- Export router flows with softflowd to pinned, checksum-verified GoFlow2
  collectors, one per range interface. Stream JSONL directly to files tailed by
  the Vector sensor; do not use nfcapd rotation, cron conversion, or simulated
  flow events.
- Collect real target host evidence from auditd. Merge SYSCALL and EXECVE by
  host and audit serial centrally, decode supported hex arguments, and retain
  sessionless execve events because reverse shells may have no login session.
- Parse real sshd accepted/failed authentication records from journald. Generic
  app-auth and host-container templates remain optional and are not presented
  as deployed sources without a producer.
- Configure nginx balancer and WAF containers to write JSON access logs to a
  shared host directory using the central parser's field contract. Deploy file
  ownership and permissions compatible with the container's actual UID/GID and
  the sensor's read access.
- Treat absent application and firewall sources as explicit coverage gaps, not
  as empty evidence produced by placeholders.
- Revisit the GoFlow2 companion collector only during a deliberate Vector or
  flow-pipeline upgrade; do not claim native Vector NetFlow support.

## Consequences

Current detections consume real streaming evidence with no synthetic writer in
the detection path. GoFlow2 adds a pinned router component, and auditd argument
coverage remains bounded by the parser contract. Product replacements may change
parsers but must not change the normalized event schema.

## References

- `ansible/roles/router/`
- `ansible/roles/targets/`
- `vector/sensor/`
- `vector/central/`
- `docs/lab-architecture.md` §3–4
- `docs/detection-coverage.md` §3
