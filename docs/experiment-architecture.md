# Experiment Architecture — Control Plane

Normative description of the **experiment control plane**: how experiment
runs are controlled, isolated, blinded, scored, and measured for adaptation.
It covers *how the laboratory is used as an experiment instrument*, not the
laboratory itself: components, trust boundaries, telemetry transport, and
detection pipelines are owned by `docs/lab-architecture.md`.
`docs/system-architecture.md` is the top-level map linking the two and holds
the shared invariants (INV-*).

This document does **not** duplicate the procedural protocol: it maps the
control plane onto the stable requirement/solution/verification registry
(`EXP-R-*` / `EXP-S-*` / `EXP-V-*`) defined in
`docs/experiment-protocol.md` §1, which remains the protocol of record.
Coverage IDs (`COV-*`) live in `docs/detection-coverage.md`; infrastructure
IDs (`SYS-*`) in `docs/lab-architecture.md` §17.

---

## 1. Scope and separation from the laboratory

| | Lab architecture (`docs/lab-architecture.md`) | Experiment architecture (this document) |
|---|---|---|
| Question | What is deployed, where, with which trust boundaries? | How is a run controlled, blinded, reset, scored? |
| Timebase | Continuous operation of the stand | Discrete runs/series with frozen manifests |
| Data | Telemetry pipeline F0–F5 (data plane) | Journals, manifests, labels, scoring (control plane) |
| Registry | SYS-R/S/V | EXP-R/S/V (protocol §1), COV-R/S/V |
| State | Persistent detector tables, retained evidence | Attacker/target reset per run; defender knowledge persists versioned |

The split exists so that a change in *what is deployed* (a new sensor, a new
table) never silently rewrites *how experiments are judged*, and vice versa
([ADR-0010](adr/0010-two-tier-telemetry-and-event-contract.md) and
[ADR-0015](adr/0015-architecture-traceability.md)).

---

## 2. Controller and conditions

**`range-controller`** is the experiment orchestrator (lab role in
`docs/lab-architecture.md` §2): it freezes manifests, drives the seeded
scenario schedule, owns the ground-truth journals' release timing, and
enforces stop conditions. Its experiment-side obligations are EXP-R-001
(manifest), EXP-R-002 (no future/GT data to the defender), EXP-R-006 (blind
ground truth).

Two mutually exclusive conditions (protocol §8):

- **Blind** — the default measured condition. The defender sees only its own
  telemetry and derived signals; ground truth stays attacker-side until
  scoring freeze (INV-7, EXP-R-006).
- **Open-box** — a separately registered ceiling condition: the defender (or
  the adaptation loop) is fed attacker prompts/tools or a GT-seeded gap feed.
  Open-box results are flagged `open_box_ceiling`, compared only against
  other open-box rows, and never merged into blind-run statistics
  (protocol §10.3–10.4).

## 3. Run manifest and state model

- **Immutable run manifest** (EXP-R-001 / EXP-S-001 / EXP-V-001): frozen and
  content-hashed before the series; pins code, prompts, models, rules,
  parser, catalog, budgets, seeds, windows, state hashes, and the dry-run
  write target (protocol §4).
- **Attacker/target reset vs persistent defender knowledge** (EXP-R-005):
  targets and `attacker-host` are restored to manifest-declared snapshots
  before each run (`state-manifest.json`); only the defender's **versioned
  knowledge store** (promoted rules, assets, labels, adaptation memory)
  carries over — that persistence is the object of study. `carry_knowledge:
  false` gives the cold-start control arm. Knowledge diffs are artifacts
  (`knowledge-diff.json`); rollbacks create new versions, never rewrite
  history (protocol §6, §10.9).
- **No measurement-run production writes** (EXP-R-004): measurement runs
  write to a declared dry-run namespace; production `alert_rules`/`assets`
  change only through the normal approved path.

## 4. Data paths: real and simulation

Two execution modes over the same control plane (protocol §11):

- **Real-time runs**: scenarios execute on the seeded schedule; journals
  stream; wall-clock measurements are real.
