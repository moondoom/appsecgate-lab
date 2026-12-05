# AGENTS.md

Instructions for AI agents and developers. Project: autonomous LLM-stack auditing
(LiteLLM + ClickHouse + observer agent).

## Language

All communication, comments, docstrings, documentation and commit messages are in
**English**. Never write rules, comments or docs in Russian.

## Commands (everything via `make`)
```bash
make init           # .env + uv sync
make check          # lint + typecheck + test (before committing)
make test           # pytest; make test-validator — Validator tests
make up / down      # docker compose of the stand
make smoke          # end-to-end stand check
make ui             # operator Web UI (NiceGUI) locally against the remote lab
make simulate       # dry-run model triage over simulated events, no ClickHouse
make simulate-batch # repeated fixture matrix with aggregate model-quality metrics
```

## Remote lab debugging

- The deployed stand is `appsecgate-lab`, with the project in
  `~/appsecgate-lab` on the remote SSH host. See `docs/local-debugging.md`.
- Never start local Compose infrastructure or the local smoke test. Local
  `make up`, `make up-full`, `make up-gpu`, `make up-automation`, `make down`,
  `make clean`, and `make smoke` are forbidden.
- Local agent execution and debugging are allowed through `make observe`,
  `make correlate`, `make propose`, and `make serve`, but only when ClickHouse,
  LiteLLM, and all other infrastructure endpoints point to `appsecgate-lab`.
- Before any local agent run, stop the remote `agent-observer` and confirm that
  it is stopped. Stopping or restarting it requires explicit approval. Stop the
  local agent before restarting the remote one; never run both concurrently.
- Normal local-agent writes through the existing `agent_*` accounts are
  allowed. Every other remote mutation requires explicit approval immediately
  before execution, including file edits, synchronization, deployment,
  container operations, volumes, configuration, and administrative DB writes.
- Never delete or modify irrecoverable data or source-of-truth tables.
  `litellm.spend_logs` is SELECT-only: no writes, schema changes, deletion,
  truncation, dropping, or storage rewrites.
- Views and materialized views may be created, changed, or recreated with
  explicit approval when their contents are recoverable derived data. Their
  source tables and irrecoverable destination data remain protected.
- The actual SSH address and user live only in the user-managed, gitignored
  `.env.lab`. Never add RFC1918 addresses, internal SSH users, or credentials
  to tracked files.
- LLM requests go through LiteLLM at `:4000/v1`, not directly through Ollama.
- Local NiceGUI Web UI development is allowed only against remote ClickHouse and
  LiteLLM. Bind the UI to `127.0.0.1`, keep master-key authentication enabled,
  and route every browser request through the local backend. Browsers never call
  infrastructure services directly.
- Read-only local UI development does not require stopping the remote agent.
  Before any local agent action through the UI (agent chat tools, Run now,
  proposals, or promotions), follow the same approval and remote-agent stop
  procedure as for a local agent run. A UI process must never become a second
  concurrent agent worker. See `docs/web-ui-spec.md`.

## Python
- **uv only**: `uv sync --locked`, `uv run ...`. No `pip install`, no manual venvs.
- Dependencies are edited in `agent/pyproject.toml`, then `make lock`; commit `uv.lock`.
- Python 3.12, ruff, mypy, pytest. Tests are mandatory for normalize, the MCP parser and the Validator.

## Security — MCP only

No local scanners (gitleaks, semgrep, trivy). All scanning goes through AppSecGate MCP tools:

| Trigger | MCP tool | What it checks |
| :--- | :--- | :--- |
| After editing a file | `scan_file(path)` | SAST, secrets, IaC — one file |
| Before committing | `scan_diff()` | Everything in the diff |
| After a stage (A–I) | `scan_project()` | The whole project |
| A finding is found | `get_fix_context(id)` → fix → `verify_fix(id, status)` | Context + verification |
| False positive | `submit_feedback(id, type=FALSE_POSITIVE, reason=...)` | No reason — not allowed |

Full scenario and cheat sheet: `docs/mcp-scan-skill.md`.
Cline reads these rules automatically from `.clinerules`.

