# ADR-0016: Category-Based ATT&CK/ATLAS Coverage with Measured Evidence

- Status: Accepted
- Date: 2026-12-03
- Legacy decision: 65

## Context

A product or rule inventory cannot answer what the architecture could detect,
what is configured, or what actually detected an executed technique. Counting
overlapping rules inflates results, and model-generated coverage claims are not
reproducible evidence.

## Decision

- Evaluate versioned MITRE ATT&CK and ATLAS technique catalogs. ATLAS IDs require
  a pinned upstream mapping; unresolved candidates do not enter ATLAS
  denominators. OWASP remains a secondary risk crosswalk.
- Bind techniques to observables, abstract detection categories, and source
  categories rather than vendor products. Express alternative minimum evidence
  paths as deterministic DNF-like expressions.
- Report five independent levels: visibility, atomic detection, triage, episode
  reconstruction, and prevention. Success at one level does not imply another.
- Keep theoretical, configured, and measured projections separate. Measured
  coverage requires executed evidence joined to frozen ground truth by explicit
  IDs or versioned strong-feature rules.
- Use only `NOT_APPLICABLE`, `NOT_TESTED`, `NOT_COVERED`, `PARTIAL`, and
  `COVERED`, with the normative decision rules in the coverage document.
- Deduplicate credit by technique and ground-truth step before aggregation.
  Report denominators, confidence degradation, unavailable sources, ambiguity,
  and non-scorable items explicitly.
- Compute all coverage values in system code from content-hashed catalogs,
  rules, scenarios, manifests, and journals. An LLM may explain results but may
  not create or adjust them.

## Consequences

Coverage exposes sensor gaps separately from missing rules and does not reward
rule count or delivery alone. The model requires versioned machine-readable
inputs and deterministic scoring code before numerical claims are valid.

## References

- `docs/detection-coverage.md`
- `scenarios/range/`
- `rules/static/`
- `docs/lab-architecture.md` §3
- [ADR-0017](0017-blind-replay-and-adaptation-measurement.md)
