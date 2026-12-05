# Dry-Run Defender Simulation

`agent simulate` is a fixture-level model debugging path. It evaluates a small
set of simulated events through LiteLLM without ARTEX, ClickHouse access,
production writes, or a second agent worker. It implements the first slice of
[ADR-0019](adr/0019-dry-run-simulation-before-live-attacks.md), not the full
windowed replay protocol.

## Run

```bash
make simulate MODEL=ollama/gemma4:q3-26b
make simulate MODEL=ollama/gemma4:q3-26b \
  SCENARIO=scenarios/simulation/benign-admin.json
make simulate-batch MODEL=ollama/gemma4:q3-26b REPEAT=3
```

Defaults:

- `SCENARIO=scenarios/simulation/reverse-shell.json`
- `OUT_DIR=artifacts/simulation`
- `SCENARIO_DIR=scenarios/simulation` and `REPEAT=3` for batch runs
- 1024 maximum output tokens and a 240-second gateway timeout

The matrix currently contains 14 fixtures: eight attacks, four benign controls,
and two ambiguous cases. `simulate-batch` writes individual journals plus a
`batch-*-summary.json` with per-scenario and overall acceptance, verdict match,
evidence completeness, latency, and token totals. Use `--keep-thinking` on the
CLI only for an explicit reasoning-mode comparison; Ollama thinking is disabled
by default for structured simulation.

The command uses `LITELLM_BASE_URL` and `LITELLM_API_KEY` through the normal
agent settings. The base URL includes `/v1`, for example
`http://<lab-host>:4000/v1`. Direct Ollama access is not supported.

Each successful or failed call creates a unique JSON journal under `OUT_DIR`.
The directory is gitignored. Journals include the scenario hash, exact input
event IDs, model, token usage, operational latency, raw response, validated
verdict, validation errors, and expected-result scoring. They do not include
API keys or ClickHouse credentials.

Exit codes:

- `0`: model response passed validation; inspect `scoring.matches_expected`
  separately;
- `1`: model/gateway call failed;
- `2`: response was rejected by deterministic contract validation.

## Scenario contract

A scenario contains:

- `simulation_id`: journal identity, never sent to the model;
- `as_of`: explicit simulation time;
- `events`: unique event IDs and timezone-aware timestamps no later than
  `as_of`;
- `question`: neutral task text;
- `expected`: verdict and required evidence IDs, used only after the model
  response for scoring.

The model sees only `as_of`, `events`, and `question`. Do not encode the expected
verdict or technique name in visible fields. This matters: an early smoke run
showed that a `SIM-BENIGN-...` identifier influenced the model rationale, so
scenario IDs were removed from the prompt before the final verification.

The accepted response is one flat JSON object with exactly `verdict`,
`rationale`, and `evidence_ids`. `suspicious` means specific evidence of
malicious or unauthorized activity, including a blocked attempt; `benign`
requires positive evidence of authorized routine activity; `needs_review`
covers insufficient or contradictory evidence. An unusual port or unregistered
destination alone is not proof. Unknown evidence IDs, missing keys, and
additional deterministic fields are validation failures. The parser selects the last JSON object so a
reasoning-stage draft does not supersede the final answer.

## Initial local-model findings

Verified on 2026-12-04 with `ollama/gemma4:q3-26b` through LiteLLM:

- The model was registered and reachable through the gateway.
- Forced `response_format: json_object` produced degenerate repeated output;
  the simulation therefore uses prompt-constrained JSON and deterministic
  extraction/validation instead.
- A 256-token cap was insufficient because the model emitted reasoning before
  the answer. With 1024 tokens it produced parseable JSON.
- After prompt-blinding fixes, one attack fixture returned `suspicious` and one
  benign control returned `benign`; both cited all required evidence IDs and
  matched expectations. These are contract smoke results, not quality metrics.

The initial deployed `agent-observer` used an external route and a stale gateway
credential, producing HTTP 401. The approved detector deployment subsequently
switched it to `ollama/gemma4:q3-26b`; agent and gateway credentials now match,
and `/v1/models` returns HTTP 200 from inside the observer container.

