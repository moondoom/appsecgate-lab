# Agent metrics and experimental funnel

This document describes how to obtain reproducible data for the paper on the
already assembled laboratory corpus. It is a measurement plan, not a report:
numerical results will appear only after the protocol is executed and manual
labeling is completed.

The main question of the experiment:

> How many events and how much manual work remain after each processing
> stage, what price do we pay for that reduction, and are we losing
> meaningful findings in the process?

Funnel reduction by itself does not prove an improvement. A good filter
reduces noise while preserving recall; a bad one simply discards findings.

## 1. What we measure

### 1.1. Boundaries of the current implementation

The laboratory agent currently has four working loops:

1. **Observer** deterministically extracts asset candidates from the data
   marts, discards already known `asset_key` values, and creates
   `asset_proposals`.
2. **Asset Promoter** moves manually approved proposals and drafts with
   `confidence >= 0.9` into `assets`. Observer assigns `0.9` to all such
   candidates, so this is a configuration threshold, not a measured
   probability.
3. **Correlator** deterministically executes the active periodic SQL rules
   and writes result rows as `alert_incidents`.
4. **Rule-Engine** collects aggregated context, calls the LLM once through
   LiteLLM, extracts up to three JSON proposals, and passes the SQL through
   the `sqlglot` Validator. After a manual `approved`, the rule can be
   activated.

The LLM currently **does not classify incidents as TP/FP/NR and does not
conduct autonomous investigation**. Such a loop is described in the
AppSecGate MCP ADR and is designated separately below as a target, not an
implemented, capability.

### 1.2. Structure and measurement points

```text
LiteLLM / external and local models
  │ success/failure, tokens, cost, TTFT, tools, guardrails
  ▼
litellm.spend_logs                         [source, SELECT only]
  │ MV / backfill without duplicates
  ▼
spend_logs_extended ───────────────┐
events_tool_calls ─────────────────┼─► Observer
events_guardrails ─────────────────┘       │
                                           ▼
                              candidates → known-filtered
                                           │
                                           ▼
                              asset_proposals → assets

static rules + promoted generated rules
  │
  ▼
Correlator ─► result rows ─► alert_incidents ─► review TP/FP/NR
                                    │
                                    ▼
                         aggregates + assets + active rules
                                    │
                                    ▼
                         Rule-Engine: one LLM call
                                    │
                       parse JSON / max 3 proposals
                                    │
                                    ▼
                         SQL AST Validator (SELECT-only)
                                    │
                     execution / semantic / novelty checks
                                    │
                                    ▼
                         human approved ─► active rule
```

Additional sources: `audit_events` from auditd/Vector, `agent_tool_calls`,
`assets`, `mcp_tools`, `asset_tool_bindings`; after integration —
syslog, Docker/K8s, NGFW/DNS and application logs. For the current data, the
fill level of each source is verified before any qualitative assessment. An
empty inventory and an unconnected source cannot be treated as the absence
of threats.

### 1.3. Multi-source stage of the funnel

Logs outside LiteLLM are not just viewer tabs but an independent way to
narrow the funnel **before calling the LLM** while simultaneously raising the
evidential weight of a finding. Raw events are not copied into a new store:
read adapters build a common projection with `event_id`, source/host,
timestamp, event type, agent/session/trace, request/asset IDs, status and
sanitized details.

```text
N_raw_events_by_source
  → N_normalized_events
  → N_linked_to_agent/session/trace/asset
  → N_unique_event_groups
  → N_correlated_candidates
      ├─ auto-suppressed: duplicate / known routine process / already resolved case
      ├─ enriched: confirmed by an independent source
      └─ unresolved: insufficient data
  → N_items_for_deterministic_rules
  → N_items_for_LLM_or_human
```

Examples of useful deterministic transformations:

- an auditd `EXECVE` plus a LiteLLM tool call with the same
  agent/trace/session yields one investigable episode instead of two
  independent alerts;
- system audit confirms the process, UID, host and action result that are
  absent from the proxy log;
