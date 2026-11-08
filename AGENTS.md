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
- Deviations from the source document are recorded in `docs/decisions.md`.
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