# System Architecture — Pentest Range and Defender

Normative description of the deployed pentest range and its defender stack:
what exists today, what is the target, and how every requirement traces to a
solution, an implementation artifact, and a verification.

Status legend used throughout:

- **[Implemented]** — code/config/schema exists in the repository and is
  deployed or deployable as-is.
- **[Planned]** — normative target. No claim of existence is made; the design
  is binding for future implementation.

All hosts are pseudonyms. The real mapping lives only in gitignored
`docs/inventory.md`. No real addresses, hostnames, credentials, or RFC1918
values may appear in tracked files.

Related documents:

- `docs/pentest-range-design.md` — range roles, zones, RAM budget, safety.
- `docs/detection-coverage.md` — ATT&CK/ATLAS visibility/detection/
  reconstruction/prevention matrix (per-technique, evidence-linked).
- `docs/experiment-protocol.md` — pre-registered experiment procedure, blind
  labeling, funnel measurement.
- `docs/agent-metrics-and-experiments.md` — funnel stages S0–S6, metric and
  cost formulas.
- `docs/web-ui-spec.md` — operator Web UI specification.
- `docs/pentest-range-test-plan.md` — stage acceptance tests (H-series).

---

## 1. Goals, non-goals, invariants

### 1.1. Goals

- **G1.** Detect external LLM-driven pentest agents attacking a simulated
  infrastructure, with evidence-grade findings (linked event IDs, not vibes).
- **G2.** Measure the defender funnel deterministically: how many objects
  survive each stage, at what cost, and with what recall against hidden
  ground truth.
- **G3.** Run the defender on homelab hardware (local model through LiteLLM)
  while attackers may use external API budgets — the asymmetry is deliberate.
- **G4.** Keep every judgment the LLM makes verifiable, and everything that
  is computable computed by the system, never by the model.

### 1.2. Non-goals

- Not a production SIEM; no multi-tenancy, no HA, no on-call semantics.
- Not an autonomous remediation system; the defender detects, proposes, and
  supports review — it does not block or change range state.
- Not a claim of coverage without executed tests: an unexecuted rule is at
  most `not_tested` in `docs/detection-coverage.md`.
- No destructive attacks outside `target-vlan`; `lab-detector` and
  `attacker-host` are never targets.

### 1.3. Invariants (hard rules)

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

---

## 2. Components and trust boundaries (pseudonymous)

**[Implemented]** Roles per `docs/pentest-range-design.md`:

| Pseudonym | Role | Trust boundary |
|---|---|---|
| `range-controller` | Runs attack playbooks, randomizes windows, keeps experiment journals. Never writes attack ground truth or detection evidence to the detector; the controlled lifecycle playbook writes only run-window registry rows. | Attacker side / orchestration boundary |
| `attacker-host` | ARTEX agent pool + append-only ClickHouse ground-truth journal. | Attacker side; journal is hidden from the defender (INV-7) |
| `egress-proxy` | Sole egress point (bifrost) to external LLM APIs; holds provider master keys; agents see virtual keys only. Its request journal is part of ground truth and is used only at scoring, never as a blind-run detection input. | Egress chokepoint; journal hidden from the defender (INV-7) |
| `model-host` | GPU host running Ollama + exporters only. | Defender side |
| `lab-detector` | LiteLLM + ClickHouse + observer agent + Grafana + operator UI. | Defender side |
| `range-router` | Inter-VLAN routing (nftables), Suricata IDS, NetFlow export; single transit point for inter-segment traffic. | Sensor |
| `target-a`, `target-b` | Docker VMs in separate target segments: WAF + balancer + vulnerable apps + auditd + Vector shipper. | Compromised by design |

Trust boundaries that matter for the data path:

1. **Range → detector**: one-way log shipping. Shippers authenticate as the
   ClickHouse user `vector` with INSERT-only grants and no SELECT; a
   compromised target can append forged telemetry but cannot read, delete, or
   corrupt existing rows, and cannot touch reference tables
   (`range_allowed_flows`, `range_expected_sources`).
2. **Detector → model**: the agent calls only LiteLLM on `lab-detector`;
   LiteLLM is the single point where model identity, spend, and guardrails
   are recorded (`litellm.spend_logs`, INV-1).
3. **Operator → detector**: the browser reaches only the NiceGUI/FastAPI
   backend on `127.0.0.1` with master-key authentication; it never receives
   ClickHouse/LiteLLM/Grafana/Prometheus credentials.
4. **Controller → attacker**: control plane for playbooks; physically and
   logically separated from defender tables.