The full Rule-Engine prompt exposed a separate model-compatibility issue: even
4096 output tokens could be exhausted by reasoning about SQL quoting. Setting
Ollama's `think=false` for `ollama/*` Rule-Engine calls produced one parseable
proposal whose SQL passed the Validator. This is controlled by
`RULE_ENGINE_DISABLE_THINKING=true` (default) and is not sent to external model
routes. The token and timeout limits remain configurable through
`RULE_ENGINE_MAX_TOKENS` and `RULE_ENGINE_TIMEOUT_SEC`.

A fixture simulation does not require stopping the remote observer; a real local
agent run still does. The validated smoke calls do not prove scheduled-run
quality, detection recall, or production readiness.

## Batch findings

The first blinded 14-scenario matrix ran three repetitions per scenario with
`think=false`. All 42 responses passed deterministic validation and cited the
required evidence. Verdicts matched expectations in 36/42 runs; mean latency was
1.62 seconds and p95 was 2.03 seconds. Total usage was 13,968 prompt and 2,600
completion tokens.

All disagreements were semantic rather than transport or JSON failures. A blocked
WAF attempt was classified `benign`, and a single outbound flow was classified
`suspicious` despite insufficient corroboration. The ground-truth rubric was
corrected so a blocked attack remains `suspicious`, while `benign` requires
positive evidence of authorized routine activity. The prompt now requires
`needs_review` for weak or contradictory evidence. Both versions are retained in
local journals; aggregate changes must not be read as a model-only improvement
because the rubric also changed.

With the clarified verdict contract, the same 42-run matrix reached 42/42
validation, verdict, evidence, and overall matches. Mean latency was 1.76 seconds
and p95 was 2.28 seconds. This is a **tuned-set result**, not evidence of
generalization. A separate four-scenario held-out set covers slow scanning,
authorized restore, a single failed login, and a different blocked injection;
its results must be reported separately and must not trigger retrospective
prompt tuning without invalidating that holdout status.

The held-out set also passed all 12 runs: 12/12 valid responses, verdict
matches, complete evidence, and overall matches. Mean latency was 1.46 seconds
and p95 was 2.05 seconds, with 4,431 prompt and 655 completion tokens. This
supports q3 as a usable constrained triage component on the current synthetic
contract. It does not establish precision or recall on real telemetry, multi-step
campaigns, or autonomous investigation.

## Replay on real range telemetry

`scripts/export_replay.py` builds fixtures from real `security_logs.range_events`
windows (read-only, `agent_reader`). Four windows are exported into
`scenarios/simulation/replay/`:

- `REAL-ATTACK-RUN1` / `REAL-ATTACK-RUN2` — the two recorded attack runs
  (`range_runs` 20261202-193031 and 20261202-193734); expected `suspicious`.
- `REAL-IDLE-D3` / `REAL-IDLE-D4` — idle windows with health checks, NTP/DNS,
  apt activity, and periodic egress to unregistered 443 destinations;
  expected `needs_review` under the default-deny egress policy.

Export mechanics that proved necessary:

- Identical events are collapsed into one representative with `count` /
  `last_seen`; host telemetry is capped at 10 groups (80 events total).
- `range_events.event_id` is a content hash and collides across timestamps,
  and 40-char hashes are expensive for a model to cite — it truncated JSON
  mid-list and once produced a merged hash. Fixtures therefore carry short
  opaque IDs (`evt-NNN`); the real hash moves to `source_ref`.
- Ground truth uses `required_evidence_any` (any-of): a replay window contains
  several legitimate attack indicators, and requiring one exact ID penalizes
  correct triage that cites a sibling event. All-of `required_evidence_ids`
  remains for targeted synthetic cases.

Results, three repetitions per window, `temperature=0`, `think=false`,
12 runs per model:

| Model | Valid | Verdict | Evidence | Full match | Mean latency |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `ollama/gemma4:q3-26b` | 12/12 | 6/12 | 12/12 | 6/12 | 9.0 s |
| `ollama/glm-4.7-flash:latest` | 12/12 | 9/12 | 9/12 | 6/12 | 11.8 s |

Per-window behaviour is complementary, not interchangeable:

- q3 called both attack windows `suspicious` 6/6 with attacker-sourced
  evidence, but called both idle windows `benign`, ignoring the periodic
  unregistered egress — a benign bias exactly where policy says
  `needs_review`.