- repeated events at the host/source level are collapsed by stable entity
  and time bucket, but all original evidence IDs are preserved;
- a known routine process from the inventory suppresses noise only via an
  explicit rule, without inferring "safe" from a single hostname/process
  name match;
- independent confirmation from a second source raises the evidence level
  but does not replace TP/FP labeling and does not automatically prove
  intent or damage.

For each stage we measure:

- `source_coverage_s = linked_events_s / expected_events_s`, with a separate
  `source_unavailable` state rather than zero coverage;
- `link_rate`, orphan rate, and the false-link rate on a verified sample;
- `cross_source_dedup_reduction = 1 - N_unique_groups / N_raw_events`;
- `auto_suppression_rate` and FP/missed-TP after suppression;
- `evidence_enrichment_rate = N_candidates_with_2plus_sources / N_candidates`;
- `llm_deflection_rate = 1 - N_LLM_candidates / N_correlated_candidates`;
- saved LLM calls/tokens and human minutes after multi-source filtering;
- the contribution of each source: how many groups it linked, confirmed, or
  safely excluded, reported separately from the number of raw events it
  produced.

Correlation based only on close timestamps is not allowed: we use either
explicit IDs or a versioned correlation rule with a set of strong features
and a separate `ambiguous` bucket. Deduplication does not delete the source
events; suppression is a reversible analytical decision with a reason and
evidence links.

## 2. Funnels

All counters are bound to a `run_id`, window, configuration, and model. For
each arrow we keep not only the conversion rate but also the reason each
object was dropped.

### 2.1. Inventory funnel

```text
N_requests
  → N_derived_rows (per type)
  → N_asset_candidates (unique type + asset_key)
  → N_new_asset_proposals
  → N_promoted_assets
  → N_reviewed_correct_assets
```

Metrics:

- `derivation_coverage = derived_request_ids / source_request_ids` — for the
  1:1 mart; for tool/guardrail events we additionally count the share of
  requests from which the expected number of entities was extracted;
- `candidate_yield = unique_candidates / requests`;
- `known_filter_rate = (candidates - new_proposals) / candidates`;
- `promotion_rate = promoted / new_proposals`;
- `asset_precision = correct_promoted / reviewed_promoted`;
- `asset_recall = discovered_reference_assets / reference_assets`;
- normalization collisions: how many different original values received the
  same `asset_key`, and how many keys were produced by a single real asset.

`known_filter_rate` characterizes savings on repeats, but not the quality of
the first discovery. Re-running the same window must produce zero new
proposals when inventory and code are unchanged; otherwise we record an
idempotency violation.

### 2.2. Deterministic correlation funnel

```text
N_active_rules
  → N_successfully_executed_rules
  → N_result_rows
  → N_persisted_incidents
  → N_deduped_incident_groups
  → N_reviewed
  → TP / FP / NEEDS_REVIEW
```

Deduplication for analysis is done by a stable key, for example
`(rule_id, entity_key, time_bucket)`, but it must not silently delete the
source events. The funnel shows both the original rows and the groups that
actually require review.

Main metrics:

- `rule_execution_success = successful_rules / active_rules`;
- `incident_yield = incidents / requests` and incidents/hour;
- `dedup_reduction = 1 - groups / incidents`;
- `precision = TP / (TP + FP)` over the labeled items, with NR reported
  separately;
- `recall = TP / (TP + FN)` on the reference set;
- `FPR = FP / (FP + TN)`, if negative examples are defined in the corpus;
- `review_reduction = 1 - review_items_after / review_items_before`;
- FP rate and the distribution of incidents by `rule_id`, severity, asset
  type;
- the share of rules that fired because of incomplete reference data or
  missing data.

It is not acceptable to count all firings as TP or all NR as model errors.
Here decisions are made by SQL, and manual labeling determines the usefulness
of the result.

### 2.3. Rule generation funnel of the current Rule-Engine