**Rules:**
1. Secrets live only in `.env` (gitignored). The repo has `.env.example` with placeholders.
2. After editing **any** file run `scan_file`. Do not skip it.
3. Findings `critical`/`high` are fixed right away via `get_fix_context` + fix + `verify_fix`.
4. False positives: `submit_feedback` with a reason. Ignoring without a reason is not allowed.
5. At the end of each stage — `scan_project`. The result must be 0 findings or everything documented.
6. **Never read or interact with the working `.env`** — it is gitignored and holds live secrets.
   Everything secret-related is edited only in `.env.example` (placeholders); actual values are
   put into the local `.env` by the user manually.

## Rules for LLM-generated SQL
- All LLM-generated SQL goes through the Validator (`sqlglot`: SELECT only, whitelist of tables
  `security_logs.*` and `system.*`, blacklist of functions `file`/`url`/`s3`/`remote` and others). No bypass.
- The agent has no write rights on `alert_rules`. ClickHouse users: `agent_reader`,
  `agent_writer`, `agent_promoter` — do not extend their rights.
- Presidio filtering is mandatory before writing to `alert_incidents.context`.

## Process
- Work through stages A–I of the plan; after each stage — `make check` and commit the result.
- Deviations from the source document are recorded as ADRs in `docs/adr/`
  and indexed in `docs/decisions.md`.
- Small commits, Conventional Commits style (`feat:`, `fix:`, `chore:`, `docs:`, `test:`).
- Do not add libraries that are not in `pyproject.toml` without updating the lock file and justifying the change.

## Repository layout
```
.
├── AGENTS.md / Makefile / docker-compose.yml
├── .pre-commit-config.yaml / .gitignore / .env.example
├── agent/         # Python agent (uv project)
├── clickhouse/    # Init scripts
├── litellm/prometheus/vector/grafana/  # Service configs
├── rules/static/  # Static SQL rules
├── scripts/       # Shell wrappers
└── docs/          # Documentation and decisions
```

## Rule: model output is for judgment, not computation

Any value the system can compute deterministically MUST be computed by the
system, never requested from the model. The model's job is judgment under
uncertainty (correlation hypotheses, proposal rationale, explanation). The
system's job is anything with a mathematically correct answer (SQL validation,
counting, line numbers, timestamps, IDs, hashes, path normalization,
metric aggregation).

If a field has a single correct value derivable from inputs, the model must
not be asked to produce it.

Two sub-rules:

1. **Deterministic values → system computes, model never sees.** Examples:
   `timestamp`, `id`, `sha256(...)`, counts, sums, `spend_logs` aggregates.
   If the model outputs these, it's a spec bug — remove the field from the
   model contract and compute it in the agent code.
2. **Model judgment → system verifies against ground truth.** Model output
   that is not free text (rule SQL, verdicts, confidence) is deterministically
   verified before any write — the SQL Validator, enum checks, and
   whitelists/blacklists are that verifier. Verification failure = downgrade
   or reject, never silent accept.

### Spec-writing checklist (before any experiment/baseline run)
For every field in the model output contract:
- [ ] **Deterministic** → remove from model contract; system computes.
- [ ] **Judgment** → keep; add a deterministic verifier; define the
      downgrade/reject action.
- [ ] **Mixed** (e.g. "quote + hash") → split. Never bundle.

Unclassifiable → mixed → split.

### Smoke before baseline
Before any multi-run experiment or baseline (`docs/agent-metrics-and-experiments.md`),
run a small smoke and check:
- [ ] 0% of deterministic fields are model-produced.
- [ ] No single downgrade/reject reason dominates at ~100% — if it does,
      either the spec asks for something the model cannot deliver, or the
      verifier is wrong; fix before the baseline.
- [ ] At least one full pipeline pass (observe → correlate → propose)
      survives end-to-end.

A 100% downgrade rate in smoke is a spec bug, not a model limitation.

### When in doubt
If the question is "can the model do X?" and X has a correct answer that is
computable, the answer is "don't ask". If X requires judgment, ask, then
verify. There is no third case.