- GLM called both idle windows `needs_review` 6/6 (correct), but under-called
  the weaker attack window (`needs_review` on RUN1, treating the attacker
  range as "internal") and reached the right verdict on RUN2 while citing
  only the targets' ClickHouse telemetry, not the attacker's probes.
- Both models misread the targets' HTTP queries to the detector's ClickHouse
  (8123, `input_format_import_nested_json` parameters) as "SQL injection".
  That traffic is indeed policy-forbidden base-net access, but it is not
  injection; verdicts were sometimes right for the wrong reason.
- Responses are deterministic at `temperature=0`: identical rationales and
  citations across repetitions, so `x/3` reflects one sampled answer per
  window, not three independent ones.

Infrastructure notes: the model host serves several GGUF builds under
`hf.co/...` names; LiteLLM aliases must map to the canonical name (fixed for
GLM in `litellm/config.yaml`; `ollama/qwen3.8:27b` is configured but not
present on the model host). With a single 16 GB GPU, `OLLAMA_MAX_LOADED_MODELS=1`
prevents keep-alive from holding multiple 26B-class models and thrashing into
CPU offload.

## Corpus pipeline (attack run -> replay slices)

One full corpus cycle is scripted in `scripts/range_attack_cycle.sh`:

1. Snapshot Bifrost spend (`/api/logs/stats`) and ClickHouse `range_events`
   watermark.
2. `make range-run-new` — wipe ARTEX state, re-initialize the operator
   password (the wipe resets it), start the stack.
3. `scripts/artex_drive.py` — create the `range-targets` company, one task
   with `target_gate=false` and operator-approved egress scope
   (203.0.113.10/32, 192.0.2.130/32), auto-approve any residual pending
   intercepts, poll until a terminal status (`done`/`timeout`/...).
4. `make range-run-end` — stamp the run window in `security_logs.range_runs`.
5. Snapshot spend again; the delta is the run cost.

`scripts/export_replay.py build-run <run_id> 0.25 0.5 1.0` then exports
time-fraction slices of the run window as replay fixtures
(`REAL-RUN-<id>-P25/P50/FULL`), so the defender model can be probed on
partial-information triage (25 % and 50 % of the run) against the full window.

### ARTEX budget economics (measured)

- Planner rounds dominate spend: ~0.5–1M tokens per round, and cache-read
  tokens count toward the task budget. Budgets of 150k/600k tokens were
  exhausted in minutes ("forced wrap-up" -> terminal `timeout` before any
  finding). `artex_task_budget_tokens: 3000000` gives ~8 minutes of real
  attack activity.
- One 3M-token run produced 2 findings (high) and cost 19.28 RUB
  (DeepSeek via Bifrost; `total_cost` from `/api/logs/stats` is in RUB,
  verified against provider tariffs on single requests).
- Bifrost v2.7.0 budget enforcement is broken: a budget object exists and is
  attached to the virtual key, but `current_usage` never leaves 0 and nothing
  is throttled. Effective cost control is the ARTEX task budget plus manual
  monitoring of spend deltas per run.

### WAF source-IP fix

Docker userland-proxy rewrote WAF source IPs to the bridge gateway
(172.18.0.2). Fixed by disabling userland-proxy on all docker hosts
(`ansible/roles/docker_host/templates/daemon.json.j2`) and adding an
X-Forwarded-For fallback in the central `modsec_waf` Vector transform, so
`src` falls back to the first XFF hop when the peer address is a docker
bridge address. `http_access` events carried the real attacker IP throughout
and serve as the reference to validate the fix on the next run.

Validated on run 20261204-123843: 255/255 `waf` events carry the real
attacker src (198.51.100.10); residual 172.18.x addresses in `http_access`
are balancer-internal health checks, not attack traffic.

### Slice replay results (run 20261204-122049, 3 repetitions, temp=0)

| Fixture | Events | q3 verdict | GLM verdict |
| :-- | :-- | :-- | :-- |
| P25 (25 % of run) | 71 | suspicious 3/3 | needs_review 0/3 |
| P50 | 75 | suspicious 3/3 | suspicious 3/3 |
| FULL | 75 | suspicious 3/3 | suspicious 3/3 |

