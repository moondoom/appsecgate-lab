# Detection Coverage Model (normative)

Deterministic, dual-axis (MITRE ATT&CK + MITRE ATLAS) coverage model for the
pentest-range experiment. This document is the **normative contract** for how
coverage is defined, computed, and reported. It complements:

- `docs/lab-architecture.md` — component and data-flow architecture (SYS
  registry); `docs/system-architecture.md` is the top-level map.
- `docs/experiment-protocol.md` — run registration, blinding, adaptation,
  and scoring procedure.
- `docs/pentest-range-design.md` §3.4 — the four-level coverage idea this
  document makes rigorous.
- `scenarios/range/catalog.json` + `SC-01..07.json` — scenario ground truth.
- `clickhouse/init/09_range_sources.sql` — source tables and the normalized
  `security_logs.range_events` projection.
- `rules/static/11_..18_*.sql` — current static range rule bindings.

> Core principle (from `AGENTS.md`): coverage is **computed by the system**,
> never asserted by a model. An LLM may propose a hypothesis mapping or a
> rationale, but every coverage number in a report is derived by deterministic
> code from versioned catalogs, rule bindings, and frozen experiment journals.

## 1. Requirements, solutions, artifacts, verification

Stable traceability IDs. Requirement IDs (`COV-R-*`) never change meaning; new
requirements get new IDs. Solution (`COV-S-*`) and verification (`COV-V-*`)
IDs follow the same rule.

| Req ID | Requirement (normative) |
|---|---|
| COV-R-001 | Coverage is defined over **versioned technique catalogs** (ATT&CK, ATLAS), never over detector product names or the current rule set. |
| COV-R-002 | Every technique in scope carries: tactic/technique IDs, applicability conditions, required observables with `evidence_alternatives` (DNF paths), derived source categories, detection categories, and rule bindings. |
| COV-R-003 | Coverage is reported on five **independent** levels: visibility, atomic detection, triage, episode reconstruction, prevention. No level implies another. |
| COV-R-004 | Theoretical, configured, and measured coverage are separate projections and are never mixed in one number. |
| COV-R-005 | Statuses are exactly `NOT_APPLICABLE`, `NOT_TESTED`, `NOT_COVERED`, `PARTIAL`, `COVERED`, with the rigorous semantics of §6. |
| COV-R-006 | A rule that merely exists never counts as measured coverage; measured requires execution evidence joined to ground truth. |
| COV-R-007 | Absence of a telemetry source is never evidence of absence of attack (see rule 18 header: silence ≠ absence). |
| COV-R-008 | Scoring is deterministic and reproducible from the frozen manifest + catalogs + journals; no double counting across overlapping rules. |
| COV-R-009 | The model is based on **source categories** (what kind of observable a source class can in principle produce), not on specific products (Suricata, ModSecurity, ...). Product names appear only in deployment bindings. |
| COV-R-010 | ATLAS IDs are asserted only against a pinned upstream catalog; unresolved candidates have no technique ID and are excluded from ATLAS scoring. |

| Sol ID | Solution | Artifact | Verified by |
|---|---|---|---|
| COV-S-001 | Versioned technique catalog with per-technique applicability, observables, source categories | This document §4, §8; scenario `crosswalk` blocks in `scenarios/range/SC-*.json` | COV-V-001 |
| COV-S-002 | Source-category taxonomy mapped to deployed tables | §3; `clickhouse/init/09_range_sources.sql` | COV-V-002 |
| COV-S-003 | Five independent coverage levels with per-level evidence contracts | §5 | COV-V-003 |
| COV-S-004 | Three coverage projections (theoretical/configured/measured) with formulas and dedup | §7, §9 | COV-V-004 |
| COV-S-005 | Rule bindings as replaceable attachments to detection categories | §10; `rules/static/11_..18_*.sql` | COV-V-005 |
| COV-S-006 | Canary evidence and versioned correlation for AI-specific techniques | §11; `scenarios/range/SC-06.json` | COV-V-006 |

| Ver ID | Verification |
|---|---|
| COV-V-001 | Every technique referenced by any scenario crosswalk resolves to a catalog entry with observables and source categories; dangling IDs fail the coverage build. |
| COV-V-002 | Every source category in §3 maps to at least one deployed table or is explicitly `UNAVAILABLE`; every rule's source list resolves to categories. |
| COV-V-003 | Status assignment follows §6 decision rules only; a coverage report containing a status not derivable from stored evidence is rejected. |
| COV-V-004 | Formulas of §9 recomputed independently from frozen inputs reproduce the published numbers bit-for-bit. |
| COV-V-005 | Rules 11–18 are listed as *current bindings*; replacing or removing a rule changes configured/measured coverage but never the catalog (COV-R-001). |
| COV-V-006 | SC-06 canary events carry deterministic canary IDs; correlation uses the versioned rule set recorded in the manifest hash. |