## Workflow: Plan vs Act
- **Plan** — architecture, spec analysis, feature decomposition, complex bug
  debugging (>2 iterations in Act). Does not edit files.
- **Act** — implement the plan step, edits, tests, run commands.
- If a task is "add a rule", "fix a test", "update a field" — Act, no Plan.
- Act-model stuck for 2–3 iterations → switch to Plan.
- Architectural deviations are recorded in `docs/adr/` following
  `docs/adr/README.md`.

## What NOT to do
- No `subprocess` with `shell=True`.
- No logging prompts or raw secrets.
- No direct Ollama calls — LLM only through LiteLLM at `:4000/v1`.
- No extending `agent_reader` / `agent_writer` / `agent_promoter` rights.
- No bypassing the SQL Validator, even "for debugging".
- No "improving" ClickHouse schemas of source-of-truth tables — only new
  derived views with approval (see Remote lab debugging).
- No refactoring that wasn't requested.
- No `try/except` around invariants "just in case".

## Definition of Done
A task is complete when:
1. `make check` is green (ruff + mypy + pytest).
2. MCP scan is clean: `scan_diff` before commit, `scan_project` at stage end —
   0 findings or every finding documented/handled per the MCP rules.
3. Changes match one plan stage (A–I); architectural deviations are recorded in
   `docs/adr/` and indexed in `docs/decisions.md`.
4. No invariant violated (`spend_logs` SELECT-only, Validator unbypassed,
   Presidio before `alert_incidents.context`, no local infra).
5. No new production dependencies without `make lock` and justification.

Any item missing — task NOT complete.

## When to stop and ask
- The task requires violating an invariant (e.g. writing to
  `litellm.spend_logs`, bypassing the Validator).
- A test fails and it's unclear whether code or test is right. Never "update
  the test to match the code" without understanding WHY it failed.
- The task requires a new production dependency.
- The task requires a remote mutation not covered by the allowed local-agent
  writes (approval needed immediately before execution).
- The task goes beyond one plan stage.

## Context & Cache Economy Protocol (Kimi Code)

Goal: strict subscription-quota economy and fast responses.

### Cache economics
- Cost model: KV-cache read = 0.1x, cold cache write (prefill) = 1.0x,
  generation + thinking = 5.0x.
- Sliding 5-minute TTL: every API call resets the timer. A pause over 5
  minutes means the next step pays full 1.0x prefill.
- Hard limit: never let the context window exceed 256K tokens.

### Orchestrator + subagents
- The main context is the orchestrator: planning, architecture synthesis,
  decisions. NEVER read raw logs, long sources, or doc dumps into the main
  context.
- Delegate dirty work (grep/find, raw doc reading, fact collection) to
  subagents that return a compressed structured digest (key signatures,
  contracts, constraints, file paths) of 300–500 words max, in English.
- Batch related doc/code reading into one one-shot subagent pass instead of
  many small agents.
- No subagents for local coding in 1–3 files of one module: one agent in a
  continuous hot-cache stream. Subagents are only for parallel work across
  different modules.
- Ignore build outputs, dependencies, logs, and caches; keep `.kimiignore`
  (or equivalent ignore file) up to date.

### Coding-phase economy (output tokens dominate)
- Batch edits: implement the whole logically-complete block in one pass,
  then run checks once.
- Targeted diffs only: never rewrite a whole file to fix one function.
- After the spec is written and approved, switch to lower effort for
  implementation: code-by-spec at nearly the same quality with fewer
  thinking tokens.
- Keep test failures and stack traces out of the context: redirect output to
  a log file, read only the tail on demand.
- Long background tasks: redirect output to a log and poll strictly before
  the 5-minute TTL, or end the turn and check the log in a fresh session.

### Disk over long history (map-reduce)
- Map: read doc/log sections in chunks and immediately write structured
  digests to disk.
- Reduce: read only the finished digests. This guarantees instant warm-up
  after any pause and protects progress across `/compact` or `/clear`.