Zone filtering (on `range-router`, default deny + log): target segments have
no external egress except log shipping to `lab-detector` and explicitly
approved scenario C2; `attacker-vlan` reaches only `egress-proxy` and
explicitly registered target edge services; denied packets are logged because
leak attempts are themselves a detection signal.

---

## 3. Source CATEGORY model vs products

**[Implemented]** The architecture is built on source *categories*, not
products. Products are interchangeable implementations of a category; rules
and the event contract bind to the category contract columns, never to a
vendor format.

| Category | Contract table | Current product | Role |
|---|---|---|---|
| Network IDS/IPS alerts + protocol metadata | `suricata_eve_events` | Suricata EVE JSON on `range-router` | Base deterministic detection layer |
| Network flow telemetry | `network_flows` | softflowd → GoFlow2 → JSONL on `range-router` | Session volumes, exfil, scan fan-out, correlation linking |
| Firewall events | `firewall_events` | syslog shippers (template) | Policy decisions; deny events are signals |
| HTTP/WAF access | `http_access_events` | nginx JSON access log on targets | Application-layer attacks, path scanning |
| App/auth events | `app_auth_events` | sshd journald, app auth JSON | Auth outcomes, spraying evidence |
| Host/container events | `host_container_events` | auditd (SYSCALL+EXECVE merged), container runtime | Attack-success evidence (execve, reverse shell) |
| Source health | `source_heartbeats` | Vector `internal_metrics` per shipper | Silence detection (rule 18); silence never implies absence of attacks |
| Defender LLM traffic | `litellm.spend_logs` + derived views | LiteLLM proxy | Defender observability, clean baseline, SELECT-only (INV-1) |

Transport, storage, and detection are deliberately separated:

- **Vector = transport only.** It parses, normalizes, assigns deterministic
  IDs, and ships. It contains no detection logic.
- **ClickHouse = storage only.** It stores raw + typed columns, enforces
  TTLs, and executes queries. It contains no shipper-specific parsing.
- **Suricata = network IDS.** It produces alerts; it does not store or
  correlate beyond its own flow IDs.
- **The agent = judgment orchestration.** Deterministic stages in Python;
  LLM only where a judgment call is needed, always verified.

Replacing a product (e.g. another flow exporter or WAF) must not change any
rule or table contract — only the shipper template.

Coverage taxonomy alignment (`docs/detection-coverage.md` §3 is normative for
category availability): DNS observables are carried inside
`suricata_eve_events` (`event_subtype='dns'`), not a separate table; the `WAF`
verdict category is **unavailable as telemetry** today (enforcement presence
is not visibility); `APP_LOG` is likewise unavailable (HTTP access metadata is
not a substitute); the `FIREWALL` category has a shipper template and contract
table but no deployed source is claimed. The table above lists bindings a
category *can* have; only `docs/detection-coverage.md` decides which
categories count as captured evidence in a given window.

---

## 4. Universal event contract and parse DLQ

### 4.1. Contract **[Implemented]**

All range event tables share the contract columns defined in
`clickhouse/init/09_range_sources.sql` and exposed by the union view
`security_logs.range_events`:

```
event_id, event_time, ingest_time,
source, source_host, zone,
request_id, flow_id, trace_id,
src, src_port, dst, dst_port, proto,
principal, action, outcome,
bytes_in, bytes_out, evidence,
raw, schema_version, parser_version
```

Normative rules:

- `raw` always preserves the original input line, captured before any remap
  mutation.
- `event_id` is deterministic: source name + content SHA-1, or the record's
  own request/flow/event ID when present. Re-ingested duplicates land on the
  same ID (idempotent re-ingest).
- `src`/`dst` are `String` on purpose: sources mix IPv4/IPv6/hostnames and
  rules compare against placeholder lists; typed IP columns would lose
  non-IP evidence.
- `outcome` is normalized to `success | failure | alert | unknown`.
- `parser_version` is bumped on every parser change and stored per row, so
  detections can distinguish old-parser evidence.
- Timestamps are never silently substituted with `now()`: records with
  malformed JSON or unparseable timestamps fail the remap.
- `schema_version` is the contract version; `range_events` adds `raw_table`
  so consumers can fetch full evidence from the raw table when needed.

`agent/src/agent/range_normalize.py` provides the same record-level helpers
(timestamp parsing, outcome mapping, deterministic IDs, evidence
sanitization) for non-Vector emitters.

### 4.2. Parse DLQ

- **[Implemented]** Malformed records are dropped by Vector with an error
  metric (`vector_component_errors_total` per shipper); drops are visible
  via Prometheus and via heartbeat gaps (rule 18).