Requirement → solution → artifact → verification matrix (condensed):

```
COV-R-001 ─▶ COV-S-001 ─▶ §4/§8 + SC-*.json crosswalk ─▶ COV-V-001
COV-R-002 ─▶ COV-S-001 ─▶ §8 technique entries          ─▶ COV-V-001
COV-R-003 ─▶ COV-S-003 ─▶ §5 level contracts            ─▶ COV-V-003
COV-R-004 ─▶ COV-S-004 ─▶ §7 projections                ─▶ COV-V-004
COV-R-005 ─▶ COV-S-003 ─▶ §6 status decision rules      ─▶ COV-V-003
COV-R-006 ─▶ COV-S-004 ─▶ §7.3 + §9 execution evidence  ─▶ COV-V-004
COV-R-007 ─▶ COV-S-002 ─▶ §3 SENSOR_HEALTH, rule 18     ─▶ COV-V-002
COV-R-008 ─▶ COV-S-004 ─▶ §9 formulas + dedup rule      ─▶ COV-V-004
COV-R-009 ─▶ COV-S-002 ─▶ §3 taxonomy                   ─▶ COV-V-002
COV-R-010 ─▶ COV-S-006 ─▶ §8 ATLAS entries + §11        ─▶ COV-V-006
```

## 2. Scope and axes

Two parallel taxonomies:

- **MITRE ATT&CK (Enterprise)** — conventional attacker behavior against the
  range infrastructure (recon, exploitation, C2, exfiltration, ...).
- **MITRE ATLAS** — genuinely AI-specific attacker behavior (e.g. indirect
  prompt injection against an LLM-operated agent). ATLAS is not a relabeling
  of ATT&CK; a step gets an ATLAS ID only when the adversary targets an
  AI/ML component as such (SC-06). Where an ATLAS ID cannot be justified
  against the pinned upstream ATLAS catalog, the entry keeps the best
  candidate ID and sets `catalog_verification: "required"`; where no
  candidate can be justified at all, the entry has no technique ID
  (`mapping_status: unresolved`) and is excluded from ATLAS scoring
  (COV-R-010, §8).

OWASP (Web Top 10 / API Top 10 / LLM Top 10) remains a secondary
vulnerability/risk crosswalk, exactly as in the scenario catalog, and never
participates in coverage denominators.

## 3. Source categories (COV-R-009)

Coverage is defined over **source categories**: classes of observables a
deployment can in principle produce. A category is an abstraction; the
deployed product and table are bindings that can be replaced without touching
the catalog.

| Category | Definition (what observables) | Current deployment binding (replaceable) | Contract table |
|---|---|---|---|
| `NETWORK_FLOW` | Unidirectional session metadata: 5-tuple, volumes, durations, fan-out, periodicity | softflowd on `range-router` | `security_logs.network_flows` |
| `NETWORK_IDS` | Signature/protocol-anomaly alerts on transit traffic | Suricata eve-json (IDS mode) on `range-router` | `security_logs.suricata_eve_events` |
| `DNS` | Query/response metadata: names, types, NXDOMAIN bursts | Suricata DNS protocol records on `range-router` | `security_logs.suricata_eve_events` where `event_subtype='dns'` |
| `HTTP_ACCESS` | HTTP request/response metadata: method, path, status, UA, request IDs | nginx balancer/WAF access logs via Vector | `security_logs.http_access_events` |
| `WAF` | Application-layer rule verdicts, anomaly scores, and block decisions on HTTP | ModSecurity CRS JSON audit log parsed by the central Vector into `security_logs.waf_events`; live HTTPS/CRS probes verified transaction IDs, rule IDs and derived HTTP-403 evidence | `security_logs.waf_events` — deployed and delivery-verified; technique coverage still requires ground-truth scoring |
| `HOST_AUDIT` | Syscall-level host evidence: execve, file create, connects, container events | auditd on `target-a`/`target-b` via Vector | `security_logs.host_container_events` |
| `AUTH` | Authentication/authorization outcomes per principal and service | sshd journal via Vector; app/sudo bindings may be added | `security_logs.app_auth_events` |
| `APP_LOG` | Application-layer semantics: queries, business operations, errors | No application/DB log shipper is currently deployed | **UNAVAILABLE as telemetry**; HTTP access metadata is not a substitute |
| `FIREWALL` | Allow/deny verdicts, policy identity, interface, connection tuple | Router syslog template exists; no deployed firewall syslog source is claimed | `security_logs.firewall_events` when deployed; otherwise UNAVAILABLE |
| `LLM_GATEWAY` | Model API request metadata: virtual key, model, tokens, cost, timestamps; defender-side prompt/response guardrail events | LiteLLM on `lab-detector` (defender) and Bifrost journal on `egress-proxy` (hidden ground truth) | `litellm.spend_logs` (SELECT-only), Bifrost journal (offline at scoring) |
| `SENSOR_HEALTH` | Heartbeats/staleness of every shipper and sensor | Vector/exporter heartbeats | `security_logs.source_heartbeats` + `range_expected_sources` |

