# ADR-0014: Reproducible Detection Bootstrap and Private Policy Data

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 58, 61, 63

## Context

A deployed telemetry stack without loaded rules produces no detections. Empty
network reference tables can also flood the incident stream, while indiscriminate
sensor filtering can hide attack evidence. Real allowed-flow tuples and expected
source mappings are private deployment data and cannot be hard-coded publicly.

## Decision

- Deploy and load static rules through the detector Ansible role after the
  schema and gateway are ready. Local rule-loading commands for another stand
  are not the range deployment path.
- Populate `range_allowed_flows` and `range_expected_sources` from private
  operator configuration before enabling dependent rules. Restore them after a
  full detector rebuild; do not commit their real tuples.
- Keep rule 17 focused on registered destinations and ignore ephemeral response
  ports. Keep incident dispositions on their supported mutation path rather than
  inserting duplicate terminal rows.
- Reduce idle noise centrally: retain Suricata alert/anomaly and contractually
  required protocol records, while dropping verified sshd re-exec, loopback
  health checks, and sessionless non-execve audit noise. Do not drop sessionless
  execve evidence.
- Measure and freeze an idle baseline before attack series. Tune thresholds only
  within the registered development process; do not treat filtering as improved
  detection unless recall gates also pass.
- Keep range event retention separate from the protected LiteLLM source and from
  the run-reset operation.

## Consequences

Detection bootstrap is repeatable without exposing real network policy. Noise
reduction remains reviewable and deliberately partial. Missing private policy
is an explicit initialization failure or coverage limitation, not permission to
invent public defaults.

## References

- `ansible/roles/detector/`
- `rules/static/`
- `vector/central/`
- `docs/lab-architecture.md` §5, §14–15
- `docs/experiment-protocol.md` §5
- [ADR-0010](0010-two-tier-telemetry-and-event-contract.md)
