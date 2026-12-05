# Architecture Decision Records

Architecture Decision Records (ADRs) capture **why** a durable design choice was
made. Normative architecture, protocol, and coverage documents describe **what**
the system must do; operational guides describe **how** to run it. Do not duplicate
those details in ADRs.

## Rules

- Write every ADR and all related documentation in English.
- Use the next free four-digit number and `NNNN-short-title.md`; never reuse or
  renumber an ID.
- Start with `Status`, `Date`, `Context`, `Decision`, and `Consequences`.
- Use `Accepted`, `Proposed`, `Superseded`, or `Retired` as the status.
- Clarify an accepted ADR without changing its meaning. For a changed decision,
  add a new ADR and link both records through `Supersedes` / `Superseded by`.
- Keep implementation and deployment status in the normative documents, not in
  the ADR status.
- Record only portable facts and pseudonyms. Real inventory, addresses,
  credentials, and secrets remain in gitignored operator files.
- Update `docs/decisions.md` and affected requirement traceability matrices when
  adding or superseding an ADR.

## Template

```markdown
# ADR-NNNN: Title

- Status: Proposed
- Date: YYYY-MM-DD

## Context

What forces and constraints require a decision?

## Decision

What is the durable choice and its scope?

## Consequences

What becomes easier, harder, or explicitly out of scope?

## References

Links to requirements, implementation, and verification.
```

## Index

### Engineering and core platform

| ADR | Decision |
|---|---|
| [0001](0001-development-and-security-workflow.md) | Locked Python tooling and MCP-only security checks |
| [0002](0002-defender-runtime-and-model-gateway.md) | LiteLLM-centered runtime and minimal service stack |
| [0003](0003-derived-events-and-proposal-storage.md) | Derived views and controlled proposal promotion |
| [0004](0004-data-safety-and-least-privilege.md) | Data safety, SQL validation, and operational privileges |
| [0005](0005-operator-ui-and-dashboards.md) | Server-mediated operator UI and reproducible dashboards |

### Range deployment

| ADR | Decision |
|---|---|
| [0006](0006-range-topology-and-publication-boundary.md) | Isolated range topology and pseudonymous publication |
| [0007](0007-reproducible-infrastructure-and-idempotent-deployment.md) | Terraform plus idempotent, closed-egress-aware Ansible |
| [0008](0008-attacker-egress-governance.md) | Bifrost as the authenticated attacker egress chokepoint |
| [0009](0009-artex-attacker-source.md) | Pinned ARTEX fork as the attacker implementation |
| [0010](0010-two-tier-telemetry-and-event-contract.md) | Two-tier Vector transport and central event normalization |
| [0011](0011-network-host-and-http-evidence.md) | Streaming network, host, authentication, and HTTP evidence |
| [0012](0012-https-waf-and-tls-fingerprints.md) | **Proposed:** HTTPS WAF, lab-only CA, and TLS fingerprints |
| [0013](0013-experiment-run-lifecycle.md) | Clean attack state with retained detector evidence |
| [0014](0014-detection-bootstrap-and-private-policy.md) | Reproducible detection bootstrap and private policy data |

### Architecture and experiment method

| ADR | Decision |
|---|---|
| [0015](0015-architecture-traceability.md) | Separate architecture contracts with stable traceability IDs |
| [0016](0016-deterministic-detection-coverage.md) | Category-based ATT&CK/ATLAS coverage with measured evidence |
| [0017](0017-blind-replay-and-adaptation-measurement.md) | Blind replay and two-axis adaptation measurement |
| [0018](0018-scenario-driven-target-fixture.md) | **Proposed:** scenario-driven instrumented target fixture |
| [0019](0019-dry-run-simulation-before-live-attacks.md) | Dry-run simulation before live attacks |