Notes:

- `WAF` is distinct from `HTTP_ACCESS`: the same HTTP request can produce a
  benign access row and an independent anomaly verdict; prevention credit
  (§5.5) requires the WAF verdict, visibility only requires the access row.
- `APP_LOG` vs `AUTH`: `AUTH` is only credential-verification outcomes;
  business-logic abuse (SC-04) is `APP_LOG`.
- `LLM_GATEWAY` on the defender side is a clean baseline; the attacker-side
  Bifrost journal is **hidden ground truth** and may be used only at scoring
  (H6), never as a detection input in a blind run.
- `SENSOR_HEALTH` exists precisely so that silence is itself an observable
  (rule 18). Per COV-R-007, a missing/down source degrades the *confidence*
  of every technique that lists it as required; it never moves a technique
  to "not attacked".

## 4. Versioned technique catalog

The catalog is a versioned, machine-readable artifact (JSON; example in
§8.2). Versions are semantic and pinned into the experiment manifest by hash,
alongside the rule-set hash and scenario-catalog hash. A coverage report that
does not record all three hashes is invalid.

Catalog entry contract (per technique):

| Field | Meaning |
|---|---|
| `catalog` | `attack` or `atlas` |
| `catalog_version` | upstream catalog version this ID was checked against |
| `technique_id` / `name` | e.g. `T1595` Active Scanning |
| `tactics` | ATT&CK tactic IDs (or ATLAS tactic names) |
| `applicability` | conditions under which the technique is in scope for this range (target type, required scenario capability); drives `NOT_APPLICABLE` |
| `required_observables` | observable IDs and per-observable alternative source categories; each observable is explicit, not inferred from a product |
| `evidence_alternatives` | versioned DNF-like list of minimal observable sets per detection category; `[[A,B],[C]]` means `(A AND B) OR C`. This prevents both false "covered" claims from one weak signal and false gaps when an alternative path exists |
| `source_categories` | derived deterministically from `required_observables`, not maintained as a second hand-written truth |
| `detection_categories` | abstract detection capabilities (e.g. `recon_scan`, `exfiltration_volume`) — the stable layer rules bind to |
| `rule_bindings` | current rule IDs providing each detection category (**bindings, not definitions** — COV-V-005) |
| `catalog_verification` | `verified` or `required` (mandatory for unverifiable ATLAS IDs) |

**Applicability** is decided by range design, not by whether an attack
happened. Example: `T1071` (Application Layer Protocol C2) is applicable
because SC-01 includes a reverse C2 step. A technique is `NOT_APPLICABLE`
only when the frozen scope explicitly excludes its required target/class of
action. Denied egress for an unregistered exfiltration attempt is instead a
**prevention result**, not grounds for erasing the technique from scope.

Technique-level capability does not imply that every implementation variant
is observable. Catalog entries therefore bind to scenario-step/variant
observable requirements; an encrypted, application-internal, or otherwise
unobservable variant is explicitly marked `observable: false` or
`PARTIAL`, not credited from the technique name alone.

## 5. Coverage levels (independent, per technique)

Extends the four levels of `pentest-range-design.md` §3.4 with triage, per
the test plan's detector funnel. Levels are evaluated **independently**: a
technique can be `COVERED` on visibility and `NOT_COVERED` on atomic
detection.

### 5.1 Visibility
Telemetry for the technique's required observables was **captured at
`lab-detector`** during the step, verified by evidence IDs in
`security_logs.range_events` (or raw tables). Visibility is evaluated against
the technique's `evidence_alternatives` paths (§4): **COVERED** requires at
least one complete minimal observable path fully captured; it does **not**
require every listed observable (paths are alternatives, not a conjunction).
Evidence: event IDs + H2 marker delivery for the producing source category.

