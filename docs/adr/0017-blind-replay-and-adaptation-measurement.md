# ADR-0017: Blind Replay and Two-Axis Adaptation Measurement

- Status: Accepted
- Date: 2026-12-03
- Legacy decision: 66

## Context

The experiment must measure whether and how quickly the defender closes real
gaps, not whether it memorized a known playbook. Mixing scenario timestamps with
operational time produces meaningless durations, and ground-truth-seeded
adaptation would overstate blind performance.

## Decision

- Freeze a content-hashed manifest before each series. Pin code, prompts, models,
  rules, parsers, catalogs, images, budgets, seeds, windows, state, and write
  targets.
- Keep attacker/target reset separate from persistent, versioned defender
  knowledge. Support a cold-start arm and record knowledge diffs and every human
  hint.
- Hide attacker, gateway, and controller ground truth until scoring freeze.
  Register open-box conditions separately as ceiling measurements and never merge
  them with blind results.
- Support real-time and accelerated replay over explicit `[window_start, as_of]`
  windows. Replay must not read wall-clock time or future events, sleep in real
  time, write production rules/assets, or rebill completed LLM calls.
- Classify gaps as `visibility`, `parser`, `linking`, `atomic_detection`,
  `triage`, `episode`, or `prevention`. A fix must address the recorded class.
- Measure scenario event time T0→T6 separately from operational wall time
  W0→W5/WT. Split wall time into machine-active, queue, and human-review
  components; retain terminal failures and wasted cycles.
- Require held-out novel variants plus regression and false-positive gates.
  Closing only the original replayed step is memorization, not adaptation.
- Journal exact LLM input IDs, outputs, validation, costs, stage outcomes, and
  terminal states. Publish only reproducible aggregates and sanitized IDs.

## Consequences

Adaptation claims require substantially more instrumentation than the current
single-run observer loop; planned capabilities are not reported as shipped.
The protocol makes blind results slower to obtain but prevents leakage,
post-hoc tuning, and selective omission of failed attempts.

## References

- `docs/experiment-architecture.md`
- `docs/experiment-protocol.md`
- `docs/agent-metrics-and-experiments.md`
- [ADR-0013](0013-experiment-run-lifecycle.md)
- [ADR-0016](0016-deterministic-detection-coverage.md)
