# AppSecGate Lab

> ## ⚠️ TEST LABORATORY — USE AT YOUR OWN RISK!!!
>
> This repository is a **test laboratory / playground** for the
> **[moondoom/appsecgate-mcp](https://github.com/moondoom/appsecgate-mcp)** project.
> It exists to practice techniques, run experiments and validate hypotheses **in a
> sandbox** — none of it is a production system.
>
> **Use it at your own risk!** No warranty, express or implied. Do not deploy this
> stack to production, do not feed it real sensitive data, and do not rely on any
> security guarantees coming from this lab.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](agent/pyproject.toml)
[![Package manager](https://img.shields.io/badge/package%20manager-uv-4F46E5)](https://docs.astral.sh/uv/)
[![Docker Compose](https://img.shields.io/badge/docker%20compose-13%20services-2496ED)](docker-compose.yml)
[![Part of](https://img.shields.io/badge/part%20of-appsecgate--mcp-4CAF50)](https://github.com/moondoom/appsecgate-mcp)
[![Status: TEST LAB](https://img.shields.io/badge/status-TEST%20LAB-important)](README.md)
[![GitHub stars](https://img.shields.io/github/stars/moondoom/appsecgate-lab)](https://github.com/moondoom/appsecgate-lab)
[![GitHub last commit](https://img.shields.io/github/last-commit/moondoom/appsecgate-lab)](https://github.com/moondoom/appsecgate-lab)

---

## Product description

**One-liner:**

> Sandboxed LLM-stack lab (LiteLLM + ClickHouse + observer agent)
> built as a test bed for the AppSecGate MCP project.

**Short:**

> A lab environment for practicing autonomous LLM-stack auditing: LiteLLM traffic is
> captured in ClickHouse, and a Python observer agent normalizes events,
> correlates anomalies and drafts SQL detection rules.

**Medium:**

> Spin up an 11-service `docker compose` stack (LiteLLM, ClickHouse, Prometheus,
> Grafana, Presidio, Vector) plus a Python agent that watches the event stream,
> detects anomalies and proposes rules for review. Everything here is an
> experiment — use at your own risk!

**Long:**

> AppSecGate Lab is an autonomous-audit sandbox for LLM stacks. LiteLLM acts as the
> traffic source; spend logs land in ClickHouse. A Python agent runs a closed loop —
> **normalize → correlate → propose** — turning raw events into `security_logs` views,
> running static SQL correlation rules against them, and producing rule/asset proposals
> for a human (or the parent MCP project) to review. Prometheus/Grafana expose stand
> metrics; Presidio scrubs PII before incident context is persisted.
>
> The whole point is **practice**: this is a laboratory for the
> [moondoom/appsecgate-mcp](https://github.com/moondoom/appsecgate-mcp) project, not a
> product. Expect rough edges, incomplete flows and deliberate experiments.

**For GitHub About / repo description:**

```
Test lab for AppSecGate MCP: LLM stack (LiteLLM + ClickHouse + observer agent)
for practicing autonomous auditing. Not production — use at your own risk!
```

**Suggested topics:** `appsec`, `llm-security`, `litellm`, `clickhouse`,
`grafana`, `prometheus`, `presidio`, `lab`, `testbed`, `mcp`, `autonomous-agent`

---

## What it is

A 10-service `docker compose` stack plus a Python agent (`agent/`):

- **LiteLLM** — LLM-model proxy and traffic source.
- **Postgres** — LiteLLM's internal database: virtual keys, teams, budgets and Admin UI CRUD.
- **ClickHouse** — storage for logs and correlation results.
- **Observer agent** — event normalization, correlation, rule engine.
- **Prometheus + Grafana + node-exporter + cAdvisor + GPU-exporter** — stand metrics.
- **Presidio** — PII filtering before incident context is persisted.
- **Vector** *(profile `audit`)* — auditd log parsing.

## Quick start

```bash
make init        # create .env from .env.example + uv sync
# fill passwords in .env (rand -hex 32 etc.) — incl. LITELLM_DB_PASS and LITELLM_UI_PASSWORD
make up          # docker compose up -d --build
make config      # validate compose config
make ch-init     # apply clickhouse/init/*.sql (if not auto-applied)
make smoke       # end-to-end stack check
make check       # lint + typecheck + test
```

Default ports:

| Service | Port |
| :--- | :--- |
| LiteLLM | `4000` |
| ClickHouse HTTP | `8123` |
| Prometheus | `9090` |
| Grafana | `3000` |
| Presidio | `5002` |
| node-exporter / cAdvisor / GPU | `9100` / `8080` / `9835` |
| agent-observer metrics | `9101` |

> The `postgres` service (LiteLLM internal DB — virtual keys, teams, budgets,
> Admin UI CRUD) stays inside `llm-net` and is not exposed to the host.

## Commands

| Command | What it does |
| :--- | :--- |
| `make up` / `down` / `ps` / `logs` | compose lifecycle |
| `make ch-init` / `ch-shell` | ClickHouse: init scripts, client |
| `make load-rules` | load static rules into `alert_rules` |
| `make observe` / `correlate` / `propose` | single-run agent modules |
| `make simulate` / `simulate-batch` | dry-run model triage and repeated fixture-matrix metrics; no ClickHouse writes |
| `make promote ID=<uuid>` | promote approved proposal into `alert_rules` |
| `make serve` | scheduled agent loop (observer/correlator/rule-engine) |
| `make dashboards` | regenerate Grafana dashboard JSONs (`scripts/gen_dashboards.py`) |
| `make smoke` | end-to-end stack check |
| `make check` | ruff + mypy + pytest before commit |

## Pentest range

The [documentation map](docs/README.md) separates normative specifications,
ADRs, operational guides, and background material. The deployed closed-loop
detection range has these normative specifications:

- [System architecture](docs/system-architecture.md) — top-level map and
  shared invariants, linking the two architecture contracts.
- [Lab architecture](docs/lab-architecture.md) — components, trust
  boundaries, two-tier telemetry data plane, event contract, streaming
  funnel, and the SYS requirement registry.
- [Experiment architecture](docs/experiment-architecture.md) — experiment
  control plane: blinding, manifests, state reset vs knowledge carry-over,
  scoring and adaptation.
- [Detection coverage](docs/detection-coverage.md) — deterministic ATT&CK/ATLAS
  source-category, observable, and evidence model.
- [Experiment protocol](docs/experiment-protocol.md) — blind runs, simulation,
  scoring, and defender adaptation-speed measurement.

The original [range design](docs/pentest-range-design.md) and
[infrastructure test plan](docs/pentest-range-test-plan.md) retain the resource
constraints and H-stage acceptance checklist. The range includes seven
machine-readable scenarios under `scenarios/range/`, range telemetry schemas
and Vector templates, and deterministic correlation rules 11–18.

Terraform configurations for Proxmox and Yandex Cloud live under `terraform/`.
They create the compute and baseline cloud-init only; application bootstrap,
remote schema changes, and attack runs are separate approved operations. Real
inventory, tfvars, provider plugins, and Terraform state are gitignored. See
[the Terraform guide](terraform/README.md) for the user-driven
`init → plan → apply` workflow. The current baseline is deployed and has
completed controlled ARTEX smoke runs; formal H-stage acceptance is tracked
separately in the test plan.

## Remote debugging

This checkout uses the deployed `appsecgate-lab` infrastructure. Do not start
local Compose services or the local smoke test. The agent may run and be
debugged locally only against remote infrastructure, after the remote
`agent-observer` has been stopped with explicit approval and confirmed stopped.
Never run local and remote agents concurrently.

`litellm.spend_logs` and other irrecoverable source data are read-only.
Recoverable views and materialized views may be changed with explicit approval;
other remote mutations also require approval. See
[Remote lab debugging](docs/local-debugging.md) for endpoints, the manually
managed `.env.lab` mapping, local-agent setup, and a read-only SSH example.

## Layout

```
.
├── agent/                  # Python agent (uv, Python 3.12)
│   ├── src/agent/          # cli, config, db, metrics, observer/normalize
│   └── tests/              # pytest (normalization and more)
├── clickhouse/init/        # SQL: DBs, users, telemetry, rules, derived views, UI
├── litellm/ prometheus/ vector/ grafana/  # service configs and range Vector templates
├── rules/static/           # 18 static SQL correlation rules
├── scenarios/range/        # Versioned machine-readable attack/benign scenarios
├── terraform/              # Proxmox/Yandex range environments and modules
├── docs/                   # documentation map, normative contracts, guides
│   └── adr/                # architecture decision records
└── docker-compose.yml      # detector/model gateway services
```

## Dashboards (Grafana)

Provisioned dashboards live in the **AppSecGate** folder
(`grafana/provisioning/dashboards/`, auto-reloaded every 30 s):

| Dashboard | What it shows |
| :--- | :--- |
| **Agent Activity Control** | LLM requests (statuses, cost, tokens, TTFT p95), tools, guardrails, incidents + small badges of agent Prometheus metrics |
| **Raw Views Explorer** | Full rows of `security_logs.*` tables: requests, tool calls, guardrails, incidents, assets and proposals — with filters |
| **Range Telemetry** | Per-source range event rates, health, network, HTTP, auth, and host evidence |
| **Range: Attack vs Defense** | Live ARTEX activity/findings/tokens paired with detector events and incidents |

JSON is generated by `scripts/gen_dashboards.py` (stdlib only, only `SELECT`):

```bash
make dashboards      # regenerate JSON
docker compose restart grafana   # when adding the provider for the first time
```

Grafana → http://localhost:3000, folder **AppSecGate**.

## LiteLLM Admin UI

The proxy ships a built-in admin UI at **http://localhost:4000/ui** — create
virtual keys, teams, budgets and manage models without touching config.yaml.

Login uses `LITELLM_UI_USERNAME` / `LITELLM_UI_PASSWORD` from `.env`; if
`LITELLM_UI_PASSWORD` is left empty, the master key (`LITELLM_API_KEY`) is
accepted as the password. API reference (Swagger): http://localhost:4000/.

For the UI's CRUD operations LiteLLM needs its internal SQL database — the
`postgres` service (13th in the stack, see above).

## Security: MCP only

No local scanners. All scanning goes through AppSecGate MCP tools
(`scan_file` after editing a file, `scan_diff` before committing, `scan_project`
after a stage). Full scenario: `docs/mcp-scan-skill.md`. Cline picks up the
rules automatically from `.clinerules`.

## Related

- **[moondoom/appsecgate-mcp](https://github.com/moondoom/appsecgate-mcp)** — the parent
  MCP server project this lab is built for and practices against.
- `docs/mcp-scan-skill.md` — the AppSecGate MCP scanning skill used in this lab.

## Status

The stack is wired end-to-end in the sandbox: LiteLLM traffic → ClickHouse
`spend_logs` → derived `security_logs` views → observer/correlator/rule-engine
loop → proposals, with Grafana dashboards on top. Everything is exercised on
test data only. Architecture decisions live in `docs/adr/`; the categorized
register and legacy mapping are in `docs/decisions.md`.

## License

[MIT](LICENSE) © [moondoom](https://github.com/moondoom/appsecgate-mcp). See `LICENSE`.