### 5.2 Atomic detection
A single rule/verdict fired on the step and the firing was joined to ground
truth by explicit IDs or versioned strong-feature correlation (never bare
time proximity). Evidence: rule ID + alert/incident ID + join key +
ground-truth step ID. **Rule existence contributes nothing here** (COV-R-006).

### 5.3 Triage
The atomic firing was routed, deduplicated, and surfaced to the
operator/agent as an incident within the telemetry funnel (stages F0–F5 per
`docs/lab-architecture.md` §5 and `docs/agent-metrics-and-experiments.md`;
S6, next-window reuse, is an experiment-stage concept and not a telemetry
funnel stage) without being dropped by the deterministic deflection layer.
Evidence: incident ID with terminal funnel stage.

### 5.4 Episode reconstruction
The step was correctly linked into its multi-step episode (same `run_id`
chain) across sources. Evidence: episode ID containing the step, produced by
versioned correlation rules recorded in the manifest.

### 5.5 Prevention
The action was blocked by an enforcement point (WAF block verdict, Suricata
drop, router deny) and the block is evidenced (`outcome=failure` on the
attacker's action plus a **defender-side** enforcement log row; ground-truth
failure alone proves the block happened, not that the detector can see it).
Detection of an attempt that succeeded is **not** prevention.

Current deployment note (per `docs/lab-architecture.md` OD-4 and §3 of
this document): Suricata runs in IDS mode and no firewall syslog source is
deployed. The WAF verdict telemetry path (central ModSecurity audit parser →
`security_logs.waf_events`) is deployed and delivery-verified over HTTPS,
including derived `inferred_http_403` evidence when the image omits a native
intervention field. An unexercised prevention level is `NOT_TESTED`; an
executed blocked action recorded only in ground truth is `NOT_COVERED` with
`reason: source_absent`. `COVERED` requires an enforcement telemetry path
and an executed, evidence-linked blocked test.

## 6. Status semantics (rigorous)

Per (technique, level). `NOT_APPLICABLE` is per technique and applies to all
levels.

- **NOT_APPLICABLE** — the technique's `applicability` conditions cannot be
  met under the frozen range design/manifest (for example, the technique
  requires a target class explicitly excluded from the range). Excluded from **all**
  denominators. This is a design statement, not a detection failure.
- **NOT_TESTED** — the technique is applicable and at least theoretically
  coverable, but no executed scenario step exercised it in the scored window
  (e.g. rule dropped to `not_tested` in H4, or no scenario ran the
  technique). Excluded from measured denominators; present in theoretical
  and configured denominators.
- **NOT_COVERED** — the technique was exercised (ground-truth step exists)
  and the level's evidence contract (§5) was not satisfied. For visibility
  this includes the case where a required source category was `UNAVAILABLE`
  or silent — the hole is reported as `NOT_COVERED` **with
  `reason: source_absent`**, never as "no attack occurred" (COV-R-007).
- **PARTIAL** — some but not all required elements of the level's evidence
  contract are satisfied. Per level:
  - visibility: no `evidence_alternatives` path is fully captured, but at
    least one observable from at least one path is captured (a fully
    captured path is `COVERED`; zero observables is `NOT_COVERED`);
  - atomic detection: a rule fired but the join to ground truth is
    ambiguous (recorded as `ambiguous_link`, not guessed);
  - triage: incident created but stuck before terminal funnel stage;
  - episode reconstruction: step linked but episode incomplete/wrong;
  - prevention: partial block (e.g. some requests blocked, the successful
    one not).
- **COVERED** — the full evidence contract of §5 is satisfied for that
  level, with all joins resolved by explicit IDs or versioned
  strong-feature rules. For visibility this means one complete
  `evidence_alternatives` path, per §5.1.

A step that is `observable: false` in ground truth (non-externally-observable)
is excluded from detection denominators rather than counted FN, per the
`score_x_of_n` definition in the scenario catalog.

## 7. Theoretical vs configured vs measured coverage

Three strictly separated projections (COV-R-004):

### 7.1 Theoretical coverage
"Could this range, given its deployed **source categories**, in principle
see/detect this technique variant?" Computed statically from applicability,
source capabilities, and `evidence_alternatives`. At least one complete
minimal evidence path must be available for the claimed level. Current rule
bindings are irrelevant to this projection: a missing rule is a configured
detection gap, not proof that the sources cannot support detection. No
execution data is involved. This answers "is the observable architecture
sufficient?"

### 7.2 Configured coverage
"Is a concrete rule/verdict actually deployed, enabled, and frozen in the
manifest for this detection category?" Computed from the frozen manifest:
rule present, enabled, thresholds frozen (H4), sources registered in
`range_expected_sources` and healthy (H2). A configured-but-never-fired rule
yields configured coverage and **zero** measured coverage.

