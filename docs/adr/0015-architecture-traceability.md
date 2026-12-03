# ADR-0015: Separate Architecture Contracts with Stable Traceability IDs

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 64, 70

## Context

A single design document mixed deployed infrastructure, target behavior, and
unscored experiment aspirations. Telemetry edits could silently change experiment
semantics, and implementation status was difficult to distinguish from measured
results.

## Decision

- `docs/system-architecture.md` is the concise top-level map and owns shared
  invariants INV-*.
- `docs/lab-architecture.md` owns the laboratory and data plane, including the
  SYS requirement/solution/verification registry.
- `docs/experiment-architecture.md` owns the control plane and maps it to the
  EXP registry in `docs/experiment-protocol.md`, which remains the procedural
  protocol of record.
- `docs/detection-coverage.md` owns the independent COV registry and coverage
  semantics.
- Keep stable SYS/COV/EXP requirement, solution, and verification IDs. Append
  new IDs; never renumber or change an existing ID's meaning. A change in one
  registry must not silently alter another.
- Record durable choices in `docs/adr/` and link them from traceability tables.
  Architecture documents own current behavior and status; ADRs own rationale and
  supersession history.
- Keep the original range design and H-stage test plan as background and
  acceptance references, not duplicates of the normative registries.

## Consequences

Requirement → decision → artifact → verification chains remain navigable across
independent changes. The split adds cross-references that must be maintained,
but prevents deployment facts and experiment scoring rules from drifting
implicitly.

## References

- `docs/system-architecture.md`
- `docs/lab-architecture.md`
- `docs/experiment-architecture.md`
- `docs/experiment-protocol.md`
- `docs/detection-coverage.md`
- `docs/adr/README.md`