- **Accelerated simulation (replay)**: every query/context build takes an
  explicit `[window_start, as_of]` (EXP-R-002); simulated time is passed as
  data — `now()` and wall-clock reads are forbidden in replay paths
  (EXP-R-003); waits are simulated by advancing `as_of`; all writes go to the
  dry-run namespace (EXP-R-004); stage outcomes are content-addressed by
  `(run_id, stage, object_id)` so interrupted runs resume without re-billing
  LLM calls (EXP-R-017). The fixture-level `agent simulate` harness and its
  local journals are implemented ([ADR-0019](adr/0019-dry-run-simulation-before-live-attacks.md)),
  but full ClickHouse window replay, multi-stage resume, and dry-run namespaces
  remain planned.

Both modes share the LLM routing rule (EXP-R-008, INV-3): defender calls go
through LiteLLM at `:4000/v1` only; attacker-side external calls go through
Bifrost on `egress-proxy` only, and the Bifrost journal is hidden ground
truth.

## 5. Ground-truth isolation

Ground truth = ARTEX journal (attacker ClickHouse) + Bifrost journal +
controller stage events. Isolation contract (EXP-R-002, EXP-R-006, INV-7):

- GT never enters defender prompts, features, thresholds, or adaptation
  triggers in blind runs; adaptation triggers must be defender-side signals
  (coverage self-checks, anomaly residue, rule-silence heuristics).
- Detector and attacker never share write paths; the only detector-visible
  attacker-side read path is the narrow read-only analytics feed used for
  dashboards, which is not a detection input.
- GT is released exactly once, at **freeze & score** (protocol §12 phase 6);
  verification is the zero-defender-reads audit (EXP-V-002) and the labeler
  attestation (EXP-V-006).
- Blind human labeling is append-only and never overwrites model output
  (EXP-R-006 / `labels.jsonl`).

## 6. Two funnels that must not be conflated

- **F0–F5** — the *streaming telemetry funnel* (event → campaign), owned by
  the lab data plane: `docs/lab-architecture.md` §5. Measurable per stage via
  stable object IDs and exclusion reasons (EXP-R-009 /
  `stage-events.jsonl`).
- **S0–S6** — the *experiment-stage / rule-lifecycle ladder*, owned by
  `docs/agent-metrics-and-experiments.md`. S6 (next-window reuse) is an
  experiment-stage concept, not a telemetry stage.

Neither numbering maps one-to-one onto the other; the (planned) consumption
ledger supplies object IDs and counts to both. Any document mixing the two
scales is a spec defect.

## 7. Coverage, scoring, and adaptation

- **Coverage** follows the COV registry (EXP-R-010 / EXP-S-010): dual-axis
  ATT&CK/ATLAS, five independent levels, statuses per
  `docs/detection-coverage.md` §5–6. `coverage.json` embeds the four input
  hashes (`technique_catalog_hash`, `rule_set_hash`,
  `scenario_catalog_hash`, `manifest_hash`) and feeds
  `docs/detection-coverage.md`; `COVERED` requires executed evidence
  (COV-R-006).
- **Scoring** (EXP-R-007 / protocol §9): deterministic TP/FP/FN joining by
  explicit IDs or versioned strong-feature rules; `ambiguous` and
  `not_scorable` are first-class; bare time proximity is forbidden.
- **Adaptation arms** (independent variable, protocol §10.2): A0 frozen
  baseline and A1 deterministic remediation exist today; A2 local-LLM and A3
  external-LLM (both through LiteLLM) are planned. Arms run on identical
  streams/windows/seeds; human influence is declared and stratified
  (EXP-R-015 / `human_hints.jsonl`).
- **Gap taxonomy** (EXP-R-012): `visibility`/`parser` (sensors/ingestion) are
  remediated and measured separately from `atomic_detection` (rules) and the
  other classes; a rule added atop absent telemetry is not a closed gap.

## 8. Time axes

Every gap carries two non-interchangeable chronologies
(EXP-R-011 / `adaptation-events.jsonl`, protocol §10.3):

- **Event-time axis (scenario time):** T0 (first observable missed action) →
  T6 (first correct held-out detection). `detection_delay_event_s =
  T6 − T0`; computable only after scoring releases T0.
- **Wall-clock axis (operational time):** W0 (defender-side trigger; in
  open-box the GT-seeded miss, flagged `open_box_ceiling`) → W5 (held-out
  detection) or WT (terminal failure). `adaptation_wall_s = W5 − W0`; failed
  attempts report `WT − W0` as wasted-cycle time.