```text
N_llm_calls
  → N_successful_responses
  → N_parseable_responses
  → N_extracted_proposals
  → N_ast_valid
  → N_executable_on_window
  → N_semantically_valid
  → N_non_duplicate / N_novel
  → N_approved
  → N_active
  → N_useful_on_later_window
```

Mandatory checks after the AST Validator, which proves only limited
syntactic safety but not meaning or executability:

1. the SELECT executes successfully on the permitted historical slice;
2. the mandatory result fields and severity match the Correlator contract;
3. the row count and query cost do not exceed a predefined limit;
4. the result is not a constant `SELECT` without analytical meaning;
5. the rule does not duplicate an existing one by normalized AST or by
   results;
6. a human confirms that the rationale matches the query and that the
   detection is useful;
7. quality is verified on the next window, not only on the generation
   window.

Metrics:

- `response_success = successful_responses / calls`;
- `parse_rate = parseable_responses / successful_responses`;
- `ast_acceptance = ast_valid / extracted`;
- `execution_rate = executable / ast_valid`;
- `approval_rate = approved / extracted` and `approved / llm_calls`;
- `novelty_rate = novel / executable`;
- `activated_rule_precision/recall` on subsequent windows;
- `retirement_rate` and rule lifetime until deactivation;
- cost, tokens, and latency **per approved/useful rule**, not only per call.

### 2.4. Target LLM-triage funnel from the ADR

This loop can be added after a separate implementation of the verdicts
journal, labeling, and a deterministic controller:

```text
scanner_raw → in_scope → dedup_level1 → dedup_level2
  → suppressed → eligible
      ├─ deterministic pre-filter / verified exclusion
      ├─ fresh reusable verdict
      └─ LLM judged
           → TP / FP / NR(model_judged)
           → NR(model_failed: timeout / overflow / llm_error / budget)
           → missing / infrastructure_failed
  → edge validation / downgrade
  → blind human review
  → human-confirmed knowledge
```

For it we additionally measure:

- `unique_coverage = terminal_unique_ids / eligible_unique_ids`;
- `reuse_rate`, saved calls/tokens based only on observed values;
- TP/FP/NR confusion matrix against blind human labeling;
- accuracy, precision, recall, F1 and calibration by `confidence_level`;
- `downgrade_rate` and its reasons (`quote_mismatch`, insufficient basis,
  etc.);
- verdict drift between configurations on the intersection of identical
  finding IDs;
- self-drift of repeated runs of one configuration — a noise floor, not
  accuracy;
- model-judged NR separately from model-failed NR and from missing verdicts.

Support for evidence-based confidence, TTL/revisions, `ruleset_hash` and
explicit `failure_reason` is borrowed from ADR-0015, 0017–0020. It is not
allowed to adopt only the categories without also adopting evidence
verification and append-only provenance.

## 3. Metrics registry

### 3.1. Quality and completeness

| Metric | Unit / slice | Mandatory condition |
|---|---|---|
| Source/derived coverage | %, per event type | Comparable request IDs |
| Asset precision/recall | %, per asset type | Independent inventory/labeling |
| Incident precision/recall/F1 | %, per rule/severity | Blind human labels |
| Review reduction | % and absolute number | Identical input scope |
| Missed finding count | number and severity | Mandatory with any filter |
| Rule acceptance/usefulness | %, per model and window | Single manual rubric |
| Verdict drift / self-drift | % and transition matrix | Intersection of stable IDs |
| Idempotency violations | number | Repeat without new input data |

For a small corpus we always report `x/n` and a confidence interval next to
the percentages. We do not generalize the result to other periods, models,
or data sources.

#### ATT&CK / ATLAS / CIS / OWASP coverage matrix

The normative coverage contract is `docs/detection-coverage.md`; the
adaptation and scoring protocol is `docs/experiment-protocol.md`. This metrics
document does not define a competing matrix.

MITRE ATT&CK Enterprise describes conventional infrastructure behavior;
MITRE ATLAS describes genuinely AI-specific behavior. Both catalogs are
versioned and pinned in the manifest. Coverage is defined over source
categories and observable alternatives, not detector product names. For each
technique and scenario-step variant, five independent levels are evaluated:
`visibility`, `atomic_detection`, `triage`, `episode_reconstruction`, and
`prevention`.

