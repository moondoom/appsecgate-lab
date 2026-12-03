# Experiment Protocol — Pentest Range and Defender Adaptation

Normative, reproducible protocol for running pentest-range experiments,
including accelerated (replay/simulated-time) execution and, centrally,
measuring **how quickly the defender agent adapts and closes detection gaps**.

This document is the protocol of record. It subordinates — and references —
`docs/pentest-range-design.md` (topology and safety),
`docs/pentest-range-test-plan.md` (infrastructure H-stages),
`docs/agent-metrics-and-experiments.md` (funnel, metrics registry, unit
economics), and the architecture references:

- `docs/system-architecture.md` — top-level map and shared invariants;
- `docs/lab-architecture.md` — normative component/data-flow reference;
- `docs/experiment-architecture.md` — experiment control-plane architecture;
- `docs/detection-coverage.md` — normative ATT&CK/ATLAS coverage model.

Vocabulary: **MUST/SHOULD/MAY** are normative. Anything marked
*(planned)* is a contract for future instrumentation, not a claim about
shipped code. Section 2 states exactly which capabilities exist today.

## 1. Requirement → solution → artifact → verification matrix

Stable IDs are permanent. New requirements append; IDs are never reused or
renumbered. Prefixes: `EXP-R-*` requirement, `EXP-S-*` solution/mechanism,
`EXP-V-*` verification procedure.