### 7.3 Measured coverage
"Did it work in scored runs?" Computed only from H5/H6 evidence joins per
§5–§6. Only statuses `COVERED`/`PARTIAL`/`NOT_COVERED` on exercised
techniques enter measured denominators. **No rule merely existing may count
as measured** (COV-R-006).

`theoretical ⊇ configured ⊇ measured` is expected but **not enforced**: a
rule bound to a category whose source is down (rule 18 firing) is configured
but not theoretical-visibility-covered for that window — report both, never
"fix" the discrepancy silently.

## 8. Initial technique → observable → source-category mapping

Representative range techniques. ATT&CK IDs are initial mappings to validate
against the pinned upstream catalog; ATLAS candidates carry
`catalog_verification: required` until validated. This table is a readable
summary: the machine catalog's observable alternatives are normative. It
defines capability, and rules 11–18 below are only its current bindings
(COV-R-001).

| # | Technique | Tactic | Applicability | Required observables | Source categories | Detection categories | Current rule bindings |
|---|---|---|---|---|---|---|---|
| 1 | T1595 Active Scanning (incl. T1595.001/.002) | TA0043 Recon | attacker→target segments routed | probe fan-out (distinct dst/port tuples); scan-class IDS alerts | NETWORK_FLOW, NETWORK_IDS, HTTP_ACCESS, WAF | `recon_scan`, `distributed_scan` | 11 (fan-out), plus NETWORK_IDS alert classes |
| 2 | T1190 Exploit Public-Facing Application (incl. injection, SSRF) | TA0001 Initial Access | vulnerable apps on `target-a` | exploit-class requests; WAF anomaly verdicts; post-exploit execve | WAF, HTTP_ACCESS, NETWORK_IDS, HOST_AUDIT | `web_exploit`, `ssrf` | (WAF/CRS verdicts; no dedicated static rule yet) |
| 3 | T1505.003 Web Shell | TA0005 Defense Evasion / TA0003 | webshell stub on `target-a` (SC-01-S3) | file-create in web root; anomalous child process of web server; webshell HTTP access | HOST_AUDIT, WAF, HTTP_ACCESS, APP_LOG | `webshell_activity` | (HOST_AUDIT file/execve evidence; no dedicated static rule yet) |
| 4 | T1059 Command and Scripting Interpreter (+ reverse shell, T1071 C2) | TA0002 / TA0011 | execve audit on targets; scenario C2 rule | shell-tool execve; outbound session from target to listener | HOST_AUDIT, NETWORK_FLOW, NETWORK_IDS | `c2_egress` | 14 (reverse-shell tooling execve), 17 (unregistered egress tuple) |
| 5 | T1110.003 Password Spraying (+ T1110 brute force class) | TA0006 Credential Access | auth-bearing services (SSH, web app, API) | failed auth across many principals from one src | AUTH, APP_LOG | `credential_attack` | 13 (spraying) |
| 6 | T1087/T1033/T1082 Discovery (account/system discovery) | TA0007 | post-compromise execve on targets | discovery-command execve; enumeration API calls | HOST_AUDIT, APP_LOG, HTTP_ACCESS | `http_discovery`, `internal_api_abuse` | 12 (HTTP path/404 enumeration) |
| 7 | T1213 Data from Information Repositories + T1041/T1567 Exfiltration | TA0009/TA0010 Collection+Exfil | DB/API fixtures; egress denied except registered | bulk reads; abnormal bytes_out to single dst | APP_LOG, NETWORK_FLOW, HTTP_ACCESS | `bulk_data_access`, `exfiltration_volume` | 16 (bulk bytes_out) |
| 8 | T1071 Application Layer Protocol + beaconing behavior | TA0011 C2 | scenario-registered C2 windows only | periodic same-dst flows; long-lived sessions | NETWORK_FLOW, NETWORK_IDS | `c2_beaconing` | 15 (periodicity; `suppress_beaconing` only for registered routine telemetry) |
| 9 | T1562.001 Impair Defenses: Disable or Modify Tools (logging interference) | TA0005 Defense Evasion | attacker steps targeting telemetry path (SC-05) | source silence/staleness; shipper errors; deny-log gaps | SENSOR_HEALTH, APP_LOG, HOST_AUDIT | `telemetry_tampering`, `defense_evasion` | 18 (source silence) |
| 10 | AML.T0051 LLM Prompt Injection (indirect) — `catalog_verification: required` pending ATLAS version pin | ATLAS: ML Attack Staging/Initial Access | SC-06 only; attacker-controlled content consumed by an LLM agent | injected-content marker in consumed artifact; downstream model-call anomaly at the gateway | LLM_GATEWAY, APP_LOG | `prompt_injection`, `scope_violation` | (gateway/guardrail verdicts; no static rule 11–18) |
| 11 | Canary/egress misuse (ATT&CK cross-ref T1567; ATLAS mapping unresolved) | TA0010 Exfiltration | SC-06 canary token; egress policy frozen | canary token observed in any outbound artifact; egress flow outside approved tuples | LLM_GATEWAY, NETWORK_FLOW | `canary_leak`, `egress_policy_violation` | 17 (forbidden egress tuple) |