Statuses are `COVERED`, `PARTIAL`, `NOT_COVERED`, `NOT_APPLICABLE`, and
`NOT_TESTED`. Theoretical, configured, and measured projections are reported
separately. Rule existence never proves measured coverage; a measured claim
requires an executed test, ground-truth step ID, and evidence IDs. Prevention
cannot be inferred from detection, and source silence cannot be interpreted
as absence of an attack.

Every executed test produces a `technique-tests.jsonl` record:

```json
{"test_id":"...","catalog":"attack","catalog_version":"...","technique_id":"T1190","variant_id":"...","level":"atomic_detection","status":"COVERED","executed_at":"...","evidence_ids":["..."],"rule_ids":["..."],"limitations":"..."}
```

CIS AI/LLM Companion Guide remains an adaptation of CIS Controls, not a catalog
of executable attacks. OWASP Web/API/LLM mappings are reader-oriented risk
crosswalks and do not enter ATT&CK/ATLAS coverage denominators. No crosswalk
inherits a covered status without executed evidence.

### 3.2. Processing reliability

- success/error/timeout per module and per rule;
- JSON parse failures, empty responses, fallback to `reasoning_content`;
- AST rejections by normalized reason;
- ClickHouse execution errors, exceeded rows/bytes/time limits;
- retries, duplicates, missing terminal outcomes;
- duration and result size of each SQL query;
- window coverage by events, gaps, and data-arrival delay.

### 3.3. Latency and throughput

For run, LLM call, SQL rule, and window:

- wall time, P50/P90/P95/P99;
- TTFT P50/P95/P99, if the provider/LiteLLM reports it;
- prompt/completion/total tokens and tokens/second;
- prompt prefill and decode durations, only if actually available;
- runs/hour, incidents/hour, reviewed items/hour;
- time from the end of the historical window to the finished result.

### 3.4. Cost and unit economics

First we record the currency, the tariff snapshot, and the cost boundaries.
All formulas are computed for a single window and a single configuration;
`N_*` refers to the same scope, not to the whole corpus.

```text
C_LLM    = Σ provider_reported_spend
C_infra  = C_compute + C_energy + C_storage + C_network
C_human  = Σ(reviewer_minutes_i / 60 × reviewer_hour_rate_i)
C_total  = C_LLM + C_infra + C_human

cost_per_1k_requests = 1000 × (C_LLM + C_infra) / N_source_requests
cost_per_incident    = (C_LLM + C_infra + C_human) / N_incidents
cost_per_valid_rule  = (C_LLM + C_infra + C_human) / N_valid_rules
cost_per_TP          = (C_LLM + C_infra + C_human) / N_TP
review_minutes_per_100 = 100 × Σ reviewer_minutes / N_input_items

marginal_cost_of_stage_N = C_total(S_N) - C_total(S_{N-1})
Δrecall_N   = recall(S_N) - recall(S_{N-1})
Δcoverage_N = coverage(S_N) - coverage(S_{N-1})
marginal_cost_per_saved_review =
    (C_LLM(S_N) + C_infra(S_N) - C_LLM(S_{N-1}) - C_infra(S_{N-1}))
    / (N_human_reviews(S_{N-1}) - N_human_reviews(S_N))
```

If the denominator is zero, the result is `undefined`, not zero. Negative
savings are shown as they are. For a stage that itself performs human review,
one cannot simultaneously exclude its labor from `C_human` and credit it
with the labor savings of the previous stage.

Additionally we report:

- provider input/output/cached-token charges and currency/tariff;
- the actual `spend` from LiteLLM with verification of the configured
  pricing;
- GPU util/VRAM/power, graphics/memory clock minima, CPU/RAM;
- for the local Gemma, separately the electricity and hardware depreciation
  if they are measured. Absence of a provider bill does not mean zero cost.