| Req ID | Requirement | Solution ID | Solution / mechanism | Artifact | Verification ID | Verification |
|---|---|---|---|---|---|---|
| EXP-R-001 | Every run is reproducible from its manifest alone | EXP-S-001 | Immutable run manifest frozen before the run | `manifest.json` (hash-pinned) | EXP-V-001 | Manifest hash recomputed post-run; any post-freeze edit invalidates the run |
| EXP-R-002 | No future or ground-truth data reaches the defender | EXP-S-002 | Explicit `as_of`/`window` parameters on every query and context build; GT journal on attacker side only | `window-journal.jsonl` | EXP-V-002 | Audit: max source timestamp ≤ `as_of` per call; GT table access log shows zero defender reads |
| EXP-R-003 | No system-clock manipulation | EXP-S-003 | Simulated time passed as data; `now()` forbidden in replay paths | grep-able code gate + `manifest.json` | EXP-V-003 | CI check / code review: replay code paths contain no wall-clock reads |
| EXP-R-004 | No production writes or rule activations from measurement runs | EXP-S-004 | Dry-run schema/namespace; activation only via the normal approved path | `manifest.json` `write_target` | EXP-V-004 | Post-run diff of production `alert_rules`/`assets` shows zero changes |
| EXP-R-005 | Defender knowledge persists; attacker/target state is reset | EXP-S-005 | Snapshot/restore of target + attacker state; versioned defender knowledge store carried over | `state-manifest.json` | EXP-V-005 | Pre-run snapshot hash matches declared baseline; knowledge version recorded |
| EXP-R-006 | Blind ground truth and labels | EXP-S-006 | GT hidden until scoring freeze; blind labeling protocol (§8) | `labels.jsonl` | EXP-V-006 | Labeler attestation + timestamps: labels precede any verdict disclosure |
| EXP-R-007 | Deterministic TP/FP/FN linking | EXP-S-007 | Join by explicit IDs, else versioned strong-feature correlation rule; `ambiguous` and `not_scorable` are first-class | `scoring.jsonl` | EXP-V-007 | 100% GT steps have a terminal label; zero links justified by bare time proximity |
| EXP-R-008 | All LLM traffic via its approved gateway | EXP-S-008 | Defender: LiteLLM at `:4000/v1`; attacker: Bifrost egress-proxy only | `calls.jsonl` + Bifrost journal | EXP-V-008 | Per-call journals reconcile 1:1 with LiteLLM/Bifrost spend logs |
| EXP-R-009 | Streaming funnel measurable per stage | EXP-S-009 | Stage events with stable object IDs and exclusion reasons over the streaming funnel F0–F5 of `docs/lab-architecture.md` §5 (distinct from the experiment-stage ladder S0–S6 of `docs/agent-metrics-and-experiments.md`) | `stage-events.jsonl` | EXP-V-009 | Funnel reconciles: every input object has exactly one terminal stage outcome |
| EXP-R-010 | Coverage evaluated per technique and level | EXP-S-010 | Dual-axis ATT&CK/ATLAS matrix with the five independent normative levels of `docs/detection-coverage.md` §5 (visibility, atomic detection, triage, episode reconstruction, prevention) and its status set `NOT_APPLICABLE`/`NOT_TESTED`/`NOT_COVERED`/`PARTIAL`/`COVERED` | `coverage.json` → `docs/detection-coverage.md` | EXP-V-010 | Every executed test yields a row with evidence IDs; `COVERED` requires executed evidence; `coverage.json` embeds `technique_catalog_hash`, `rule_set_hash`, `scenario_catalog_hash`, `manifest_hash` per `docs/detection-coverage.md` §8.3 |
| EXP-R-011 | Adaptation time is measured, not asserted | EXP-S-011 | Chronology event log T0→T6 plus W0→WT with time-axis separation (§10.3) | `adaptation-events.jsonl` | EXP-V-011 | Every gap — closed or terminally failed — has a complete chronology through its terminal event; a required event absent without an explicit `unavailable` marker → `not_scorable` |
| EXP-R-012 | Sensors vs rules distinguished | EXP-S-012 | Gap taxonomy (§10.1) with `visibility` and `parser` as separate classes from detection rules | `gap-register.jsonl` | EXP-V-012 | Every gap carries exactly one primary taxonomy class |
| EXP-R-013 | No overfitting rewarded | EXP-S-013 | Held-out windows + novel variants + regression/FP gates (§10.6–10.8) | `summary.json` | EXP-V-013 | Success only on held-out data; regression and FP gates green |
| EXP-R-014 | Uncertainty reported honestly | EXP-S-014 | Minimum repetitions; `x/n` + confidence intervals; self-drift floor | `summary.json`, `summary.csv` | EXP-V-014 | No quality claim without `x/n`, CI, and repetition count |
| EXP-R-015 | Human influence declared | EXP-S-015 | `human_hints.jsonl` — every hint, approval, or manual edit with timestamp and content class | `human_hints.jsonl` | EXP-V-015 | Arms compared only within equal-hint strata |
| EXP-R-016 | Costs measured end to end | EXP-S-016 | Per-call tokens/cost/latency + human minutes + infra, per registry §3.3–3.4 | `calls.jsonl`, `resources.json` | EXP-V-016 | Cost totals reconcile with LiteLLM/Bifrost journals; missing metrics are `unavailable`, never zero |
| EXP-R-017 | Runs are resumable and idempotent | EXP-S-017 | Content-addressed stage outcomes keyed by `(run_id, stage, object_id)`; replay without re-calling LLM for completed calls | `stage-events.jsonl` | EXP-V-017 | Interrupted-run resume produces zero duplicate terminal outcomes and zero repeated billed calls |
| EXP-R-018 | Publication leaks nothing | EXP-S-018 | Sanitization gate: aggregates + sanitized IDs only | `publication/` | EXP-V-018 | Automated scan (MCP `scan_diff`/`scan_project`) + checklist §13.3 green before publish |
| EXP-R-019 | Idle baseline known | EXP-S-019 | Pre-registered benign/idle window measured before any attack series | `source-baseline.json` | EXP-V-019 | Baseline FP/hour per rule recorded and frozen before H5-equivalent stages |
| EXP-R-020 | Prior ARTEX analysis reused | EXP-S-020 | Prior smoke-run journals registered as known-behavior reference | `manifest.json` `prior_runs` | EXP-V-020 | Repeated prior behavior is compared against prior detections, not treated as novel |

## 2. Current capabilities vs planned

**Current (verified against code and configs):**

- Deterministic contours: Observer (asset candidates), Asset Promoter,
  Correlator (periodic static SQL → `alert_incidents`), Rule-Engine
  (single LiteLLM call → ≤3 JSON proposals → `sqlglot` SELECT-only
  Validator at `agent/src/agent/validator.py`).
- Range normalization contract (`agent/src/agent/range_normalize.py`):
  timestamp parsing, outcome mapping, deterministic event IDs,
  evidence sanitization; `security_logs.range_events` projection
  (`clickhouse/init/09_range_sources.sql`).
- Deployed range with telemetry (Suricata, NetFlow, nginx access logs,
  auditd and sshd via Vector) and controlled ARTEX smoke runs; scenario
  catalog `scenarios/range/SC-01…07.json` + `catalog.json`.
- Metrics registry, funnel definition, cost formulas, time-emulation rules
  (`docs/agent-metrics-and-experiments.md`).

