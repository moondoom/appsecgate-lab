# ADR-0012: HTTPS WAF, Lab-Only CA, and TLS Fingerprints

- Status: Proposed
- Date: 2026-12-03
- Legacy decisions: 68–69, TLS/Suricata parts of 71

## Context

HTTP-only target edges omit realistic TLS metadata and prevent representative
HTTPS attacks. Attackers should validate certificates rather than disable
verification. The detector also needs WAF verdicts and client/server TLS
fingerprints, not just access-log status codes.

## Decision

- Expose only the ModSecurity CRS WAF on HTTPS `:443` and the nginx balancer on
  HTTP `:80` at each target edge. Keep application and database ports internal
  to the target container network.
- Generate a lab-only root CA in the gitignored controller runtime. Keep the CA
  private key on `range-controller`; targets receive only leaf keys and
  certificates.
- Build thin ARTEX-derived images, including dynamic workers and egress helpers,
  that add only the public lab root CA to their trust stores. Certificate
  verification remains enabled.
- Ship ModSecurity JSON audit records through central Vector into
  `security_logs.waf_events`, with deterministic transaction-based event IDs,
  rule IDs, status, anomaly data, and intervention semantics. Clearly mark an
  intervention inferred from HTTP 403 rather than emitted natively.
- Pin Suricata 8.0.8 from the official OISF major-series PPA and emit alert,
  anomaly, HTTP, DNS, TLS, and SSH records. Enable extended TLS fields and
  JA3/JA4 support.
- Normalize SNI, TLS version, JA3/JA3S, and JA4. Pass JA4S through only when the
  sensor emits it; never invent an absent fingerprint. Suricata 8 owns its
  updater and log/config group rather than using a conflicting standalone
  updater package.

## Acceptance gate

The current deployment is a test implementation, not an accepted architecture.
Before accepting or replacing this proposal:

- compare the operational cost of the lab CA and derived ARTEX images with
  simpler trust-distribution alternatives;
- test direct and dynamic-worker HTTPS access, certificate verification,
  rotation, rebuilds, and failure on an untrusted chain;
- verify WAF transaction/rule/intervention evidence for allowed and blocked
  requests, including cases where inference from HTTP 403 is misleading;
- measure JA3/JA3S/JA4 availability and usefulness across the actual attacker
  tooling, including absent JA4S and parser edge cases;
- confirm that backend ports remain unreachable and that no CA private key or
  provider credential enters target or attacker images.

## Consequences

If accepted, HTTPS attacks traverse a realistic, verifiable trust path and
produce WAF and fingerprint evidence. Controller CA-key protection is a hard
boundary. WAF delivery verification demonstrates ingestion only; measured
technique or prevention coverage still requires executed, ground-truth-linked
tests. A more convenient validated alternative may supersede this proposal.

## References

- `ansible/roles/tls_material/`
- `ansible/roles/targets/`
- `ansible/roles/attacker/templates/Dockerfile.range-ca.j2`
- `vector/central/modsec_waf.yaml`
- `vector/central/suricata_eve.yaml`
- `clickhouse/init/09_range_sources.sql`
- `docs/lab-architecture.md` §2.2–2.3
