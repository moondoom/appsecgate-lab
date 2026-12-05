# ADR-0019: Dry-Run Simulation Before Live Attacks

- Status: Accepted
- Date: 2026-12-04

## Context

Live ARTEX runs are expensive, slow, and difficult to repeat while debugging a
local defender model. Using them as the first model test confounds model behavior
with attacker variability, target state, and telemetry delivery. The experiment
protocol already requires replay, explicit time windows, dry-run writes, and
complete journals, but a small executable entry point was missing.

## Decision

Use fixture-level simulated events as the first defender-model debugging path.
The initial `agent simulate` / `make simulate` implementation sends an explicit
`as_of` and event list through LiteLLM, validates the returned verdict and
evidence IDs, scores against hidden fixture expectations, and writes a local
run journal.

The path must preserve these boundaries:

- expected verdicts, scenario IDs, and other ground truth are not prompt inputs;
- every cited evidence ID must belong to the exact journaled input set;
- deterministic values are system-computed, and unexpected model fields are
  rejected;
- no ClickHouse reads or writes, rule activation, target changes, ARTEX state,
  or production agent worker are involved;
- operational latency and token usage are recorded per run, while scenario time
  remains explicit data;
- local artifacts are gitignored and use pseudonyms only.

This fixture harness is an initial slice of the full replay protocol, not its
completion. Windowed ClickHouse replay, multi-stage campaigns, knowledge
carry-over, and resumable dry-run namespaces remain separate work.

## Consequences

Model and prompt regressions can be tested in seconds without attack cost or a
remote observer shutdown. A validated fixture run demonstrates contract
compatibility only; it does not establish detection precision, recall, or
quality on live attacks. Those claims still require repeated blind scenarios
and ground-truth-linked measurements.

## References

- `agent/src/agent/simulation.py`
- `scenarios/simulation/`
- `docs/simulation.md`
- `docs/experiment-protocol.md` §11
- [ADR-0017](0017-blind-replay-and-adaptation-measurement.md)