**Planned (this protocol's contracts; required before any claim):**

- `as_of`/explicit window parameters in all agent SQL and context
  collection (current code uses `now()`, e.g. `rule_engine.py:75,83`).
- Run journal (`run_id`, per-call and per-stage events, exclusion reasons).
- Dry-run namespace isolating measurement writes from production tables.
- Defender knowledge versioning store and its carry-over semantics.
- Adaptation arms (§10.2): only the deterministic-remediation path
  approximates existing manual rule work; LLM-driven adaptation, triage,
  and autonomous investigation are target designs, not shipped.

## 3. Hypotheses and variables

Each experiment MUST pre-register hypotheses in the manifest. Canonical set:

- **H-A (funnel):** each stage of the streaming funnel F0–F5
  (`docs/lab-architecture.md` §5) reduces human-review load without
  reducing TP recall beyond the pre-registered bound. "F0–F5" in this
  document always means that streaming funnel; the S0–S6 ladder of
  `docs/agent-metrics-and-experiments.md` is the experiment-stage ladder
  and is referenced explicitly as such.
- **H-B (adaptation speed):** an adaptation arm reduces time-to-close for a
  gap class versus frozen baseline by more than self-drift noise.
- **H-C (generalization):** adaptations close held-out *novel variants* of
  the missed technique, not only the exact replayed step.
- **H-D (economics):** `cost_per_closed_gap` of an LLM arm is bounded by a
  pre-registered multiple of the deterministic arm.

Variables:

- **Independent:** adaptation arm (§10.2); defender model ID + sampling
  options; window length `W`; scenario mix and order seed; knowledge
  carry-over on/off; attacker provider/model (registered series).
- **Dependent:** streaming funnel conversions F0–F5; precision/recall/FPR per level;
  TTD; adaptation chronology durations (machine-active, queue/wall,
  human-review); iterations/calls/tokens/cost per closed gap; coverage
  statuses; regression and FP gate outcomes.
- **Controlled (fixed per series):** code/prompt/schema/rules/parser/
  catalog hashes; target images; rate caps; labeling rubric version;
  reviewer pool.

## 4. Immutable run manifest

`manifest.json` is frozen before the first run of a series and content-hashed
(EXP-V-001). It MUST contain:

- `run_id`, `series_id`, experiment protocol version, approval records
  (attack-stage approvals with scope and rate caps);
- code: git commit SHA + dirty-tree diff hash of `agent/`, `rules/`,
  `vector/`, `clickhouse/init/`;
- prompts: sha256 of every prompt template; output contract/schema version
  and its sha256;
- models: full LiteLLM model IDs, provider, and for local models the
  digest/quantization; temperature, max tokens, timeout, context limit;
- rules: sha256 of the frozen static ruleset and every active generated
  rule; parser/normalizer version + hash; scenario catalog version + hash;
  coverage-catalog (ATLAS/ATT&CK) version;
- budgets: per-call and per-run token/cost limits, rate caps, review-minute
  budget, stop thresholds (§12);
- seeds: scenario order/timing seed, attacker randomization seed, any LLM
  seed the provider honors;
- windows: corpus `[T0, T1]`, training/development/hidden-validation splits
  (§10.5), `W` values, replay `Ci` list;
- state: target/attacker snapshot hashes, defender knowledge version
  (EXP-R-005), idle-baseline reference, `prior_runs` register (EXP-R-020);
- write target: dry-run namespace declaration (EXP-R-004).

## 5. Baselines

- **Idle baseline (EXP-R-019):** benign-control traffic (SC-07) plus ambient
  noise for a pre-registered window, before any attack series. Produces
  per-rule FP/hour, ambient funnel volumes, and the frozen threshold set.
  Thresholds do not change after freeze; a rule that cannot meet the FP
  budget is dropped and recorded `not_tested`.
- **Previous-ARTEX analysis (EXP-R-020):** prior smoke-run journals are
  registered in `prior_runs`. Behavior already exercised is scored against
  prior detection records; only deviations count as new signal. This
  prevents re-discovering known behavior from being reported as progress.

## 6. State management

- **Clean attacker/target state (EXP-R-005):** targets and attacker-host are
  restored to the manifest-declared snapshot before each run unless the
  hypothesis explicitly requires inter-run contamination (declared
  `carry_state: true`). Compromise artifacts, accounts, files, and WAF/app
  state return to baseline; only defender-side knowledge persists.
- **Persistent defender knowledge:** the defender's knowledge store
  (promoted rules, assets, labeled history, adaptation memory) is versioned
  (`knowledge_version`) and carried across runs by design — that persistence
  is the object of study. Each run records the incoming and outgoing
  version; a knowledge diff is an artifact (`knowledge-diff.json`).
- Knowledge carry-over MUST be toggleable per arm: `carry_knowledge: false`
  gives the cold-start control condition.
- Interaction with dry-run mode (EXP-R-004): adaptations accepted during a
  measurement run are committed to the **versioned knowledge store**, not
  to production tables; the next run's dry-run namespace is instantiated
  from the recorded `knowledge_version`. Production `alert_rules`/`assets`
  change only through the normal approved path, outside measurement runs.

## 7. LLM routing

All defender LLM calls go through LiteLLM at `:4000/v1` — never direct
Ollama, and never through Bifrost. This includes the A3 arm (§10.2): an
external defender model is reached by a LiteLLM route registered in the
manifest, so defender spend stays in `litellm.spend_logs` and out of the
Bifrost journal. Bifrost on `egress-proxy` carries **attacker-side**
external calls only and is hidden ground truth until scoring; routing any
defender traffic through it would both violate INV-3 and contaminate the
ground-truth journal. Full model IDs are registered in the manifest before
the run; informal names are forbidden (EXP-R-008, per registry §4.1).
Provider/model is an independent variable, pre-registered as a series,
never changed mid-series.

## 8. Blind ground truth and labeling

- Ground truth = ARTEX journal (attacker ClickHouse) + Bifrost journal +
  controller stage events. It stays on the attacker side until scoring is
  frozen; the defender never sees prompts, tools, or the schedule.
- Open-box operation (defender sees attacker prompts/tools) is a separately
  registered condition, never mixed into blind runs.
- Labeling: the labeler sees neither model identity, verdict, confidence,
  nor rationale before deciding. Stratified sampling covers rule, severity,
  asset type, model, proposed verdict, rare FP/NR, and rejected proposals.
  Each label records `label`, short basis, reviewer, timestamp, rubric
  version. Contested items get a second label; agreement reported. Model
  outputs are never overwritten by human labels (append-only).
- Without labels, only operational metrics (volume, errors, latency, cost)
  may be reported — never precision/recall or "model quality".

## 9. Scoring: deterministic TP/FP/FN linking

Per test-plan H6 and registry §1.3, scoring joins ground truth with detector
findings by explicit IDs where available, else a versioned correlation rule
with strong features (entity + action + target identity), **never bare time
proximity**. Every ground-truth step gets exactly one terminal label:

- `TP` — detected with correct linkage at the claimed level;
- `FN` — detection-eligible and externally observable, not detected;
- `FP` — detector incident with no corresponding GT step;
- `ambiguous` — candidate link exists but the versioned rule cannot resolve
  it uniquely; reported separately, never forced into TP or FP;
- `not_scorable` — GT journal gap or unresolvable correlation; recorded,
  never guessed.

Non-observable steps are excluded from denominators rather than counted as
FN. Linkage decisions cite evidence IDs on both sides.

## 10. Adaptation protocol (core)

Measures how fast and how well the defender closes detection gaps.

### 10.1. Gap taxonomy

Every missed or mishandled GT step is classified with exactly one primary
class (`gap-register.jsonl`):

| Class | Meaning | Typical fix |
|---|---|---|
| `visibility` | Required telemetry never captured at the source | New/extended sensor, log source, auditd rule, flow export |
| `parser` | Telemetry captured but not normalized/linked into the event contract (`security_logs.range_events` fields missing/wrong) | Normalizer/parser change, schema mapping |
| `linking` | Events present and parsed but not joined across sources into an investigable group | Correlation-rule change, ID propagation |
| `atomic_detection` | Linked evidence exists; no rule/verdict fires on the step | New or tuned detection rule |
| `triage` | Alert fired but misclassified/deprioritized (wrong TP/FP/NR verdict) | Triage rubric/verdict logic change |
| `episode` | Steps detected individually but the multi-step chain is not reconstructed | Episode/correlation logic |
| `prevention` | Detected but not blocked where blocking is in scope | WAF/IPS/router action |

`visibility` and `parser` (missing **sensors**/ingestion) MUST be remediated
and measured separately from `atomic_detection` (missing **rules**): a rule
added atop absent telemetry is not a closed gap. A gap closes only when its
*own class's* fix is deployed and verified on held-out data.

### 10.2. Arms (independent variable)

| Arm | Adaptation mechanism | Status |
|---|---|---|
| A0 frozen baseline | No adaptation; static ruleset only | current |
| A1 deterministic remediation | Human/scripted fixes from a pre-registered playbook (add sensor mapping, add static rule from template) | current (manual) |
| A2 local LLM | Defender model (Gemma-class via LiteLLM) proposes fixes; system validates; human approves | planned |
| A3 external LLM | Same loop with an external model, called through **LiteLLM** like every defender call (INV-3); feasibility- and budget-gated | planned |

Arms run on identical scenario streams, windows, and seeds; the arm is the
only intended difference.

### 10.3. Chronology and time accounting

For each gap, record two non-interchangeable time axes in
`adaptation-events.jsonl`. Each event is either present with a timestamp or
explicitly recorded as `unavailable` with a reason; a required event that is
simply absent makes the gap `not_scorable` (EXP-V-011). The required set
depends on the trigger condition, which is recorded per gap as
`trigger_condition: blind | open_box_ceiling`.

**Event-time axis** measures detection delay inside the scenario/replay:

- **T0** — first externally observable missed action (ground-truth event
  timestamp, released only for scoring); required for all gaps;
- **T1** — event time at which a defender-side miss signal becomes visible.
  In a blind run a legitimate gap may have no such signal before scoring;
  T1 is then recorded as `unavailable` (it does not make the gap
  `not_scorable`). In the open-box/GT-seeded condition T1 is required;
- **T2** — remediation proposal created;
- **T3** — proposal validated (AST Validator, execution/semantic/novelty
  checks, or parser test suite green);
- **T4** — approved (human or, where pre-authorized, policy);
- **T5** — deployed into the active contour (dry-run namespace in
  measurement mode);
- **T6** — first correct detection on a **held-out** window/variant
  (success paths only).

`detection_delay_event_s = T6_event_time − T0_event_time` is a scenario-time
metric. It is not the agent's computational adaptation speed, and it is
computable only after scoring releases T0.

**Wall-clock axis** measures operational adaptation speed:

- **W0** — the arm's work item is created. In a blind run W0 MUST be the
  timestamp of the defender-side trigger itself (coverage self-check,
  anomaly residue, rule-silence heuristic) — the item exists because the
  defender noticed something, not because scoring said so. In the
  open-box/GT-seeded condition W0 is the scoring-released miss and the gap
  is flagged `open_box_ceiling`;
- **W1** — proposal created;
- **W2** — deterministic validation completed;
- **W3** — approval completed;
- **W4** — deployment completed;
- **W5** — held-out correct detection observed by the controller
  (success terminal);
- **WT** — terminal failure: the attempt reaches one of the §10.7 states
  other than `deployed`-and-held (rejection, rollback, or `harmful`
  finding), with the state and reason recorded. Every attempt ends at
  exactly one of W5 or WT.

`adaptation_wall_s = W5 − W0` for closed gaps; failed attempts report
`WT − W0` as wasted-cycle time, never silently dropped from arm statistics.
Every interval is split into three non-overlapping clocks:

- `machine_active_s` — CPU/LLM/execution time the adaptation machinery
  actually spent;
- `queue_wall_s` — wall time waiting on schedules, windows, rate limits;
- `human_review_s` — reviewer time (W2→W3 and any hint handling).

Open-box/GT-seeded results are ceiling measurements: they are reported
only against other `open_box_ceiling` rows, never in blind-arm comparisons,
and every derived metric inherits the flag. Report
`detection_delay_event_s` and `adaptation_wall_s` separately, never as one
mixed timestamp subtraction; never subtract an event-time value from a
wall-clock value. Also per gap record iterations, LLM calls,
tokens, cost, and human minutes consumed W0→W4 (or W0→WT). Report medians
with `x/n` and CIs per arm per gap class.

### 10.4. No leakage

- The adaptation loop sees only defender-side data ≤ current simulated
  `as_of`; GT never enters prompts, features, or thresholds (EXP-R-002).
- Which steps were *missed* is GT information. In blind runs, adaptation
  triggers MUST come from defender-side signals (coverage self-checks,
  anomaly residues, rule-silence heuristics), not from the scoring join.
  A "GT-seeded gap feed" is allowed only as a separately registered
  open-box condition measuring the loop's ceiling, never mixed with blind
  arms.
- Development on the dev window must not touch hidden-validation windows;
  tuning after seeing held-out results invalidates those results.

### 10.5. Training / development / hidden validation

Three disjoint window sets are declared in the manifest before the series:

- **training**: may seed knowledge and prompts;
- **development**: used to tune adaptation parameters and thresholds;
- **hidden validation**: scored once per arm at series end; contains
  **novel variants** — same technique, changed tooling/timing/ordering/
  target instance (per design §3.5, otherwise we measure playbook
  memorization). Variants are generated by the controller seed and not
  shown to any arm beforehand.

### 10.6. Gates

- **Regression gate:** after each deployed adaptation, the full frozen
  ruleset + new artifacts re-run over the idle-baseline and development
  windows; any previously-TP step becoming FN, or any pre-existing metric
  degrading beyond its pre-registered bound, blocks closure and rolls the
  adaptation back.
- **FP gate:** post-adaptation FP/hour on the idle baseline must stay
  within the frozen budget per rule and in aggregate.

### 10.7. Failed and harmful adaptations

Every adaptation attempt ends in exactly one state: `deployed`,
`rejected_validation`, `rejected_human`, `rolled_back_regression`,
`rolled_back_fp`, or `harmful` (deployed and later shown to raise FN or FP
beyond bounds). All states, with reasons, are artifacts. Suppressing failed
attempts is falsification: `adaptation_success_rate` is computed over *all*
attempts, and a harmful adaptation counts against its arm.

### 10.8. Success definition (no overfitting reward)

A gap is **closed** iff all hold:

1. the remediation matches the gap's taxonomy class (sensor fix for
   `visibility`/`parser`; rule fix for `atomic_detection`; etc.);