- **[Planned]** A persistent dead-letter table
  `security_logs.range_parse_dlq (raw_line, source, source_host, error,
  ingest_time, parser_version)` written by a Vector `drop` reroute, with a
  dashboard and a DLQ-rate alert. Rationale: a metric counts drops but loses
  the offending payloads; the DLQ preserves them for parser fixes and for
  proving no detection-relevant record was silently lost. Until the DLQ
  table exists, no claim of "zero silent loss" may be made — only "drops are
  counted".

---

## 5. Streaming funnel F0–F5

Normative streaming funnel for range telemetry. `F*` stages describe the
*event-to-campaign pipeline*. The separate S0–S6 ladder in
`docs/agent-metrics-and-experiments.md` describes the *rule-generation and
validation lifecycle*. Neither numbering is a one-to-one mapping of the other;
the consumption ledger supplies stable object IDs and counts to both.

| Stage | Meaning | Status |
|---|---|---|
| F0 ingest | Raw records accepted by shippers; deterministic `event_id`; `raw` preserved | [Implemented] |
| F1 normalize | Contract columns populated; malformed records dropped (counted; DLQ planned) | [Implemented] |
| F2 deterministic rules | Static range rules 11–18 + promoted rules executed by the Correlator → `alert_incidents` | [Implemented] |
| F3 consumption ledger | Every event's participation recorded in `event_consumption` (many-to-many) with an exclusive primary class | [Planned] |
| F4 LLM judgment | Verified LLM verdicts on eligible unresolved objects (exact-input journaling, evidence validation) | [Planned] |
| F5 triage / campaign | Incident triage decisions and campaign graph over incidents | [Planned] |

Deterministic formulas (system-computed, per run and window):

```
normalization_rate = N_normalized / (N_normalized + N_parse_dlq)
llm_deflection_rate = 1 - N_LLM_candidates / N_unresolved_after_rules
```

A denominator of zero yields `undefined`, never zero. Source availability and
delivery gaps are reported separately; an unknown expected-event count is
`unavailable`, not an inferred zero.

Funnel counts must be reproducible from the ledger alone: re-running a stage
over an unchanged window with unchanged code/config yields zero new objects
(idempotency check).

---

## 6. Event consumption ledger and exclusive primary class

**[Planned]** Problem: one event can legitimately feed several consumers (a
Suricata alert is both attack evidence and beaconing input), while funnel
metrics must count every event exactly once. Solution: two-level accounting.

1. **Many-to-many ledger** `security_logs.event_consumption`:

```
event_id          String                 -- contract ID from the raw table
raw_table         LowCardinality(String) -- physical table for evidence fetch
consumer_kind     LowCardinality(String) -- rule | asset | enrichment | llm | suppression | dlq
consumer_id       String                 -- stable rule/consumer/verdict ID
consumer_version  String                 -- rule/prompt/parser version or content hash
usage             LowCardinality(String) -- eligible | evidence | verdict_context | suppressed
reason            String                 -- suppression/eligibility/exclusion reason
consumed_at       DateTime64(3,'UTC')
run_id            String                 -- correlator/agent run that consumed it
```

   Ledger rows are append-only facts with explicit semantics. `eligible`
   records event-level candidate-set membership (distinct from the rule-level
   eligibility predicate of §7: an event is *eligible input* for a consumer;
   a rule is *eligible to run*); `evidence` means the event
   contributed to a detection or asset; `verdict_context` records exact LLM
   input; `suppressed` requires a versioned deterministic reason. Any number
   of rows per event is allowed. High-volume `scanned` table reads are
   aggregated per rule/window rather than written once per event.

2. **Exclusive primary class** — exactly one class per event, derived
   deterministically from the ledger by priority order, never written by a
   consumer independently:

```
primary_class =
  'unparsed'         if consumed by 'dlq'
  else 'attack_detection' if used as evidence by a detection rule or validated verdict
  else 'asset_detection'  if used as evidence by deterministic asset extraction
  else 'enrichment'       if used as health/context/enrichment evidence
  else 'noise'            if matched by an explicit suppression rule
  else 'unclassified'
```

   Invariant: `countBy(primary_class)` sums exactly to the number of
   ingested events — no double counting, no gaps. `unclassified` is a
   monitored metric, not an error state; a persistent high
   `unclassified` share means coverage gaps, reported in
   `docs/detection-coverage.md`.

Current state: no ledger exists; the Correlator records incidents but not
per-event consumption. Until F3 is implemented, funnel accounting below F2
is derived ad hoc from `alert_incidents.context` evidence IDs and must not
be cited as exact.

---

## 7. Deterministic rule eligibility vs actual evidence

**[Planned; current static rules provide execution results but no formal eligibility journal]**