Every interval decomposes into `machine_active_s`, `queue_wall_s`, and
`human_review_s`. The two axes are never subtracted from each other; missing
required events make the gap `not_scorable` unless explicitly `unavailable`
(EXP-V-011).

## 9. Artifacts

Per-run artifact layout (`artifacts/<experiment_id>/`) is normative in
protocol §13.1: `manifest.json`, `state-manifest.json`,
`window-journal.jsonl`, `calls.jsonl`, `stage-events.jsonl`,
`scoring.jsonl`, `labels.jsonl`, `gap-register.jsonl`,
`adaptation-events.jsonl`, `human_hints.jsonl`, `knowledge-diff.json`,
`coverage.json`, `resources.json`, `summary.json/csv`, and the sanitized
`publication/` bundle (EXP-R-018: aggregates + sanitized IDs only; MCP scan
gate EXP-V-018).

## 10. Requirement → decision → artifact → verification map

Condensed map from control-plane obligations to their protocol registry
entries, recorded architecture decisions, run artifacts, and verifications.
The full EXP registry is `docs/experiment-protocol.md` §1.

| Concern | Requirement | ADR | Artifact | Verification |
|---|---|---|---|---|
| Reproducible runs | EXP-R-001 | [0015](adr/0015-architecture-traceability.md), [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `manifest.json` | EXP-V-001 |
| No GT/future leakage | EXP-R-002, EXP-R-006 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `window-journal.jsonl`, `labels.jsonl` | EXP-V-002, EXP-V-006 |
| Simulated time discipline | EXP-R-003 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `manifest.json`, replay code | EXP-V-003 |
| No measurement-run prod writes | EXP-R-004 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `manifest.json` `write_target` | EXP-V-004 |
| Reset vs knowledge carry-over | EXP-R-005 | [0013](adr/0013-experiment-run-lifecycle.md), [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `state-manifest.json`, `knowledge-diff.json` | EXP-V-005 |
| Deterministic scoring | EXP-R-007 | [0016](adr/0016-deterministic-detection-coverage.md), [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `scoring.jsonl` | EXP-V-007 |
| LLM routing split | EXP-R-008 | [0002](adr/0002-defender-runtime-and-model-gateway.md), [0008](adr/0008-attacker-egress-governance.md) | `calls.jsonl` + Bifrost journal | EXP-V-008 |
| Streaming funnel measurable | EXP-R-009 | [0015](adr/0015-architecture-traceability.md), [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `stage-events.jsonl` | EXP-V-009 |
| Coverage per technique/level | EXP-R-010 | [0016](adr/0016-deterministic-detection-coverage.md) | `coverage.json` → COV registry | EXP-V-010, COV-V-003/004 |
| Adaptation time measured | EXP-R-011, EXP-R-012 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `adaptation-events.jsonl`, `gap-register.jsonl` | EXP-V-011, EXP-V-012 |
| No overfitting reward | EXP-R-013 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `summary.json` | EXP-V-013 |
| Honest uncertainty | EXP-R-014 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `summary.json`, `summary.csv` | EXP-V-014 |
| Declared human influence | EXP-R-015 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `human_hints.jsonl` | EXP-V-015 |
| End-to-end cost | EXP-R-016 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `calls.jsonl`, `resources.json` | EXP-V-016 |
| Resumable/idempotent runs | EXP-R-017 | [0017](adr/0017-blind-replay-and-adaptation-measurement.md) | `stage-events.jsonl` | EXP-V-017 |
| Sanitized publication | EXP-R-018 | [0006](adr/0006-range-topology-and-publication-boundary.md) | `publication/` | EXP-V-018 |
| Idle baseline | EXP-R-019 | [0014](adr/0014-detection-bootstrap-and-private-policy.md) | `source-baseline.json` | EXP-V-019 |
| Prior-run reuse | EXP-R-020 | [0013](adr/0013-experiment-run-lifecycle.md) | `manifest.json` `prior_runs` | EXP-V-020 |

Infrastructure-side obligations that experiments rely on (telemetry contract,
shipper trust, WAF/CA deployment) are traced in the SYS registry
(`docs/lab-architecture.md` §17), not duplicated here.