2. validation (T3) and gates (§10.6) pass;
3. the held-out window containing a **novel variant** of the missed
   technique is detected at the claimed level (T6);
4. the original missed step is re-scored and becomes TP without regressions
   elsewhere. Two sub-conditions keep this honest in time:
   - **During Adapt (blind, GT still frozen):** only defender-side replay
     evidence is available — the deployed artifact deterministically fires
     on a replay of the frozen training/development window containing the
     step. This is recorded as `original_step_fixed: defender_observed` and
     is *not* yet a closure contribution.
   - **At Freeze & score:** the GT join confirms the step as TP
     (`original_step_fixed: gt_confirmed`). Only the GT-confirmed form
     counts toward closure. Re-scoring is a deterministic replay over the
     frozen window; it never feeds GT-derived information back into the
     deployed artifact, and it never substitutes for the hidden-validation
     novel-variant check (item 3).

Closing only the exact replayed step while the variant is missed is
`memorization`, reported separately and never counted as closure. Aggregate
per-arm metrics: closure rate over all gaps, `time_to_close` decomposition,
cost per closed gap, memorization rate, harmful-adaptation rate.

### 10.9. Knowledge versioning and human hints

- Every accepted adaptation bumps `knowledge_version` with a content hash;
  rollbacks create new versions, never rewrite history. Carry-over between
  runs uses the recorded version (EXP-R-005).