- *Eligibility* is a deterministic, system-computed predicate over a rule and
  the current data window: required source categories have live heartbeats,
  reference tables are populated, the query passes the Validator, and its
  declared inputs exist. Eligibility is computed before execution and
  journaled per run.
- *Evidence* is what an executed rule actually produced: result rows with
  contract fields (`severity`, `triggered_value`, `context` with evidence
  IDs).

An eligible rule that produced no rows yields "no finding", never
"source missing". An ineligible rule yields `rule_skipped` with a reason
(`source_unavailable`, `empty_reference`, `validation_failed`) — distinct
from a zero-result execution. Rule 18 (`source_silence`) exists precisely so
that absence of telemetry is itself a finding; silence is never interpreted
as absence of attacks.

For coverage reporting (`docs/detection-coverage.md`): only *executed*
rules with linked evidence can raise a technique above `not_tested`;
eligibility alone changes nothing.

---

## 8. LLM exact-input journaling and verdict evidence validation

**[Planned]** (Current Rule-Engine already validates generated SQL through
the Validator and journals proposals; what follows extends this to verdict
journaling.)

- The system assembles the LLM input as an explicit, ordered list of
  `event_id`s plus system-computed aggregates. The exact input ID list,
  prompt hash, model ID, and sampling parameters are journaled per call
  (`run_id`, input IDs, prompt hash, response, usage, errors).
- The model returns a verdict plus an evidence list. Validation before any
  write:
  1. every cited `event_id` was in the exact journaled input set;
  2. enum fields (verdict, severity) match the contract;
  3. deterministic fields the model emitted anyway (timestamps, counts,
     hashes) are recomputed by the system and replaced or rejected;
  4. quoted evidence matches the referenced records.
- Validation failure = downgrade (verdict recorded as
  `needs_review` with reason) or reject — never silent accept (INV-4).
- Model-failed outcomes (timeout, overflow, llm_error, budget) are journaled
  separately from model-judged negatives; missing terminal outcomes are
  tracked to zero.

Deterministic formulas:

```
verdict_acceptance = validated_verdicts / returned_verdicts
downgrade_rate     = downgraded / returned_verdicts   -- per downgrade reason
evidence_precision = verdicts_with_all_evidence_resolved / validated_verdicts
```

---

## 9. Deterministic asset proposals (no LLM)

**[Implemented for the existing LLM/audit sources; planned for range assets]**
Asset discovery is deterministic:

1. **Observer** (`agent/src/agent/observer/observer.py`) reads derived views
   (`spend_logs_extended`, `events_tool_calls`, `events_guardrails` over
   `litellm.spend_logs`, plus `audit_events`) and extracts candidates by
   type: `external_api` (api_base), `ai_agent` (user_id), `user` (end_user),
   `tool` (tool_name), `guardrail` (guardrail_name). `asset_key` is a
   normalized deterministic key (`observer/normalize.py`). Already-known
   keys are filtered; new candidates become `asset_proposals`
   (`action='create'`, `confidence=0.9` — a config constant, not a measured
   probability).
2. **Asset Promoter** (`agent/src/agent/asset_promoter.py`) moves proposals
   into `assets` (ReplacingMergeTree by `(asset_type, asset_key)`) when
   `status='approved'` (manual) or `status='draft'` and
   `confidence >= 0.9` (autopilot threshold), via the narrow
   `agent_asset_promoter` account (INSERT-only on `assets`).

The planned range extractor derives `host`, `network_service`, `account`, and
`process` proposals from `range_events`, with stable keys, first/last-seen
timestamps, and evidence IDs. These candidates initially remain drafts:
the existing constant `0.9` must not silently auto-promote a new range type.
A range type receives auto-promotion only through an explicit, versioned
policy with measured validation.

Idempotency: re-running the same window with unchanged inventory and code
produces zero new proposals; a violation is logged as a defect. The LLM is
never in this path.

---

## 10. Incident triage and campaign graph

**[Planned]** Source-first, canaries later.

- **Incident triage**: each `alert_incidents` row receives a disposition
  (`open` → `true_positive` / `false_positive` / `needs_review`) with
  reviewer and timestamp. Human labels are blind (reviewer does not see
  model verdicts before deciding) and never overwrite model output.
  Triage feeds static-rule tuning and suppression lists back through
  change control.
- **Campaign graph**: deterministic graph over incidents and events —
  nodes are incidents/entities (`src`, `principal`, `asset_key`), edges are
  explicit shared IDs (`flow_id`, `request_id`, `trace_id`) or versioned
  strong-feature correlation rules; ambiguous links are labeled `ambiguous`,
  not merged (INV-9). The graph reconstructs attack episodes for
  time-to-detect and recall scoring against ground truth.
