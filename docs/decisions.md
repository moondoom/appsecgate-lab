# Decision Register

The authoritative architectural decisions are the English ADRs in
[`docs/adr/`](adr/README.md). This file is a compact category index and migration
map for the legacy numbered log. **Do not append new numbered prose entries.**
Create the next ADR instead and update this register.

Implementation state and verification evidence live in the normative
architecture and protocol documents. An `Accepted` ADR records a design choice;
it does not assert that every planned component is implemented or measured.
All listed ADRs are accepted except **ADR-0012 and ADR-0018, which are proposed
pending comparative and end-to-end validation**.

## Decisions by category

| Category | ADR | Durable decision | Legacy IDs |
|---|---|---|---|
| Engineering | [0001](adr/0001-development-and-security-workflow.md) | Locked uv tooling and MCP-only security checks | 1, 8, 9 |
| Core platform | [0002](adr/0002-defender-runtime-and-model-gateway.md) | LiteLLM-centered runtime and minimal service stack | 2, 6, 7, 11–15, 18, 21, 23, 30, 32, 33, 41 |
| Core platform | [0003](adr/0003-derived-events-and-proposal-storage.md) | Derived views and controlled proposal promotion | 3–5, 16–17, 22, 24–25, 26b–29b |
| Safety | [0004](adr/0004-data-safety-and-least-privilege.md) | Protected data, SQL validation, fixed privileges, approved remote operations | 20, 31 |
| Operations | [0005](adr/0005-operator-ui-and-dashboards.md) | Server-mediated operator UI and reproducible dashboards | 26a–29a, 34 |
| Range | [0006](adr/0006-range-topology-and-publication-boundary.md) | Isolated topology and pseudonymous publication | 35–36, 38–39, 62 |
| Range | [0007](adr/0007-reproducible-infrastructure-and-idempotent-deployment.md) | Terraform plus idempotent, closed-egress-aware Ansible | 37, 40, 51, 55–57, 59, 71 (deployment) |
| Attacker | [0008](adr/0008-attacker-egress-governance.md) | Authenticated and budgeted Bifrost egress | 42a, 49, 60 |
| Attacker | [0009](adr/0009-artex-attacker-source.md) | Pinned, hardened ARTEX fork | 42b, 43 |
| Telemetry | [0010](adr/0010-two-tier-telemetry-and-event-contract.md) | Thin sensors, central normalization, one ClickHouse writer | 44, 46, 67, 71 (Vector) |
| Telemetry | [0011](adr/0011-network-host-and-http-evidence.md) | Real streaming network, host, auth, and HTTP evidence | 45, 47–48, 50, 52 |
| Telemetry | [0012](adr/0012-https-waf-and-tls-fingerprints.md) | HTTPS WAF, controller-held CA, TLS fingerprints | 68–69, 71 (TLS/Suricata) |
| Experiments | [0013](adr/0013-experiment-run-lifecycle.md) | Clean attacker/target state and retained detector evidence | 53–54 |
| Detection | [0014](adr/0014-detection-bootstrap-and-private-policy.md) | Rule bootstrap, private reference data, measured noise reduction | 58, 61, 63 |
| Architecture | [0015](adr/0015-architecture-traceability.md) | Separate normative contracts and stable traceability IDs | 64, 70 |
| Coverage | [0016](adr/0016-deterministic-detection-coverage.md) | Deterministic category-based ATT&CK/ATLAS coverage | 65 |
| Experiments | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | Blind replay and two-axis adaptation measurement | 66 |
| Range | [0018](adr/0018-scenario-driven-target-fixture.md) | **Proposed:** scenario-driven instrumented target fixture | — |
| Experiments | [0019](adr/0019-dry-run-simulation-before-live-attacks.md) | Dry-run fixture simulation before live attacks | — |

For duplicate legacy numbers, `a` is the first occurrence and `b` is the second.
Legacy number 10 was absent.

## Retired or superseded legacy proposals

These entries have no independent current meaning. Their replacements are linked
above; the detailed old narrative is intentionally not preserved as current
guidance.

| Legacy ID | Disposition |
|---|---|
| 2 | Unimplemented OTel export replaced by direct LiteLLM spend telemetry; OTel later removed by 32 → ADR-0002 |
| 7 | MVP embedding deferral was a historical planning note, not a durable architecture decision |
| 8 | Local scanner allowlist retired with the MCP-only policy → ADR-0001 |
| 19 | Specific unavailable-model workaround retired; models and fallbacks are manifest inputs → ADR-0002 |
| 33 | Optional n8n profile superseded by complete n8n removal in 41 → ADR-0002 |
| 42a | File-only Bifrost configuration superseded by SQLite governance and mandatory authentication in 60 → ADR-0008 |
| 42b | Internal ARTEX backup as deployable source superseded by the pinned hardened fork in 43 → ADR-0009 |
| 45 | nfcapd/cron flow export superseded by streaming GoFlow2 in 50 → ADR-0011 |
| 48 | Initial nginx ownership model superseded by container-compatible permissions in 52 → ADR-0011 |
| 64 | Amended by the final lab/experiment split in 70 → ADR-0015 |
| 67 | Supersedes all per-host ClickHouse sink deployment guidance → ADR-0010 |

Other superseded implementation details are represented only by their final ADR;
for example, apt cache behavior follows 57+59, and Bifrost container recreation
follows 49+60.

## Documentation ownership

- **Why:** `docs/adr/*.md`.
- **Current contracts and traceability:** `docs/system-architecture.md`,
  `docs/lab-architecture.md`, `docs/experiment-architecture.md`,
  `docs/experiment-protocol.md`, and `docs/detection-coverage.md`.
- **Operational procedures:** `docs/local-debugging.md`, `docs/spend-logs.md`,
  `ansible/README.md`, `terraform/README.md`, and `vector/README.md`.
- **Background and acceptance:** `docs/pentest-range-design.md` and
  `docs/pentest-range-test-plan.md`.