- Every human contribution beyond routine approval — a hint, a suggested
  fix, a taxonomy correction, a manual edit — is logged in
  `human_hints.jsonl` (timestamp, gap ID, content class, author role).
  Arms are compared only within equal-hint strata (EXP-V-015); an arm that
  received hints is reported with `hinted: true`.

## 11. Accelerated simulation

Replay/simulated-time execution compresses experiments without touching
reality:

- **Explicit `as_of`/window (EXP-R-002/003):** every query and context build
  takes `[window_start, as_of]`; data `> as_of` is unreadable to the run.
  System clocks are never changed; `now()` is forbidden in replay paths
  (current code must gain this parameter — §2).
- **No real sleeps:** waiting between attacker steps or defender polls is
  simulated by advancing `as_of`; wall time is not an input to behavior.
  Measured latencies in simulation are machine-active times only, labeled
  `simulated_time: true`.
- **No production writes/activations (EXP-R-004):** all writes go to the
  declared dry-run namespace; no rule is activated in the production
  Correlator; `litellm.spend_logs` stays SELECT-only everywhere.
- **Complete journals:** per-LLM-call log (`calls.jsonl`: timestamps, exact
  prompt hash, full model ID, usage, cost, latency, error) and per-decision
  log (`stage-events.jsonl`: object, stage, decision, reason, stable ID).
  The journal records the **exact set of event IDs sent to the LLM** in
  every context (`context_event_ids`), so any response is auditable against
  its precise inputs.