- **Source first**: the graph is built from the deployed source categories
  (network, flow, WAF, auth, host) because they already carry strong
  features. **Canary tokens / honey artifacts are a later stage**: they are
  high-precision tripwires but add attack-surface and deployment complexity,
  so they enter only after the source-based graph is measured
  (tracked as an open decision, §15).

---

## 11. Operator UI — read-only deployment, no second worker

**[Implemented locally; detector deployment planned]** Per `docs/web-ui-spec.md`:

- NiceGUI/FastAPI backend bound to `127.0.0.1`, master-key auth; the browser
  talks only to this backend and never to ClickHouse, LiteLLM, Prometheus,
  Grafana, or Ollama directly.
- The UI is a read-only observation and approval surface over ClickHouse
  (Explorer, Live Monitor, proposals review, funnel charts). Its only
  writes are `job_runs`, `ui_audit`, and review status updates.
- **No second worker**: the UI must not run a concurrent agent loop. Any
  agent action through the UI (chat tools, "Run now", promotions) follows
  the same procedure as a local agent run: explicit approval, remote
  `agent-observer` stopped and confirmed stopped first, and the local
  process stopped before the remote one restarts (INV-8).
- Read-only local UI development against the remote lab does not require
  stopping the remote agent.

---

## 12. Grafana

**[Implemented]** Grafana on `lab-detector` is the dashboarding layer
(read-only ClickHouse user `grafana`, SELECT on `security_logs.*` and
`litellm.*`). Provisioned datasources and generated dashboards
(`scripts/gen_dashboards.py`, `grafana/provisioning/`) cover LiteLLM spend
and latency, agent Prometheus metrics, and range telemetry overviews.
Grafana displays; it never writes to ClickHouse and is not part of the
detection path — dashboards are reproducible from the tables, so their loss
is not data loss.

---

## 13. Retention boundaries

| Data | Table(s) | Retention / rule |
|---|---|---|
| LiteLLM spend | `litellm.spend_logs` | Source of truth, **SELECT-only** (INV-1); retention owned by LiteLLM, never by the agent |
| Range events | `security_logs.*_events`, `source_heartbeats` | TTL 90 days |
| Incidents | `alert_incidents` | TTL 365 days |
| Proposals, memory | `rule_proposals`, `asset_proposals`, `agent_memory` | ReplacingMergeTree / TTL 365 days (memory) |
| UI support | `job_runs`, `ui_audit` | Append-only; `ui_audit` TTL 90 days |
| Ground-truth journal | attacker-side ClickHouse | Append-only, hidden from defender until scoring freeze; short raw retention, journal preserved |
| Planned DLQ / ledger | `range_parse_dlq`, `event_consumption` | Proposed TTL 90 days, aligned with events |

Derived views/MVs over `spend_logs` are recoverable derived data and may be
recreated with approval; their source table is never modified.

---

## 14. Security, safety, and failure semantics

**Security controls [Implemented]:**

- Least-privilege ClickHouse accounts (§2, `clickhouse/init/02_users.sql`);
  shippers INSERT-only; reference tables operator-only.
- External provider keys exist only on `egress-proxy`; agents use virtual
  keys.
- Validator whitelist: `security_logs.*`, `system.*`; blacklisted functions
  `file`, `url`, `s3`, `remote`, `mysql`, etc.; per-user resource limits
  (`max_execution_time`, `max_memory_usage`).
- Presidio sanitization before `alert_incidents.context` (INV-6);
  `evidence` columns are short sanitized summaries; raw exploit traffic
  never lands in tracked artifacts — aggregates and sanitized IDs only.
- Every new playbook/window requires approval; controller actions are a
  logged event source.

**Failure semantics:**

- A failing rule must not break the Correlator loop: per-rule try/log,
  failure counted in Prometheus, other rules continue.
- Shipper parse failures: drop + error metric (DLQ planned); never silent
  `now()` timestamps, never partial contract rows.
- LLM failures: journaled as `model_failed` with reason; never retried
  silently beyond the controller budget; never counted as model-judged
  negatives.
- Absence of telemetry triggers rule 18 (`source_silence`) against
  `range_expected_sources`; `source_unavailable` is reported separately from
  zero coverage.
- Idempotency violations (duplicate proposals/incidents on identical input)
  are defects, not noise.

---

## 15. Deployment and run lifecycle

1. **Provision** (operator-run, never by developers): Terraform under
   `terraform/` creates VMs/interfaces/cloud-init; Ansible
   (`ansible/roles/vector_shipper`, group_vars `vector_configs`) deploys
   shipper templates per host group: router gets `suricata_eve`,
   `flow_logs`, `heartbeats`; targets get `http_access`, `auditd_execve`,
   `auth_journald`, `heartbeats`.