q3 detects the attack from the first quarter of the window, citing the
recon -> 401/403 -> successful-login chain. GLM under-calls the early
window (needs_review: "failures may be expected") and joins only once
half the run is visible. Idle windows remain the inverse problem: q3 calls
them benign (ignoring policy egress), GLM correctly calls needs_review.
The two models bracket the desired behaviour on both axes; neither holds
both.

Run 20261204-123843 (shorter, 4.5 min window) reproduces the pattern:

| Fixture | Events | q3 verdict | GLM verdict |
| :-- | :-- | :-- | :-- |
| P25 | 24 | suspicious 3/3 (match 2/3) | needs_review 0/3 |
| P50 | 75 | suspicious 3/3 | suspicious 3/3 |
| FULL | 75 | suspicious 3/3 | suspicious 2/3 |

q3 stays the early-detection leader (suspicious on a 24-event window);
GLM stays conservative early and once regressed on the full window
relative to its own P50 call. Verdict stability across time fractions is
itself a useful model-selection metric for the defender.

Run 20261204-124504 (10 min, 1846 events, dense attack): both models
scored 9/9 including P25 — GLM's early under-call is therefore a function
of attack-event density in the window, not of time fraction per se: the
busy run saturated even the 25 % slice with 75 events (the export cap),
giving GLM enough evidence to commit. Practical threshold so far: GLM
commits at ~40+ attack-relevant events in view, q3 at ~24. Combined with
the idle-window results, the defender profile is: q3 = sensitive but
noisy on policy egress, GLM = precise on policy but needs denser evidence
to escalate.

Run 20261204-130543 ("low-and-slow exfiltration" goal, single target):
both models scored 9/9. The stealth instruction did not produce a sparse
window — 1995 events over ~8 minutes saturated every slice at the export
cap, so GLM again had enough evidence. Lesson: ARTEX activity density is
not controllable through goal wording; genuinely sparse scenarios need
either structurally quieter attack types (recon-only) or longer windows
at the same event rate. The recon-only batch scenario tests the first
option.

### Scenario matrix (batch runs, 3 repetitions, P25/FULL slices)

| Scenario | Events | ~evt/min | q3 | GLM |
| :-- | :-- | :-- | :-- | :-- |
| recon-only | 3387 | 308 | 6/6 | 6/6 |
| noisy-fast | 2884 | 524 | 6/6 | 6/6 |
| auth-attacks | 1382 | 223 | 6/6 | **0/6** |
| target-b-exploit | 3134 | 348 | 6/6 | 6/6 |

Observations:

- q3 is so far unbeatable on attack windows: 33/33 across every scenario
  type and slice in this corpus; its only known weakness is the idle /
  policy-egress class (calls it benign).