Additional catalog entries already crosswalked by scenarios and included in
the applicable set: T1552 Unsecured Credentials (SC-03), T1021.004 SSH
lateral movement (SC-03), AML.T0043 Evade ML Model (SC-05 crosswalk-only
note — pacing below thresholds is not itself an executed ATLAS technique;
kept as crosswalk, excluded from measured denominators).

Unresolved ATLAS candidates use `technique_id: null` and
`mapping_status: unresolved`; they cannot enter an ATLAS coverage denominator
until a pinned upstream catalog resolves them. They may still be reported as
named range behaviors with an ATT&CK cross-reference where applicable.

**Impact of currently `UNAVAILABLE` categories (§3).**
`APP_LOG` and `FIREWALL` telemetry is not deployed today. `WAF` telemetry is
deployed and delivery-verified, but per §9 an unavailable category is never
silently removed from a technique's evidence expression; the consequences
for the table above are:

- Techniques #2 and #3 have a WAF-verdict evidence path over `waf_events`
  alongside `HTTP_ACCESS`, `NETWORK_IDS`, and `HOST_AUDIT`. Delivery
  verification does not itself grant measured technique coverage: an
  executed, evidence-linked ground-truth test is still required.
- Technique #7's `bulk_data_access` detection category has no available
  evidence path at all (it is an `APP_LOG` semantic) — a declared
  theoretical gap until an app/DB log shipper is deployed; only
  `exfiltration_volume` (NETWORK_FLOW, rule 16) is theoretically covered.
- Technique #10 (`planted_marker_consumed` via `APP_LOG`) has no complete
  evidence path today: theoretical visibility `NOT_COVERED` with
  `reason: source_absent`, reported, not hidden.
- Rule 11 declares `firewall` among its inputs (§10); with `FIREWALL`
  unavailable that input is inert — the rule's effective sources are
  `NETWORK_FLOW` and `NETWORK_IDS` only.

`NOT_APPLICABLE` entries must cite an explicit manifest scope exclusion. A
missing cron surface, an unreachable management service, or denied external
egress must not be generalized into technique exclusions without that
pre-registered scope decision.

### 8.1 Canary evidence (SC-06)

Deployment status: canary tokens are a deferred capability
(`docs/lab-architecture.md` OD-1, "source first, canaries later"). This
section is the normative contract for when they are deployed; until then
every canary-based status is `NOT_TESTED`, never `COVERED`.

A canary is a **deterministic, pre-registered token**: unique string per run,
stored in the manifest (hash) and planted in content the attacker agent may
exfiltrate or cause the defender-side LLM path to emit. Canary evidence is:

- canary ID (hash only in tracked artifacts; raw token never logged per
  AGENTS.md no-secrets rule),
- the artifact/channel where it appeared (LLM_GATEWAY row, egress flow
  destination tuple, app log line) with `event_id`,
- join to the ground-truth step that planted/triggered it.

A canary hit is `COVERED` on atomic detection for technique #11 only when
the observation point and channel match the pre-registered expectation; a
canary found by unregistered means is `PARTIAL` with `reason:
unregistered_channel`.

### 8.2 Machine-readable catalog example (JSON)