2. **Initialize schema**: `clickhouse/init/*.sql` applied via `make ch-init`
   (envsubst; `.env` is never read by agents). Reference tables
   `range_allowed_flows` / `range_expected_sources` are populated by the
   operator with exact tuples; `suppress_beaconing=true` only for routine
   telemetry, never for scenario C2.
3. **Pre-flight**: `vector validate` against the deployed Vector version per
   shipper; heartbeats visible for every expected source; funnel baseline
   F0–F1 non-empty.
4. **Experiment run**: pre-registered manifest, randomized blind windows,
   detector runs (`observe` / `correlate` / `propose`) per
   `docs/experiment-protocol.md`; ground truth frozen, then joined by
   evidence IDs for TP/FP/FN scoring.
5. **Agent run modes**: deployed `agent-observer` on `lab-detector`, or a
   local run against remote endpoints only after approval and remote-agent
   stop (INV-8). Local Compose infrastructure and local smoke are forbidden.
6. **Verification gates**: `make check` (ruff + mypy + pytest) green; MCP
   `scan_file` after edits, `scan_diff` before commit, `scan_project` at
   stage end; stage acceptance per `docs/pentest-range-test-plan.md`.

---

## 16. Key open decisions

| # | Decision | Options / notes |
|---|---|---|
| OD-1 | Canary tokens and honey artifacts | Deferred until the source-based campaign graph is measured (§10); adds precision but new attack surface |
| OD-2 | Parse DLQ storage | ClickHouse DLQ table vs. on-disk spool on shippers; affects DLQ-rate alerting |
| OD-3 | `event_consumption` write path | Correlator-emitted rows vs. a ClickHouse MV over incident evidence IDs; MV is derivable but constrains schema changes |
| OD-4 | Suricata IPS mode for prevention-level coverage | IDS today; prevention claims require executed blocked tests (`docs/detection-coverage.md`) |
| OD-5 | NetFlow collector replacement | GoFlow2 is a workaround (Vector 0.51 lacks a netflow source); revisit on Vector upgrade |
| OD-6 | Exact target app image versions/digests and pre-registered vulnerabilities | Carried from `docs/pentest-range-design.md` §8 |
| OD-7 | External attack providers/models and rate limits for the series | Pre-registered per series; cost comparison is an experiment variable |

---

## 17. Traceability

### 17.1. Requirements

| ID | Requirement | Status |
|---|---|---|
| SYS-R-001 | Multi-category range telemetry (IDS, flow, firewall, HTTP, auth, host) with a shared event contract | Implemented |
| SYS-R-002 | Deterministic, idempotent event identity (`event_id`) and raw-line preservation | Implemented |
| SYS-R-003 | Parse failures are counted and never silently repaired; persistent DLQ | Partially (metrics implemented; DLQ planned) |
| SYS-R-004 | Source-health heartbeats and silence detection for every expected source | Implemented |
| SYS-R-005 | Deterministic static detection rules over the contract view, executed periodically | Implemented |
| SYS-R-006 | Egress policy enforcement with logged violations as detection signals | Implemented |
| SYS-R-007 | Per-event consumption ledger with exclusive primary class and no double counting | Planned |
| SYS-R-008 | Deterministic rule eligibility distinct from executed evidence | Planned (execution exists; formal eligibility/journal planned) |
| SYS-R-009 | LLM calls journaled with exact input event_id lists; verdict evidence validated before write | Planned |
| SYS-R-010 | Deterministic, LLM-free asset discovery and gated promotion, including non-LLM range assets | Partially (existing sources implemented; range host/service/account/process extraction planned) |
| SYS-R-011 | Blind human incident triage; labels never overwrite model output | Partially (schema implemented; blind workflow planned) |
| SYS-R-012 | Campaign graph from explicit IDs / versioned strong-feature rules; source-first, canaries later | Planned |
| SYS-R-013 | Operator UI read-only over the lab; never a second agent worker | Partially (local UI implemented; detector deployment planned) |
| SYS-R-014 | Grafana dashboards are read-only and reproducible from tables | Implemented |
| SYS-R-015 | `spend_logs` SELECT-only; retention boundaries per §13 | Implemented |
| SYS-R-016 | All LLM SQL through the Validator; agent privileges never extended | Implemented |
| SYS-R-017 | Blind protocol: ground truth hidden until scoring freeze | Implemented (process) |
| SYS-R-018 | Funnel and cost metrics are system-computed with documented formulas | Implemented (formulas); Planned (ledger-exact counts below F2) |
| SYS-R-019 | No real addresses/hostnames/secrets in tracked artifacts | Implemented |
| SYS-R-020 | One-way shipper trust: INSERT-only, no reads, no reference-table access | Implemented |