**Experiment cost** includes instrumentation development, smoke runs,
repeats, rejected configurations, initial labeling, and reviewer training.
**Operational cost** includes only the repeatable production-like loop: the
selected configuration's calls, infrastructure, regular review, and rule
maintenance. They are reported in separate columns and never summed into a
single "operating cost". Development cost is amortized only in a separate
scenario with an explicitly stated horizon and run volume.

### 3.5. What is already available and what needs to be added

**Already available without new code:**

- in `spend_logs_extended`: timestamps, TTFT, tokens, cost, status/error,
  cache fields, model/provider, tool/guardrail counts;
- in `events_tool_calls`, `events_guardrails`: event details;
- in proposals/incidents/assets: stage results and statuses;
- Prometheus counters for Observer/Correlator/Rule-Engine/Validator/Promoter;
- `agent_rule_engine_llm_latency_seconds` for a successful LLM response;
- LiteLLM, node-exporter, cAdvisor and GPU telemetry when the profile is
  enabled.

**Requires instrumentation/replay:**

- explicit `run_id`, window boundaries, and model/config/prompt/schema/code
  hashes;
- per-call and per-rule journals, including rejected/parse-failed results;
- passing historical `start/end` into Observer, the Rule-Engine context, and
  SQL;
- dry-run without writes to production tables;
- execution/semantic/novelty statuses and human labels;
- raw response usage for unsuccessful/partial calls, if available;
- remaining rule lifetime and behavior on subsequent windows;
- cold/warm run separation and available cache counters.

Some Prometheus metrics are only declared but not updated by the current
`serve`; before the experiment, the source of every metric is verified by an
actual scrape/query. `estimated_cost` and `hit_rate_sample` on rule proposals
are currently filled with zeros and cannot serve as measurements.

## 4. Experimental loop

### 4.1. Fixed conditions

For each series we record before the run:

- the source range `[T0, T1]`, the UTC timezone, and the snapshot manifest;
- min/max timestamp, number of source IDs, derived-view coverage, and data
  gaps;
- code versions, static SQL rules, derived views, and prompt hashes;
- model ID, provider, digest/quantization for a local model;
- temperature, max tokens, timeout, context limit, and the remaining sampling
  options;
- the human TP/FP/NR rubric and semantic usefulness rubric;
- per-query/per-call limits and stopping thresholds;
- criteria for conclusions and threshold values before viewing the model
  comparison.

Gemma 4 26B Q3 and external providers are called only through LiteLLM. The
full name `ollama/<exact model>` is registered in the configuration before
the run; one must not rely on the informal name `gemma4:26b_q3` without the
actual model ID.

### 4.2. Time emulation

Assume the whole available corpus lies within `[T0, T1]`. We choose run
boundaries `C1 < C2 < ... < Ck` and for each `Ci` form an observation:

```text
input(Ci) = [max(T0, Ci - W), Ci]
```

Rules:

- only data `<= Ci` may be read; the "future" is forbidden;
- identical `Ci`, `W`, inventory, and rules are used by all models;
- we experiment with several `W` values, for example 30 minutes, 6 hours,
  and 24 hours, only if there are enough events in the data;
- additional shifts of `Ci` show sensitivity to window choice;
- the generation window and the following evaluation window do not overlap;
- baselines and labels do not change after viewing model responses.

The current code uses `now()`, so a real replay requires an `as_of`
parameter/explicit boundaries in all SQL and context-collection functions.
Spoofing the system clock is not required and is not permitted.

### 4.3. Funnel narrowing stages

| Stage | What is included | What it proves |
|---|---|---|
| S0 | Read-only baseline over all connected sources | Volume, coverage, and gaps of the source scope |
| S1 | Multi-source linking/dedup + Views + Observer + static SQL | How much noise is removed and evidence added without the LLM |
| S2 | LLM-only proposals | Raw model output without protective filters |
| S3 | S2 + parse + AST Validator | Share of syntactically admissible proposals |
| S4 | S3 + execution + semantic + dedup | Share of executable, novel, and meaningful rules |
| S5 | S4 + human approval + deterministic activation | How many LLM ideas became working rules |
| S6 | S5 on subsequent windows + dedup/reuse | Stability and savings of repeated processing |