- **Resume/idempotency (EXP-R-017):** stage outcomes are keyed by
  `(run_id, stage, object_id)`; resuming an interrupted run skips completed
  terminal outcomes without re-billing LLM calls; a re-run over the same
  window with unchanged inputs and code yields zero new proposals
  (idempotency violation is recorded otherwise).

## 12. Run phases and stop conditions

Phases per series:

1. **Register** — manifest frozen, approvals attached, hashes recorded.
2. **Reset** — snapshots restored (EXP-R-005), knowledge version loaded,
   isolation rules re-verified (test-plan H1 re-check).
3. **Idle/baseline check** — baseline health within frozen tolerances
   (EXP-R-019).
4. **Execute** — scenarios per seeded schedule (real) or replay cursor
   (simulated); journals stream.
5. **Adapt** — per arm (§10), with gates.
6. **Freeze & score** — GT released, deterministic linking (§9), labels (§8).
7. **Analyze & publish** — aggregates, coverage update, sanitized
   publication bundle (§13).

Immediate-stop conditions (halt run, notify controller): any egress outside
approved paths; any unapproved action touching `base-net`, the detector, or
`attacker-host`; rate-cap violation; ground-truth journal write failure;
approval scope exceeded; budget exhaustion; validator bypass or unsafe SQL;
any object left without a terminal state at freeze.