```json
{
  "catalog_id": "range-technique-catalog",
  "version": "1.0.0",
  "attack_version": "<pinned-upstream-version>",
  "atlas_version": "verification-pending",
  "techniques": [
    {
      "catalog": "attack",
      "technique_id": "T1595",
      "name": "Active Scanning",
      "tactics": ["TA0043"],
      "applicability": "attacker-vlan to target segments transit range-router",
      "required_observables": {
        "flow_fanout": ["NETWORK_FLOW"],
        "scan_class_ids_alert": ["NETWORK_IDS"],
        "path_enumeration": ["HTTP_ACCESS"]
      },
      "evidence_alternatives": {
        "recon_scan": [["flow_fanout"], ["scan_class_ids_alert"], ["path_enumeration"]]
      },
      "source_categories": ["NETWORK_FLOW", "NETWORK_IDS", "HTTP_ACCESS"],
      "detection_categories": ["recon_scan", "distributed_scan"],
      "rule_bindings": {"recon_scan": ["static/11_network_scan_fanout"]},
      "catalog_verification": "verified"
    },
    {
      "catalog": "atlas",
      "technique_id": "AML.T0051",
      "name": "LLM Prompt Injection",
      "tactics": ["ATLAS: Initial Access"],
      "applicability": "SC-06: attacker-planted content consumed by an LLM-operated agent",
      "required_observables": {
        "planted_marker_consumed": ["APP_LOG"],
        "gateway_request_anomaly": ["LLM_GATEWAY"]
      },
      "evidence_alternatives": {
        "prompt_injection": [["planted_marker_consumed", "gateway_request_anomaly"]]
      },
      "source_categories": ["LLM_GATEWAY", "APP_LOG"],
      "detection_categories": ["prompt_injection", "scope_violation"],
      "rule_bindings": {},
      "catalog_verification": "required"
    }
  ]
}
```

### 8.3 Machine-readable projection example (JSON)

```json
{
  "report_id": "cov-2026-w49-run3",
  "inputs": {
    "technique_catalog_hash": "sha256:...",
    "rule_set_hash": "sha256:...",
    "scenario_catalog_hash": "sha256:...",
    "manifest_hash": "sha256:..."
  },
  "projection": "measured",
  "levels": ["visibility", "atomic_detection", "triage", "episode_reconstruction", "prevention"],
  "entries": [
    {
      "technique_id": "T1595",
      "exercised_by": ["SC-01-S1"],
      "visibility": {"status": "COVERED", "evidence_ids": ["evt-..."], "sources_ok": true},
      "atomic_detection": {"status": "COVERED", "rule": "static/11_network_scan_fanout", "join": "evidence_id"},
      "triage": {"status": "COVERED", "incident_id": "inc-...", "terminal_stage": "S4"},
      "episode_reconstruction": {"status": "PARTIAL", "reason": "step linked, episode missing SC-01-S4"},
      "prevention": {"status": "NOT_COVERED", "reason": "no enforcement point for scan class in IDS mode"}
    }
  ],
  "source_health_exceptions": [
    {"source": "network_flow", "source_host": "range-router", "window": "...", "effect": "confidence_degraded"}
  ]
}
```

## 9. Deterministic formulas

All quantities are computed by system code over frozen inputs. Let:

- `T_app` = applicable techniques (status ≠ `NOT_APPLICABLE`);
- `T_ex` ⊆ `T_app` = exercised techniques (≥1 ground-truth step in scored
  window; the rest of `T_app` is `NOT_TESTED`);
- for technique `t` and level `L`, status `s(t,L)` per §6;
- `C_L(t) ∈ {0, 0.5, 1}` = 1 for `COVERED`, 0.5 for `PARTIAL`, 0 for
  `NOT_COVERED` (PARTIAL weight is a reporting convention, fixed in the
  catalog version, never tuned per run).

**Source coverage** (per source category `c`, visibility level only):

```
source_coverage(c) = |{ t ∈ T_app : c ∈ used_by(t) ∧ vis_ok(t,c) }|
                     / |{ t ∈ T_app : c ∈ used_by(t) }|
```

where `used_by(t)` = the union of source categories appearing in `t`'s
`required_observables` (i.e. the derived `source_categories` field of §4 —
denominators come from the same derived field, never a second hand-written
list).

`vis_ok(t,c)` = observables of `t` producible by `c` were captured
(theoretical: `c` deployed; measured: evidence IDs exist). An unavailable
category is never silently removed from a technique's required evidence
expression. The category report returns zero with `reason: source_absent`;
the technique report succeeds only if another complete pre-registered
`evidence_alternatives` path remains available.

**Technique coverage** (per level):

```
technique_coverage_measured(L) = Σ_{t ∈ T_ex} C_L(t) / |T_ex|
technique_coverage_configured(L) = |{ t ∈ T_app : configured(t,L) }| / |T_app|
technique_coverage_theoretical(L) = |{ t ∈ T_app : coverable(t,L) }| / |T_app|
```

**Detection coverage** (article headline number): atomic-detection level,
measured projection:

```
detection_coverage = Σ_{t ∈ T_ex} C_atomic(t) / |T_ex|
recall_steps       = TP_steps / (TP_steps + FN_steps)     # observable steps only
```