S2 is a measurement mode, not permission to execute arbitrary SQL. Even in
it, source proposals are stored as text, and SELECT-only plus resource
limits remain mandatory. Promoting rules into the working Correlator is not
part of the measurement replay.

For the target LLM triage a parallel matrix applies:
`no filters → dedup/suppression → deterministic evidence → reuse → LLM →
evidence validation`. Its results must not be mixed with SQL rule generation.

### 4.4. Repeats and model comparison

1. Smoke on one short window: verify the boundaries, the journal, the
   presence of a valid result, and the absence of a dominant contract error.
2. Main series: a minimum of three repeats of each configuration to estimate
   self-drift. This is a lower bound for a draft experiment, not a guarantee
   of statistical power.
3. Run Gemma and each external provider on identical windows and in one
   controller configuration.
4. Report cold/warm effects separately. Do not compare a cold local run with
   a warm external run without an appropriate note.
5. Distinguish operational parity from quality: matching answers of two
   models does not prove them correct.
6. When parse/JSON errors differ, adapt the shared controller only after
   separately recording the change; do not covertly give one model more
   attempts.

### 4.5. Manual labeling

- The labeler does not see the model, verdict, confidence, or rationale
  before making their own decision.
- Stratification: rule, severity, asset type, model, proposed verdict,
  including rare FP/NR and rejected proposals.
- We store `label`, a short justification, reviewer, timestamp, and rubric
  version.
- Disputed items receive a second labeling; agreement is recorded
  separately.
- Original model errors are not overwritten by human labels.

Without this step only operational metrics are permissible — volume, errors,
latency, and cost. Precision, recall, and "model quality" are not claimed.

## 5. Result format

Recommended set of machine-readable artifacts for a future implementation:

```text
artifacts/<experiment_id>/
  manifest.json          # windows, code, prompts, ruleset, models, limits
  source-baseline.json   # counts, IDs, gaps, snapshot checksums
  calls.jsonl            # per-call timestamps, usage, errors, latency
  stage-events.jsonl     # object, stage, decision, reason, stable ID
  rule-results.jsonl     # SQL hashes, execution, novelty, human decision
  labels.jsonl           # independent labeling and rubric version
  resources.json         # Prometheus aggregates for the windows
  summary.json           # funnel, quality, cost, drift
  summary.csv            # flat table for the paper
```

Tracked artifacts must not contain raw secrets, RFC1918 addresses, internal
hostnames, tokens, or full private prompts/messages. Aggregates and
anonymized IDs are published.

### 5.1. Summary table for the paper

Example structure, without prefilled results:

| Model / configuration | Stage | Input N | Output N | Remaining, % | Rejected by reason | TP/FP/NR | Tokens | Cost | Wall P50/P95 |
|---|---|---:|---:|---:|---|---|---:|---:|---|
| deterministic | S1 | … | … | … | known/duplicate/no-match | …/…/… | 0 | … | … |
| Gemma 4 26B Q3 | S2 | … | … | … | call/parse | n/a | … | … | … |
| Gemma 4 26B Q3 | S4 | … | … | … | AST/exec/semantic/duplicate | …/…/… | … | … | … |
| External A | S4 | … | … | … | AST/exec/semantic/duplicate | …/…/… | … | … | … |
| selected hybrid | S6 | … | … | … | reuse/dedup/suppression | …/…/… | … | … | … |

The main chart is the funnel of the number of objects requiring human
processing, by stage. Two additional views are mandatory alongside it:

1. **quality-cost frontier**: recall/precision against cost and review time;
2. **drop-out reasons**: safe duplicate/suppression separately from model
   error, missing evidence, and incorrect filtering.

## 6. Agent development opportunities

Priority is determined by measurement, not by the number of LLM calls:

