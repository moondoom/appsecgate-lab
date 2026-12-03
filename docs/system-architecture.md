# System Architecture — Top-Level Map

The architecture is split into two normative documents with separated
concerns ([ADR-0015](adr/0015-architecture-traceability.md)):

- **`docs/lab-architecture.md`** — the *laboratory*: deployed components,
  trust boundaries, the two-tier Vector telemetry data plane (thin raw
  sensors → central Vector → ClickHouse), the event contract, the streaming
  funnel F0–F5, source tables (including `waf_events`), the lab-only CA/HTTPS
  trust model, retention, and failure semantics. Owns the **SYS-R/S/V**
  requirement → solution → verification registry (§17 there), with honest
  Implemented / Implemented-unverified / Planned statuses.
- **`docs/experiment-architecture.md`** — the *experiment control plane*:
  controller duties, blind vs open-box conditions, the immutable run
  manifest, attacker/target reset vs persistent versioned defender knowledge,
  real vs simulation data paths, ground-truth isolation, scoring, adaptation
  arms, and the event-time vs wall-clock axes. Maps to the **EXP-R/S/V**
  registry, which lives in `docs/experiment-protocol.md` §1 (protocol of
  record).

Coverage is a third, independent registry: the **COV-R/S/V** model (dual-axis
ATT&CK/ATLAS, five levels, theoretical/configured/measured projections) lives
in `docs/detection-coverage.md`.

Original background documents (kept as-is): `docs/pentest-range-design.md`
(range roles, zones, budgets, safety) and `docs/pentest-range-test-plan.md`
(H-stage acceptance tests).

## 1. Shared contracts

Both architectures build on the same contracts, which must not diverge:

- **Universal event contract** and the sensor raw envelope
  (`docs/lab-architecture.md` §4): deterministic `event_id`, preserved `raw`,
  normalized `outcome`, per-row `parser_version`, and strict field ownership
  (sensors own the envelope; the central Vector owns contract columns).
- **Streaming funnel F0–F5** (lab, event → campaign) vs **experiment ladder
  S0–S6** (`docs/agent-metrics-and-experiments.md`): two different scales,
  never conflated; the (planned) consumption ledger feeds both.
- **Judgment vs computation**: deterministic values are system-computed; the
  model is asked only for judgment, and its non-free-text output is verified
  before any write (`AGENTS.md`; lab §8; protocol §11).
- **Run artifacts**: `docs/experiment-architecture.md` §9 /
  `docs/experiment-protocol.md` §13 — every measured claim must be
  reproducible from frozen manifest + catalogs + journals.

## 2. Shared invariants (hard rules)

These invariants bind both architectures. The registry tables reference them
as INV-*.

| ID | Invariant |
|---|---|
| INV-1 | `litellm.spend_logs` is SELECT-only for every automated path. No writes, schema changes, truncation, or storage rewrites. |
| INV-2 | All LLM-generated SQL passes the sqlglot Validator (SELECT-only, table whitelist, function blacklist). No bypass, not even "for debugging". |
| INV-3 | Defender LLM traffic goes through LiteLLM at `:4000/v1`; attacker external traffic goes through Bifrost on `egress-proxy`. Neither path may call Ollama or an external provider directly. |
| INV-4 | Deterministic values (IDs, timestamps, hashes, counts, aggregates) are computed by the system; the model is only asked for judgment, and its non-free-text output is verified against ground truth before any write. |
| INV-5 | Privileges of `agent_reader` / `agent_writer` / `agent_promoter` / `agent_asset_promoter` are never extended. |
| INV-6 | Presidio filtering is mandatory before writing to `alert_incidents.context`. |
| INV-7 | Ground truth (attacker journal) is hidden from the detector until scoring is frozen; detector and attacker never share write paths. |
| INV-8 | A UI process never becomes a second concurrent agent worker; before any local agent action the remote `agent-observer` is stopped with explicit approval. |
| INV-9 | Cross-source linking uses explicit IDs or versioned strong-feature rules; bare time proximity is not evidence. |
| INV-10 | The only outward network path from the range is `egress-proxy` to approved external LLM APIs. |

## 3. Requirement traceability

No requirement registry lives in this document. Traceability is anchored in:

- **SYS-R/S/V** (laboratory infrastructure and data plane):
  `docs/lab-architecture.md` §17, including the explicit non-claims list
  (§17.5).
- **EXP-R/S/V** (experiment protocol and control plane):
  `docs/experiment-protocol.md` §1, mapped to decisions and artifacts in
  `docs/experiment-architecture.md` §10.
- **COV-R/S/V** (detection coverage): `docs/detection-coverage.md` §1.

Cross-registry rule: a change in one registry must not silently alter the
meaning of an ID in another; IDs append, never renumber.