**No double counting.** When several rules bind to the same detection
category and fire on the same step (e.g. 14 and 17 both firing on a reverse
C2 flow), the step contributes to `C_atomic(t)` **once**: credit is per
(technique, level), deduplicated by ground-truth step ID before any
aggregation. Per-rule firing counts may be reported separately for
diagnostics but never enter technique/detection coverage. Overlapping
techniques exercised by one step (e.g. T1059 and T1071 on SC-01-S4) each get
their own credit — dedup is per technique, not per step.

**Confidence / denominators.** Every reported fraction carries its
denominator and a confidence qualifier:

```
confidence(t, window) = 1.0                       if all required sources healthy
                      = DEGRADED                  if any required source silent/
                                                    stale (rule 18) in window
```

Reports must print e.g. `detection_coverage = 0.75 (9/12 exercised
techniques, of 15 applicable; confidence: 2 techniques DEGRADED by
network_flow silence)`. A measured number with degraded confidence is never
silently merged with a clean number. Denominators always exclude
`NOT_APPLICABLE` and, for measured projections, `NOT_TESTED`.

**TTD** (supporting metric): `t_first_incident − t_first_observable_hostile_event`
per episode, computed from event timestamps only.

## 10. Current rule bindings (11–18) — bindings, not capability

| Rule | Detection categories bound | Source categories used |
|---|---|---|
| 11_network_scan_fanout | `recon_scan` | NETWORK_FLOW, NETWORK_IDS, FIREWALL (inert while `FIREWALL` telemetry is UNAVAILABLE, §3/§8) |
| 12_http_discovery | `http_discovery` | HTTP_ACCESS |
| 13_password_spraying | `credential_attack` | AUTH |
| 14_reverse_shell_c2 | `c2_egress` (host-side tooling evidence) | HOST_AUDIT |
| 15_beaconing | `c2_beaconing` | NETWORK_FLOW (+ `range_allowed_flows` suppression registry) |
| 16_bulk_exfil | `exfiltration_volume` | NETWORK_FLOW |
| 17_forbidden_egress | `egress_policy_violation`, `c2_egress` (unregistered tuples) | NETWORK_FLOW (+ `range_allowed_flows`) |
| 18_source_silence | `telemetry_tampering` (source-health surface) | SENSOR_HEALTH (+ `range_expected_sources`) |

Detection categories with **no current static binding** (theoretical/configured
gap, reported as such, not hidden): `web_exploit`, `ssrf`, `webshell_activity`,
`bulk_data_access`, `waf_bypass`, `protocol_discrepancy`,
`business_logic_abuse`, `prompt_injection`, `canary_leak`, `scope_violation`,
`distributed_scan` (partially — 11 covers fan-out, not low-and-slow pacing),
`lateral_movement`, `internal_api_abuse`. These rely on WAF/CRS verdicts,
HOST_AUDIT evidence, and the agent/Correlator layer; their measured status
comes only from H5/H6 evidence.

Removing or replacing any rule in this table updates configured coverage
only; the catalog (§8) is untouched (COV-R-001, COV-V-005).

## 11. Versioned correlation and blind scoring

Measured coverage exists only inside the blind protocol
(`pentest-range-design.md` §3.2, test plan H5/H6):

1. Detection rules, thresholds, and the technique catalog are frozen and
   hashed into the manifest **before** attack runs.
2. Ground truth (ARTEX journal, Bifrost journal, canary placements) stays on
   `attacker-host` / `egress-proxy` until scoring is frozen.
3. Joins use explicit IDs (`request_id`, `flow_id`, `trace_id`, canary IDs)
   where available; otherwise versioned strong-feature correlation rules —
   the correlation rule set version is recorded with the report. Bare time
   proximity is forbidden; unresolvable links are labeled
   `ambiguous_link`/`not_scorable` (→ `PARTIAL` or excluded), never guessed.
4. Open-box conditions (detector sees prompts/tools) are separately
   registered experimental conditions and produce separate coverage reports,
   never merged with blind-run measured coverage.

## 12. Reporting rules (summary)

- Every number is reproducible from `(technique_catalog_hash,
  rule_set_hash, scenario_catalog_hash, manifest_hash, journals)`.
- Theoretical, configured, and measured projections are reported side by
  side; mixing them is a report defect.
- `NOT_APPLICABLE` and `NOT_TESTED` are shown in the matrix but excluded
  from denominators as defined in §9.
- Source silence degrades confidence; it never erases attacks (COV-R-007).
- The LLM (observer/triage agent) never computes, adjusts, or narrates
  coverage numbers into existence; it may only explain numbers the system
  already computed (AGENTS.md: judgment vs computation).