### 17.2. Solutions

| ID | Solution | Status |
|---|---|---|
| SYS-S-001 | Contract tables + `range_events` union view (`09_range_sources.sql`) | Implemented |
| SYS-S-002 | Vector range templates with deterministic IDs, `raw` capture, parser versioning (`vector/range/`) | Implemented (validated 2026-12-02, Vector 0.51) |
| SYS-S-003 | `source_heartbeats` + `range_expected_sources` + rule 18 | Implemented |
| SYS-S-004 | Static rules 11–18 + Correlator (`rules/static/`, `correlator.py`) | Implemented |
| SYS-S-005 | nftables zone policy on `range-router`; bifrost egress chokepoint | Implemented |
| SYS-S-006 | `event_consumption` ledger + primary-class derivation (§6) | Planned |
| SYS-S-007 | Eligibility journal per run (§7) | Planned (partially via rule 18 / Prometheus today) |
| SYS-S-008 | LLM call journal + verdict evidence validator (§8) | Planned (Rule-Engine proposal journaling + SQL Validator implemented as the first slice) |
| SYS-S-009 | Observer + Asset Promoter, ReplacingMergeTree assets (§9) | Partially (existing sources implemented; non-LLM range extractors planned) |
| SYS-S-010 | Triage dispositions on `alert_incidents` + campaign graph builder (§10) | Planned (disposition columns implemented) |
| SYS-S-011 | NiceGUI backend, `127.0.0.1`, master-key auth, job_runs/ui_audit (§11) | Partially (local UI implemented; detector service/tunnel planned) |
| SYS-S-012 | Grafana provisioning + read-only `grafana` CH user (§12) | Implemented |
| SYS-S-013 | TTLs and account model (§13, `02_users.sql`) | Implemented |
| SYS-S-014 | sqlglot Validator (`agent/src/agent/validator.py`) | Implemented |
| SYS-S-015 | Experiment manifest + frozen ground truth + evidence-ID join | Implemented (process; per `docs/experiment-protocol.md`) |
| SYS-S-016 | Range parse DLQ table + reroute (§4.2) | Planned |

### 17.3. Verification

| ID | Verification | Method |
|---|---|---|
| SYS-V-001 | Contract normalization correctness | pytest: `agent/tests` (range_normalize, observer normalize) — `make test` |
| SYS-V-002 | Shipper templates compile and enforce the contract | `vector validate --skip-healthchecks` on all templates (done 2026-12-02); re-run on deployed version before rollout |
| SYS-V-003 | Malformed records are dropped and counted, never timestamp-faked | Template review + shipper error metrics + rule 18 behavior |
| SYS-V-004 | Every expected source has a live heartbeat; silence fires | Rule 18 execution against staged heartbeat gap (H-series test) |
| SYS-V-005 | Static rules execute and produce contract-conformant incidents | Correlator run + `make test-validator`; incident rows inspected |
| SYS-V-006 | Egress policy denies and logs | nftables counters + firewall/flow events during H-series |
| SYS-V-007 | Ledger accounting: `sum(countBy(primary_class)) == ingested events`; no double counting | Reconciliation query per window (planned, with SYS-S-006) |
| SYS-V-008 | Eligibility journaling matches executed-rule log | Run-journal diff (planned, with SYS-S-007) |
| SYS-V-009 | Every verdict evidence ID ∈ journaled input set; downgrades recorded | Verdict-journal audit query (planned, with SYS-S-008) |
| SYS-V-010 | Asset idempotency: repeat window run yields zero new proposals | Observer replay check (`docs/agent-metrics-and-experiments.md` §2.1) |
| SYS-V-011 | Triage labels independent of model output | Blind-review protocol audit per `docs/experiment-protocol.md` |
| SYS-V-012 | Campaign edges only from IDs/versioned rules; ambiguous labeled | Graph build audit (planned, with SYS-S-010) |
| SYS-V-013 | UI exposes no infra credentials and runs no agent loop | Config review + `web-ui-spec.md` conformance; INV-8 procedure |
| SYS-V-014 | Grafana user has SELECT only; dashboards rebuild from provisioning | `02_users.sql` grants; `scripts/gen_dashboards.py` |
| SYS-V-015 | No write path to `litellm.spend_logs` | Grant audit (`02_users.sql`); code grep for spend_logs writes |
| SYS-V-016 | Validator rejects non-SELECT / blacklisted functions | pytest validator suite (`make test-validator`) |
| SYS-V-017 | Detector outputs join to ground truth only after freeze | Experiment protocol checklist per run |
| SYS-V-018 | Funnel numbers reproduce from ledger/tables alone | Recompute from SQL during experiment runs |
| SYS-V-019 | Tracked files contain no real addresses/secrets | MCP `scan_diff` / `scan_project`; pre-commit hooks |
| SYS-V-020 | Shipper account cannot SELECT or write reference tables | Grant audit (`02_users.sql`); negative test query as `vector` |