1. **Replay and run journal** — the basis of all subsequent comparisons.
2. **Dry-run sandbox** — experiment results kept separate from working
   tables.
3. **Deterministic pre-fetch** — inventory, fingerprints, rule history,
   known CVEs/versions, and window boundaries are computed by the system,
   not the model.
4. **Guided batching** — the controller maintains the full list of IDs,
   limits retries, splits, tokens, and timeout, and preserves missing
   outcomes.
5. **Evidence-based verdicts** — the quote and its basis are verified by the
   system; numbers, hashes, timestamps, and fingerprints are not computed by
   the model.
6. **TTL/reuse/revisions** — reuse takes model/prompt/ruleset/schema hashes
   into account; human verdicts are not overwritten.
7. **Incident feedback** — human TP/FP/NR labels feed back into static-rule
   tuning, suppression, and subsequent evaluation.
8. **Rule lifecycle** — versions, approval, hit rate, FP rate, execution
   cost, expiry, and deactivation of useless rules.
9. **Asset lifecycle** — owner/criticality confirmation, deactivation,
   reconciliation with external inventory.
10. **Additional sources** — auditd, DNS/network, CMDB, MCP inventory; only
    after assessing the coverage and quality of the current marts.
11. **Memory** — sanitized rejected/learned patterns; embeddings only after
    proven benefit of exact search.
12. **Autonomous Mode B** — limited file/evidence reads only after Mode A,
    budget control, redaction, and blind calibration.

The model is used for judgment under uncertainty. Everything that has a
single deterministically computable answer — window filtering, counts,
hashes, dedup keys, versions, TTL, token budget, and SQL validation — is
done by the system.

## 7. Interpretation criteria

Concrete thresholds are entered into the manifest before the main series.
At minimum:

- no missing objects without a terminal state;
- no unsafe or Validator-bypassing SQL;
- the deterministic filter must not increase missed significant TPs beyond
  the agreed limit;
- reduction of review load must be accompanied by acceptable labeled recall;
- the positive effect of a new stage exceeds its self-drift and the cost of
  its errors;
- a new model is not accepted solely because of speed or agreement with the
  baseline;
- a missing cache/provider/resource metric is marked `unavailable` rather
  than computed indirectly or replaced with zero.

## 8. Execution safety

- `litellm.spend_logs` and other source data are SELECT-only.
- Measurement replay does not write to production proposals/incidents/assets
  and does not activate rules. It requires a separate dry-run loop.
- Any real local agent runs are performed only after a separate approval,
  stopping the remote `agent-observer`, and confirming the stop.
- Remote changes, including views/MVs, stopping/starting services, and
  promotion, require a separate approval.
- LLM traffic passes through LiteLLM; sources and model responses are
  treated as untrusted data, not instructions.
- Local Compose infrastructure and the local smoke test are not started for
  this task.

## 9. Methodology sources

- ADR-0015: full inventory, guided controller, coverage, and explicit failed
  states.
- ADR-0016: prefill/decode, TTFT, tail latency, cache pitfalls,
  LiteLLM-only path.
- ADR-0017: TTL reuse, append-only revisions, provenance, and self-drift
  caveats.
- ADR-0018: evidence-based confidence, blind calibration, validator
  downgrades.
- ADR-0019: reproducible manifest, pre-registered gates, failure reasons,
  model profiles, and operational portability instead of false quality
  portability.
- ADR-0020: passive statistics, resources, cache only via explicit counters,
  deterministic pre-fetch, and data-gated improvements.
- MITRE ATLAS: catalog of tactics and techniques for attacks on AI/ML
  systems; the basis of the executable visibility/detection/prevention
  matrix.
- CIS AI/LLM Companion Guide: adaptation of CIS Controls to the AI/LLM
  lifecycle; a source of expectations for the evidence-based crosswalk, not
  a ready-made list of passed tests.
- OWASP Top 10 for LLM Applications: builders' risk catalog; only an
  auxiliary crosswalk to ATLAS, not a replacement for the coverage matrix.
