# ADR-0018: Scenario-Driven Instrumented Target Fixture

- Status: Proposed
- Date: 2026-12-04

## Context

Juice Shop is a useful control target but is comparatively heavy, widely known to
attacker agents, and covered by many existing playbooks. The current deployment
also lacks application and database telemetry, so replacing one familiar
vulnerable application with another would not close the main evidence gap.
Changing the target and the defender model in the same experiment would mix two
independent variables.

## Decision

For the next target iteration, prefer a small scenario-driven application with
explicit, versioned vulnerabilities and first-class application, authentication,
and database audit logs. Keep the existing Juice Shop deployment as a control
until a replacement demonstrates telemetry and scenario parity.

The replacement candidate must be evaluated against:

- memory and CPU fit within the existing range budget;
- deterministic startup, reset, seeded identities, and run-scoped markers;
- scenario coverage for web exploitation, authentication abuse, SSRF, business
  operations, data access, and post-exploitation evidence;
- structured app/auth/DB logs with stable request, principal, and transaction
  identifiers suitable for the common event contract;
- no direct backend or database exposure outside the WAF/balancer edge;
- pinned image provenance and vulnerability documentation without embedding
  real infrastructure or secrets.

Target selection, implementation, and acceptance testing remain open. This ADR
does not authorize replacing the deployed fixture or changing the experiment
baseline mid-series.

## Consequences

A purpose-built target can reduce incidental resource use and public-playbook
familiarity while closing the current `APP_LOG` visibility gap. It also creates
a maintenance burden and a risk of unrealistic, detector-friendly fixtures.
Juice Shop remains useful as an independent control and regression target;
measured comparisons must use the same defender model, scenarios, and frozen
rules.

## References

- `docs/detection-coverage.md` §3
- `docs/lab-architecture.md` §2–3
- `scenarios/range/`
- `ansible/roles/targets/`
- [ADR-0017](0017-blind-replay-and-adaptation-measurement.md)