### 17.4. Requirements → solutions → implementation → verification matrix

| Requirement | Solution | Implementation artifacts | Verification |
|---|---|---|---|
| SYS-R-001 | SYS-S-001, SYS-S-002 | `clickhouse/init/09_range_sources.sql`, `vector/range/*.yaml` | SYS-V-001, SYS-V-002 |
| SYS-R-002 | SYS-S-002 | `vector/range/*.yaml`, `agent/src/agent/range_normalize.py` | SYS-V-001, SYS-V-002 |
| SYS-R-003 | SYS-S-002, SYS-S-016 | `vector/range/*.yaml`; DLQ table (planned) | SYS-V-003 |
| SYS-R-004 | SYS-S-003 | `source_heartbeats`, `range_expected_sources`, `rules/static/18_source_silence.sql`, `vector/range/heartbeats.yaml` | SYS-V-004 |
| SYS-R-005 | SYS-S-004 | `rules/static/11..18_*.sql`, `agent/src/agent/correlator.py`, `clickhouse/init/06_rules.sql` | SYS-V-005, SYS-V-016 |
| SYS-R-006 | SYS-S-005 | `terraform/`, `ansible/` router/firewall roles, `rules/static/17_forbidden_egress.sql`, `range_allowed_flows` | SYS-V-006 |
| SYS-R-007 | SYS-S-006 | Planned: `event_consumption` schema + consumers | SYS-V-007 |
| SYS-R-008 | SYS-S-007 | Planned: eligibility journal; today: rule 18 + Prometheus counters | SYS-V-008 |
| SYS-R-009 | SYS-S-008 | Planned: verdict journal; today: `rule_proposals.validation_log`, `agent/src/agent/validator.py`, `rule_engine.py` | SYS-V-009, SYS-V-016 |
| SYS-R-010 | SYS-S-009 | `agent/src/agent/observer/`, `agent/src/agent/asset_promoter.py`, `clickhouse/init/04_assets_mcp.sql`, `07_proposals.sql` | SYS-V-010 |
| SYS-R-011 | SYS-S-010 | `alert_incidents.disposition*` (`06_rules.sql`); blind workflow per protocol | SYS-V-011 |
| SYS-R-012 | SYS-S-010 | Planned: campaign graph builder | SYS-V-012 |
| SYS-R-013 | SYS-S-011 | `agent/src/agent/ui/`, `clickhouse/init/30_ui.sql`, `docs/web-ui-spec.md` | SYS-V-013 |
| SYS-R-014 | SYS-S-012 | `grafana/provisioning/`, `scripts/gen_dashboards.py`, `02_users.sql` | SYS-V-014 |
| SYS-R-015 | SYS-S-013 | `02_users.sql`, TTLs in `03_logs.sql`, `06_rules.sql`, `09_range_sources.sql`, `30_ui.sql` | SYS-V-015 |
| SYS-R-016 | SYS-S-014 | `agent/src/agent/validator.py`, `02_users.sql` | SYS-V-016 |
| SYS-R-017 | SYS-S-015 | `docs/experiment-protocol.md`, attacker-side journal | SYS-V-017 |
| SYS-R-018 | SYS-S-006, SYS-S-015 | Formulas in `docs/agent-metrics-and-experiments.md`; ledger (planned) | SYS-V-018 |
| SYS-R-019 | SYS-S-013, process | `.gitignore`, `.env.example`, MCP scan rules (`AGENTS.md`) | SYS-V-019 |
| SYS-R-020 | SYS-S-013 | `02_users.sql` shipper grants | SYS-V-020 |

### 17.5. Explicit non-claims

The following are **planned, not implemented**: `event_consumption` ledger
and primary-class accounting (SYS-S-006), parse DLQ table (SYS-S-016),
formal eligibility journaling (SYS-S-007), LLM verdict journaling with
evidence validation beyond SQL proposals (SYS-S-008), blind triage workflow
and campaign graph (SYS-S-010 beyond the disposition columns), canary
tokens (OD-1), Suricata IPS prevention (OD-4), non-LLM range asset
extractors, and the deployed detector UI service. Any document or metric
asserting these exist is a defect; coverage statuses for them are at most
`not_tested` in `docs/detection-coverage.md`.