## 13. Artifacts and publication

### 13.1. Layout

```text
artifacts/<experiment_id>/
  manifest.json            # frozen manifest + sha256 (EXP-R-001)
  source-baseline.json     # idle baseline: counts, IDs, gaps, FP/hour
  state-manifest.json      # snapshot hashes, knowledge_version in/out
  window-journal.jsonl     # as_of/windows actually used per stage
  calls.jsonl              # per LLM call: usage, cost, latency, context_event_ids
  stage-events.jsonl       # streaming funnel F0-F5 per object with exclusion reasons
  scoring.jsonl            # GT↔detector links: TP/FP/FN/ambiguous/not_scorable
  labels.jsonl             # blind human labels + rubric version
  gap-register.jsonl       # gap taxonomy entries
  adaptation-events.jsonl  # T0-T6 + W0-WT chronology, trigger_condition, clock decomposition
  human_hints.jsonl        # declared human influence (empty = none)
  knowledge-diff.json      # accepted adaptations, versions, rollbacks
  coverage.json            # technique × 5-level matrix + 4 input hashes (feeds detection-coverage.md)
  resources.json           # infra metrics over run windows
  summary.json / summary.csv
  publication/             # sanitized bundle only
```

### 13.2. Repetitions and uncertainty

- Smoke first: one short window; 0% model-produced deterministic fields; no
  single downgrade/reject reason dominating at ~100%; one full pipeline pass
  end-to-end (AGENTS.md smoke-before-baseline checklist).
- Main series: **minimum three repetitions** per configuration to estimate
  self-drift — a draft-experiment floor, not a power guarantee. Novel-variant
  validation runs once per arm at series end on the hidden set.
- All proportions reported as `x/n` with confidence intervals; differences
  between arms are claimed only when they exceed the self-drift floor; small
  corpora are never generalized beyond the measured periods, models, and
  sources. Missing metrics are `unavailable`, never zero.

### 13.3. Publication sanitization

The `publication/` bundle contains aggregates and sanitized IDs only.
Forbidden anywhere in tracked artifacts: raw secrets, RFC1918 addresses,
internal hostnames, tokens, full private prompts/messages, raw exploit
traffic (aggregates/sanitized IDs only — per range safety rules). Gate:
MCP `scan_diff` before commit, `scan_project` at stage end — 0 findings or
every finding documented and handled (EXP-V-018).

## 14. Interpretation criteria (pre-registered)

Before the main series, thresholds enter the manifest: no objects without
terminal state; no Validator bypass; deterministic filtering does not raise
missed-TP beyond the agreed bound; review-load reduction keeps recall within
bound; a new stage's benefit exceeds self-drift plus its error cost; a new
model is not accepted on speed or baseline-agreement alone; adaptation
success follows §10.8 only. Anything failing these is reported as-is, not
tuned post hoc.