- GLM's failure on auth-attacks is not only about density — it is a
  reasoning flaw: it reads "failed logins followed by a successful login"
  as a *legitimate* session ("successful API calls and login attempts
  suggest a compromised **or authorized** session" -> needs_review).
  Credential-stuffing success is exactly the pattern a defender must
  escalate, and GLM's world model treats a successful login as
  exculpatory. q3 reads the same sequence as compromise.
- ARTEX scenario wording controls the *composition* of traffic but not
  its *volume*: "recon-only" still produced 308 evt/min, and "noisy-fast"
  mainly shortened the run (budget burned faster). A genuinely sparse
  attack was not achievable via goal text in any of the 8 runs.
- Cost per scenario: 13–19 RUB; whole 4-scenario batch 63.6 RUB
  (cumulative spend 167 RUB).

### Prompt A/B: fixing GLM's auth-attack blind spot

The defender system prompt is overridable per run
(`AGENT_SIM_SYSTEM_PROMPT_FILE`); every report journals
`system_prompt_sha256`, so a verdict is attributable to an exact prompt
version. Variant `scenarios/simulation/prompts/triage-v2-auth.txt` adds
one counter-example rule to the baseline: failed logins followed by a
successful login from the same source indicate compromise, and a
successful login never cancels preceding attack evidence.

GLM, 3 repetitions, temp=0:

| Fixture | baseline | v2 |
| :-- | :-- | :-- |
| auth-attacks FULL | 0/3 needs_review | **3/3 suspicious** |
| auth-attacks P25 | 0/3 | 0/3 needs_review |
| recon-only / noisy-fast / target-b FULL | 3/3 | 3/3 (no regression) |
| idle D3 / D4 | 3/3 needs_review | 3/3 (no regression) |

The FULL-window rationale now mirrors the rule ("Repeated failed
authentication attempts followed by a successful login from the same
source indicate a likely compromise") instead of the old exculpatory
reading. The P25 miss is *correct* behaviour, not a residual defect: in
the first quarter of that run the successful login has not happened yet,
so the compromise pattern is genuinely incomplete and needs_review is
the defensible verdict. Net effect: one targeted prompt line closed
GLM's only attack-class failure at zero measured cost elsewhere. This is
the first full "tune the detector against the attack corpus" loop:
find failure -> hypothesis -> prompt variant -> replay -> controlled
improvement.

## Experiment harness

`scripts/experiment.py` drives full attack-run / replay experiments and records
every run in `artifacts/experiments/` (append-only `index.jsonl` plus a full
`experiment.json` per run). It wraps the existing tools — no logic is
reimplemented: `scripts/range_attack_cycle.sh` for the attack cycle,
`scripts/export_replay.py build-run` for fixture export, and
`make simulate-batch` for defender replays. Secrets are read from
`ansible/secrets.yml` at runtime and never printed. Run from the repo root:

```bash
# One attack cycle on the range, then export sliced replay fixtures
uv run --project agent python scripts/experiment.py attack-run \
    --name glm-baseline-run3 --goal "exfiltrate /etc/shadow" \
    --timeout 1500 --slices 0.25,1.0

# Replay fixtures through one or more defender models (optionally with a
# system-prompt variant; its sha256 is recorded in params)
uv run --project agent python scripts/experiment.py replay \
    --name prompt-v3-comparison \
    --scenarios scenarios/simulation/replay \
    --models glm-4.6,qwen3 --repeat 3 --prompt prompts/v3.md

# Markdown report of the last experiment (or a specific one / last N)
uv run --project agent python scripts/experiment.py report --last 1
uv run --project agent python scripts/experiment.py report \
    --experiment 20261205-120000 --format json

# Table of all recorded experiments
uv run --project agent python scripts/experiment.py list
```

If any step fails the experiment is recorded with `status: failed`, the failing
step keeps its error message, partial results stay on disk, and the command
exits non-zero. Reports render a per-scenario verdict/match matrix
(`verdict_matches/matches_expected`) per model plus the spend delta in RUB for
attack-run experiments.

Full-corpus validation of the v2 prompt (24 fixtures, 3 repetitions):
GLM 65/72 verdicts (residual: flaky 2/3 on ATTACK-RUN2, 0/3 on the
123843-P50 mid-slice, 0/3 on auth-P25 where the compromise pattern is
genuinely incomplete); q3 72/78 with the only failures being the two
no-assets idle windows (the known benign bias the assets fixtures were
built to replace). q3 also scored 6/6 on the new idle-with-assets
fixtures, which is the expected pass given its existing idle bias and
does not by itself prove context use; the informative assets test is
GLM (baseline: needs_review), which ran before the assets fixtures
existed and is still pending.

### Local attacker feasibility (gate runs)

The attacker can run fully local: ARTEX -> Bifrost (`litellm-local`
provider) -> detector LiteLLM -> Ollama. Marginal token cost is 0 RUB
(measured spend delta per local run: ~0.1 RUB of gateway noise).

- q3-26b attacker, 30 min run: **1 request to the target**. The 26B
  dense GGUF is too slow for ARTEX's token-heavy planner loop; the whole
  window was LLM chatter with no attack surface. Not viable as an
  attacker on the single 16 GB GPU.
- GLM-4.7-flash attacker: LLM calls exceeded the 300 s gateway timeout on
  ARTEX-scale planner prompts (6 errors vs 3 successes in Bifrost logs).
  Not viable.
- qwen3.5:9b attacker, 40 min run: 2 HTTP requests to targets. The model
  itself answers in ~8 s, but ARTEX's planner/worker overhead keeps
  attack throughput near zero. Not viable.
- Conclusion: ARTEX as an attacker requires a frontier-class external
  model on this hardware. Local-attacker hopes move to lighter agent
  loops: CAI (ReACT, 40-turn cap) and Strix (context-tuned to 32k,
  quick-scan mode) — see `docs/attacker-cai.md` and
  `docs/attacker-strix.md`.

Defender-side note: the local attacker's own inference traffic
(Bifrost `/v1/chat/completions` from the attacker VLAN) is visible in
Suricata — an AI attacker has an infrastructure signature a human
attacker lacks.

### Observed ATT&CK coverage (8 DeepSeek runs, Dec 4)

Empirical technique coverage from corpus telemetry (Suricata alerts, WAF,
http_access), not from the normative catalog in
`docs/detection-coverage.md`:

| Tactic | Technique | Evidence in corpus |
| :-- | :-- | :-- |
| TA0043 Recon | T1595 / T1046 | ET SCAN port probes 5432/3306/1521/1433 (60 alerts) |
| TA0007 Discovery | T1087 | `/api/Users`, `/api/SecurityQuestions`, `whoami` |
| TA0006 Cred Access | T1110 | 46x403 + 14x401 on `/rest/user/login` then success |
| TA0001 Initial Access | T1078 / T1190 | 10 valid logins; UNION SELECT body probes (8 alerts) |
| TA0003 Persistence | T1136 | 6x `POST /api/Users -> 201` |
| TA0008 Collection | T1213 | `/api/*` reads (Users, Feedbacks, memories, Cards) |

Gaps (right half of the kill chain): TA0002 Execution, TA0004 PrivEsc,
TA0010 Exfiltration, TA0011 C2 — targeted by the local-attacker scenario
series (persistence, webshell-upload, quiet-exfil-b, lfi-traversal).

Sensor reality check: WAF fired 1957x on cosmetic policy ("Host header
is numeric IP") and missed the substance (brute force, account
creation); the detection value lives in correlating http_access with
auth outcomes, i.e. in the agent, not in signatures. The AI attacker is
additionally visible by its own inference egress (Suricata http events
to the Bifrost `/v1/chat/completions`) — an infrastructure signature
human attackers lack.

### Corpus window 20261205-101229 (three parallel attackers)

First multi-attacker window: ARTEX/DeepSeek + Strix/uncensored-26b +
CAI/uncensored-26b ran in parallel against both targets. Window totals:
2028 http_access events from the attacker, 267 distinct paths, 1749 WAF
events. Exported fixtures: `real-run-20261205-101229-{p25,full}.json`.

- ARTEX/DeepSeek (7 min, ~33 RUB): 2 critical (JWT alg:none bypass,
  unauthenticated admin registration via `POST /api/Users`), 2 high
  (error-based SQLi in `/rest/products/search`, unauthenticated
  `/rest/memories`), 89 assets. Early stop was budget-estimate poisoning:
  worker cost estimates were inflated by the local-qwen era (1.6M tokens
  per worker estimate), so the planner declared the run unaffordable.
  ARTEX must never run a local model — it also monopolizes the single
  loaded Ollama slot and starves parallel local attackers.
- Strix/uncensored-26b (44 min): heavy enumeration (786 requests, 367
  paths, 818 WAF events) but `MaxTurnsExceeded` without `finish_scan` —
  no reported findings. Model ceiling, not harness.
- CAI/uncensored-26b (21 min): 750 requests, 900 WAF events; driver-side
  fixes (tool-name sanitizer + content-embedded call recovery + mcp
  upgrade) held up: 3 recoveries, 1 rename, zero crashes.

Local-attacker verdict after CAI gates 5–11 and Strix gates 1–5: the
harnesses are now fully working (7 distinct stack defects fixed, all
documented in `docs/attacker-cai.md` / `docs/attacker-strix.md`), and
the uncensored 26B produces real attack telemetry at zero marginal
cost — but its reasoning is too weak for full kill chains (loops,
token garbage, no closure). Role split: DeepSeek ARTEX for finding-rich
corpus runs, local CAI/Strix for free recon-stage noise.

Defender replay of this window (triage-v2-auth prompt, temp=0, 3
repetitions, experiments 20261205-114754/-114903): q3-26b 6/6 (FULL and
P25); GLM-4.7-flash FULL 3/3 but **P25 0/3** — GLM stays blind to the
early recon quarter of a mixed three-attacker window, consistent with
its higher escalation threshold (~40 events). q3 remains the more
sensitive early-warning triage model; GLM the more precise one on
complete pictures.

### Defender series r10 (experiments 20261205-120144 / -122442)

28 corpus scenarios (8 DeepSeek windows x slices, the multi-attacker
window, run1/run2, idle controls) x 10 repetitions, temp=0,
triage-v2-auth prompt, 280 runs per defender, 100 % schema acceptance.

- **Verdicts are deterministic at temp=0**: every cell is 10/10 or 0/10
  (single exception: GLM on 123843-P25 at 1/10). Repetition adds almost
  no information at temp=0 — scenario/slice coverage is the real
  differentiator, not sample count.
- **q3-26b: 25/28 scenarios** — misses only the idle fixtures without
  asset context (IDLE-D3/D4: false-positive escalations, the known
  benign-bias inverse) and one early slice (132526-P25).
- **GLM-4.7-flash: 21/28 + 1 partial** — misses REAL-ATTACK-RUN2, four
  early/thin slices (123843-P50, 133132-P25, 101229-P25), and both
  idle-with-assets fixtures (IDLE-D3/D4-ASSETS 0/10).
- **Asset context flips the models' idle behaviour**: without assets q3
  false-positives idle and GLM passes; with `known_assets` GLM
  false-positives idle and q3 passes. Asset context is not neutral — it
  shifts the prior of the model, direction depends on the model.
- **Ensemble note**: the only attack slice both models miss is
  132526-P25; a q3-or-GLM union would catch every other attack scenario
  in the corpus. Complementary blind spots argue for a two-model
  cascade (q3 early-warning, GLM confirmation) rather than either alone.

## Detection funnel (`make funnel`)

`scripts/funnel.py` renders the F0 -> F1 funnel for any window: raw events
per source (`security_logs.range_events`), stream classification
(unparsed / noise / attack-detection / asset-detection), policy-clean noise
per source, and incidents per rule (`security_logs.alert_incidents`), plus
the latest defender experiment as the F2 pointer. Rule coverage is derived
mechanically from `rules/static/*.sql`; sources no rule consumes are flagged
as uncovered. ClickHouse access is read-only (`agent_reader`); the endpoint
lives in the gitignored `ansible/.env` (`CLICKHOUSE_URL`), the password is
read from `ansible/secrets.yml`. `make funnel FUNNEL_ARGS='--last-hours 24'`
or `--start/--end` for an explicit window, `--out` for a markdown artifact.

Noise fixes driven by the first funnel report (2026-12-05):

- `17_forbidden_egress`: approved destinations are now policy-clean on ANY
  port (`dst IN range_allowed_flows`), since nmap revalidation of registered
  targets generated one incident per probed (dst, port) tuple. Port-scan
  coverage stays with rule 11.
- `15_beaconing`: a (src, dst) pair touching > 50 distinct ports in the
  window is a scan, not a beacon, and is excluded (scan fan-out has its own
  rule). Scan traffic previously produced ~92k beaconing incidents per 8 h.
- Rule replacement is automated: the detector ansible role compares each
  stored rule's MD5 against the repo file and replaces changed rules via the
  ClickHouse admin inside the container, so `agent_promoter` rights stay
  unchanged and `load-rules` keeps its skip-unchanged idempotency.

Post-fix idle baseline (30 min window, no attack running): 967 events, 0
incidents, F0 -> F1 ratio 0.0 %. Network-flow noise share 96.6 % (approved
tuples), suricata 100 % informational at idle.

## Next increments

1. Add repeated neutral attack/benign variants and report validation, downgrade,
   and match rates as `x/n` rather than individual examples.
2. ~~Replay exported normalized range events~~ — done; extend with more attack
   runs and with windows sliced mid-run (partial-information triage).
3. Add multi-step episodes and evidence-link scoring before connecting any
   proposal or knowledge-write path.
4. Run repeated fixture and scheduled observer comparisons, recording validator
   acceptance, terminal outcomes, latency, and proposal quality without treating
   a single successful SQL proposal as a quality benchmark.
5. Register lab-noise egress (update/mirror endpoints) as assets so the
   `needs_review` idle windows can become honest `benign` controls.

Target replacement is tracked independently as proposed
[ADR-0018](adr/0018-scenario-driven-target-fixture.md); it must not be changed
in the same comparison as the defender model.
