# Minimal Web UI for AppSecGate Lab

## 1. Purpose and scope

A small operator interface for observing the LLM stack and controlling the
lab agent: logs and traces, a live event stream, agent chat, models, jobs,
and funnel visualization.

**This is a separate operator tool, not part of the experiment and not a
source of experimental data.** The experimental replay, its metrics, and its
artifacts are described in `docs/agent-metrics-and-experiments.md` and do not
depend on the Web UI.

Goal: minimal custom code, maximal reuse of ready-made Python components. We
do not create a separate frontend project, a Node.js build, an SPA, a custom
SQL Builder, or hand-built graph visualization.

## 2. Recommended stack

- **NiceGUI** — server-side Python UI on top of FastAPI; ready-made layout,
  navigation, dialogs, notifications, chat messages, code, tables, and timers.
- **AG Grid via `ui.aggrid`** — filters, sorting, column pinning, and large
  log tables without a custom grid component.
- **Apache ECharts via `ui.echart`** — funnel, time series, Sankey, and
  drill-down.
- **Existing `httpx`, APScheduler, clickhouse-connect, Pydantic** — no second
  HTTP/DB/scheduler stack.
- **ClickHouse is the only data source for the client**: logs, traces,
  analytics, job history, and agent tool results.
- **LiteLLM OpenAI-compatible API** — server-side only: model listing and
  agent chat completions; not a log source for the browser.

New production dependency: `nicegui`. No additional JS/CSS libraries or a
frontend package manager are needed. Adding the dependency is done via
`agent/pyproject.toml` and the lock file as a separate implementation task.

### Why not Grafana / Streamlit / custom React

- Grafana remains the dashboards, but chat, approvals, and job management in
  it would require non-trivial plugins.
- Streamlit is suitable for quick reports, but a live interface, dialogs,
  routing, and an interactive feed are more convenient in NiceGUI.
- React gives maximum freedom but contradicts the minimal-code requirement.

## 3. Architecture

```text
LiteLLM spend/events ───────────────┐
auditd / Vector ────────────────────┤
Agent tool calls / audit ───────────┼──► ClickHouse ─► server read adapters
Other host / app / network logs ────┘                         │
Browser ── HTTPS ── NiceGUI / FastAPI ◄── unified event projection
                        │
                        ├─ ClickHouse writer: job_runs / chat audit / approvals
                        ├─ LiteLLM server-side only: models + chat completions
                        └─ Agent service: observe / correlate / propose / chat
```

**The only network endpoint for the browser is the NiceGUI/FastAPI backend.**
All data, filtering, pagination, export, charts, and agent tools go through
the server. The browser never talks directly to ClickHouse, LiteLLM,
Prometheus, Grafana, Ollama, or other services and never receives their
credentials. No client-side probes, hidden proxy routes, or passing signed
service URLs around the backend.

Explorer and Live Monitor need a shared read-only event projection over the
different ClickHouse tables, not a copy of all data into a new raw event
store. Each source adapter normalizes records to a single set:

```text
event_id, timestamp, ingested_at, source_type, source_table, source_host,
event_type, severity, status, agent_id, session_id, trace_id, request_id,
asset_key, summary, details_json
```

Mandatory MVP adapters: `spend_logs_extended`, `events_tool_calls`,
`events_guardrails`, `agent_tool_calls`, `audit_events`, `alert_incidents`.
Syslog, Docker/K8s, NGFW/DNS, and other sources are connected via new
adapters after their ingestion into ClickHouse is configured — the interface
does not promise that the lab already collects them.

The Web UI is a thin layer. All SQL validation, available agent actions,
window boundaries, normalization, and the funnel live in the Python backend
and reuse the current `agent` modules. We do not duplicate the Validator in
the browser. Pagination across multiple sources is done through a UNION
projection or coordinated source queries with limits; an unbounded
`UNION ALL` over all historical tables is forbidden.

Deployment: an additional `agent-ui` container next to `agent-observer`, on a
separate port. At the initial stage there is only one administrative role.
Any deployment, Compose change, or restart of remote services requires a
separate approval.

### 3.1. Local UI during development

By analogy with the local agent, a developer may run the NiceGUI backend on
their own machine using **only the remote lab infrastructure**:

- ClickHouse and LiteLLM endpoints point to the remote stand; local Compose
  services, smoke tests, and local copies of the DB are not started;
- the UI listens on `127.0.0.1`, not `0.0.0.0`; master-key authentication is
  mandatory even in dev mode. Hot reload is enabled only locally;
- the browser talks exclusively to the local NiceGUI backend, which in turn
  talks to the remote ClickHouse and, server-side, to LiteLLM;
- read-only development of Explorer/Funnel/Models does not require stopping
  the remote agent and does not execute jobs;
- before any local chat completion with agent tools, `Run now`, `propose`,
  Asset/Rule promotion, or any other invocation of agent code, the existing
  rule applies: separate approval, prior shutdown of the remote
  `agent-observer`, confirmation of the shutdown, and a ban on concurrent
  local/remote agent writes;
- UI approvals, default-model changes, schema/config mutations, and launching
  remote jobs are not a side effect of the dev server: they are either
  disabled in read-only dev mode or require an established separate approval;
- after debugging, the local UI/agent is stopped before the approved restart
  of the remote `agent-observer`.

Thus, a local UI process by itself is not a second agent worker; the
restriction concerns specifically the agent actions performed through it.

## 4. Authorization and security

### 4.1. Login and the master-key threat model

For an isolated lab we choose login with a single **LiteLLM master key**,
without a username. This is a deliberate compromise, not a recommended
production scheme: the master key is a high-value administrative secret of
the proxy, and its compromise can grant access to the Admin API, models, and
related credentials.

- The key is entered into a password field and compared on the backend via
  `hmac.compare_digest`; it is never logged and never stored in ClickHouse,
  chat history, browser storage, or session data.
- After login, a signed HttpOnly session cookie is issued with `Secure`,
  `SameSite=Strict`, an idle timeout of 30 minutes, and an absolute timeout
  of 8 hours.
- The session secret is a separate independent secret, not derived from the
  master key.
- Logout deletes the server-side session. Unauthenticated pages and API
  return login/401.
- Rate limit per IP and a temporary lockout policy after a series of failed
  attempts; a separate rate limit for chat. We do not reveal which part of
  the key is wrong.
- All state-changing POST/DELETE requests are protected by a CSRF token bound
  to the session; `SameSite` is an additional, not the only, barrier.
- Security headers, request size limits, and secret filtering in access/error
  logs are mandatory.

If compromise is suspected, terminate all UI sessions, change the session
secret, then rotate the LiteLLM master key and related affected credentials
via a separate procedure. Rotating the master key requires checking LiteLLM
dependencies and is not performed automatically by the interface.

The master key is used only to verify login. For subsequent LiteLLM requests
the UI uses a server-side credential and does not expose it to the browser.

### 4.2. Safe actions

- Read-only analytics are executed through a restricted DB user.
- Every LLM-generated SQL passes through the existing Validator plus
  additional row/bytes/time limits. User SQL from the browser is never sent
  directly to ClickHouse.
- Viewing arguments and messages masks secrets/PII by default.
- Rule creation produces a draft; activation requires a separate explicit
  confirmation.
- Dangerous actions have a confirmation dialog with a description of
  consequences and an audit record. The UI does not provide
  DELETE/DROP/TRUNCATE/ALTER on source data.
- User input, logs, and model responses are untrusted content; render without
  `innerHTML`, and protection against prompt injection remains the
  responsibility of the agent tools.

## 5. Pages

### 5.1. Live Monitor

The main page: what is happening right now.

- A stream of cards for any events: time, source/host, event type, agent,
  session, trace, status/severity, and summary. For LLM additionally model,
  latency, tokens, cost, tools, and guardrails; for system events —
  process/user/action/result.
- An indicators strip: events/s by source, requests/s, errors/s, active
  agents, tokens/s, spend/min, and the current job queue delay.
- Pause/resume of the feed; while paused, a counter of new events keeps
  accumulating.
- Filters by source type/table/host, model/provider/agent/session/status/type,
  and search by event/request/trace ID. An All sources mode is enabled, plus
  presets LLM / Host audit / Incidents.
- Clicking an event opens a drawer with details and navigation to the
  trace/session.
- Implementation — a NiceGUI timer + incremental SELECT by a `(timestamp,
  request_id)` watermark, not a from-scratch WebSocket and not re-reading the
  whole table.
- For late-arriving events, each request re-reads an overlap window, for
  example the last 30 seconds before the watermark. Results are deduplicated
  by `request_id` before the feed is updated; for events without a request ID
  a stable composite source key is used. A late event is inserted by its event
  timestamp, not silently dropped and not shown twice.
- Base refresh 2–5 seconds, ring buffer limit 500 cards; backpressure must not
  block the data collector. The overlap is tuned to the observed delivery
  delay and recorded in the UI diagnostics.

### 5.2. Logs / Traces / Audit

A single Explorer instead of several nearly identical pages.

**Tabs:** All events, LLM requests, Tool calls, Guardrails, Agent audit,
Host/System audit, Incidents. Source-specific tabs show native fields, while
All events shows the common projection; missing fields are shown as `n/a`,
not as empty values.

**Common:**

- The MVP uses only **AG Grid Community**, without an Enterprise license.
  Server-Side Row Model is neither required nor used: it belongs to AG Grid
  Enterprise.
- Pagination/filter/sort are performed by ClickHouse queries via NiceGUI
  callbacks; the Community grid receives a single page with a bounded limit.
  Client-side filters work only within the already loaded page and are
  explicitly labeled so they are not mistaken for global search.
- For small result sets a client-side row model is allowed with a hard row
  limit; the full dataset is never loaded into the browser. Infinite Row
  Model is added only after a separate check of availability and behavior in
  the Community version of NiceGUI.
- Configurable column set and server-side cursor/page size;
- time range, agent, session, trace, model, status, severity, rule, asset
  type;
- saved filters: Errors, New agents, Undeclared tools, PII, Expensive calls;
- detail drawer with formatted JSON, masked messages/arguments, and related
  IDs;
- navigation Agent → Session → Trace → Request/Tool/Guardrail/Incident;
- export of the current filtered result to CSV with the same limits and
  redaction.

**Hierarchy:**

```text
Agent
  └─ Session
      └─ Trace / correlation ID
          ├─ LLM requests
          ├─ Tool calls / node runs / results
          ├─ Guardrails
          └─ Incidents / audit events
```

The trace view is built only from ClickHouse records and shows the timeline,
durations, tokens/cost, parent-child links, and errors. The waterfall is
rendered with a ready-made ECharts custom series from a server-side
projection. If a correlation ID is missing, we explicitly show `unlinked`
rather than building false time-based links.

### 5.3. Agent Chat

Direct communication with the operator agent.

- Ready-made `ui.chat_message`, streaming status, markdown/code blocks, and
  history.
- Modes: **Ask** (read-only), **Analyze** (read + save a report),
  **Draft rule** (read + draft proposal).
- The agent can answer questions, execute allowed parameterized queries,
  build analytics, explain incidents, and propose SQL rules.
- Under a message, the tools used, row count, duration, and model are
  visible.
- SQL/rule is shown in a collapsible block; "Save draft" and "Request
  activation" are separate buttons. The chat never activates a rule itself.
- Examples: "Why did errors spike over the last hour?", "Show new tools",
  "Group FP by rules", "Propose detection of repeated calls".
- History is stored as redacted messages + tool/audit events; raw secrets are
  not stored. The New chat button creates a new session ID.
- In the base version the agent gets no shell, no filesystem, no arbitrary
  MCP, and no rights to change infrastructure.

### 5.4. Funnel / Analytics

- A ready-made ECharts Funnel for the selected time range/model/rule set.
- Toggles: Assets, Incidents, Rule proposals; the experimental LLM-triage
  funnel is not mixed in here.
- Absolute numbers, stage conversion, share of the previous stage, and
  reasons for excluded objects.
- Clicking a stage opens the Explorer with the corresponding filter.
- Additional ready-made charts: incidents by rule/severity, tokens/cost by
  model, proposal rejection reasons, human review backlog.
- A warning next to the funnel: reducing the stream is not the same as
  improving quality; TP/FP/NR are shown only when human labels exist.

### 5.5. Models

- Fetching available models from LiteLLM `/v1/models` and displaying
  provider, aliases, the current model, and health/last latency when
  available.
- Model selection **for a new chat or manual job**, by default without
  changing the global `AGENT_MODEL`.
- "Set as agent default" is a separate privileged action with confirmation;
  it requires a supported runtime-config mechanism or an explicit redeploy
  and does not edit `.env` from the browser.
- Job/chat history records the requested model and the actually used
  model/provider.
- An unavailable model is shown as a pre-flight error, with no silent
  fallback to another provider.

### 5.6. Jobs / Runs

- Job cards: Observer, Correlator, Rule Engine, Asset Promoter.
- History table: job ID, type, trigger schedule/manual, model, start/end,
  duration, status, counters, error summary, operator.
- Buttons Run now, View logs, Open results; re-running an already running job
  is forbidden by a lock.
- Minimal scheduler UI: enabled, interval, next run. A cron expression is not
  required in the MVP — existing intervals and Run now are enough.
- A manual job is executed by a backend worker, not by an HTTP request from
  the browser. A second scheduler/agent-observer must never be started
  concurrently.
- Before a local UI/agent run, the existing rule applies: separate approval,
  stopping the remote `agent-observer`, and confirming the stop.
- Cancel is supported only between safe steps; we do not promise instant
  cancellation of an SQL/LLM call.

### 5.7. Rules / Approvals

A small supporting screen for the full chat workflow:

- list of drafts/validated/approved/promoted/rejected;
- SQL editor with read-only preview, syntax display, Validate and Test on
  window;
- Validator result, execution rows/time/error, diff with the previous
  version;
- Approve/Reject/Promote with a separate confirmation and audit trail;
- active static rules are displayed but changed only through the repository.

### 5.8. Assets / Inventory / Approvals

A single screen for viewing observed and confirmed assets:

- tabs **Inventory**, **Proposals**, **Review history**;
- filters by asset type, status, owner, criticality, source of truth, and
  first/last seen period;
- asset card: `asset_key`, display name, attributes, observation count,
  related agents/tools/sessions/traces, and recent incidents;
- proposal diff: what the Observer discovered, what already exists in the
  inventory, and which fields will change after promotion;
- **Approve**, **Reject**, **Approve & promote** with confirmation and audit
  trail; a reason is mandatory for Reject;
- batch approval is allowed only after manual multi-select and shows the
  exact number of selected assets; there is no "Approve all";
- a separate `auto-promoted` indicator, since the current Asset Promoter can
  automatically promote a draft with `confidence >= 0.9`; a manual UI
  approval must not create a second promotion;
- navigation to the Explorer filtered by `asset_key` to check the source
  events before deciding;
- editing owner/criticality and deactivate are separate versioned actions,
  not a rewrite of observation history. The MVP may be limited to
  approve/reject if versioned asset updates are not yet implemented by the
  backend.

Approval in the UI creates a new version of `asset_proposals` with status
`approved` or `rejected`; the actual promotion is performed by the existing
Asset Promoter with its narrow privileges. The UI gets no direct INSERT into
`assets` and does not modify source logs.

## 6. Backend API and data

NiceGUI pages use internal Python services. A separate REST API is created
only where it is needed for integration, not by duplicating every UI call.

Main service methods:

```text
list_events(filters, cursor, limit)
get_trace(trace_id)
get_session(session_id)
list_models()
start_job(kind, model=None)
list_job_runs(filters)
get_funnel(kind, window, filters)
chat(session_id, message, mode, model)
validate_rule(sql)
test_rule(sql, window)
approve_or_reject_rule(id, decision, reason)
list_assets(filters, cursor, limit)
list_asset_proposals(filters, cursor, limit)
get_asset_detail(asset_key)
approve_or_reject_asset(id, decision, reason)
```

For job history and audit, a small new table `security_logs.job_runs` (or an
equivalent append-only table) is needed: UUID, job type, trigger,
requested/effective model, config hash, timestamps, status, counters JSON,
sanitized error. Chat audit may use a separate append-only table after
retention is clarified.

The UI does not change `litellm.spend_logs`. Existing `agent_*` privileges
are not extended; minimally necessary users/permissions for the UI are
granted through a separate review. Views/MV and other remote changes require
approval.

## 7. Minimal implementation structure

```text
agent/src/agent/ui/
  app.py          # NiceGUI app, auth, navigation
  pages.py        # small page functions; split when it grows
  components.py   # filters, detail drawer, status cards
  queries.py      # parameterized read-only ClickHouse queries
  jobs.py         # run history, locks, manual execution
  chat.py         # agent modes and tool orchestration
  charts.py       # ECharts options and funnel adapters
```

If `pages.py` becomes large, split it into `pages/`. We do not introduce DDD,
microservices, a frontend store, or a separate API gateway.

## 8. MVP and subsequent iterations

### MVP

1. Master-key login and shared navigation.
2. Live Monitor and Logs Explorer with detail drawer/trace timeline from
   ClickHouse.
3. Funnel + incidents/tokens charts.
4. Models list and per-chat/per-job model selection.
5. Jobs history + Run now with a lock.
6. Ask/Analyze chat with read-only tools.
7. Draft rule, Validator/test preview, and manual approval.
8. Assets inventory, proposal details, and manual approve/reject.

### Subsequent iterations

- Saved views, CSV export, and personal layouts.
- Streaming chat tokens and a richer trace timeline.
- Sankey Agent → Tool → Incident and scheduled reports.
- Notification channels and incident assignment.
- Multiple users/RBAC — only when a real need arises.

## 9. MVP limitations

- Not a full replacement for Grafana or the LiteLLM Admin UI.
- No arbitrary SQL console, shell, or self-hosted user management.
- No automatic promotion of rules from chat.
- No global editing of LiteLLM config from the browser.
- No changes to the experimental replay and its protocol.
- No local Compose startup and no remote mutations without the established
  approval process.

## 10. MVP readiness criteria

- All pages and API are unavailable without a valid session; the key never
  lands in logs/DB.
- A browser network audit confirms: all requests go only to the NiceGUI
  backend; there are no direct calls to ClickHouse/LiteLLM/Prometheus.
- The Explorer links Agent/Session/Trace and exports only permitted data from
  ClickHouse via server-side adapters.
- Live Monitor runs incremental queries and does not duplicate events.
- The chat answers read-only questions and creates only validated draft
  rules.
- The selected model is confirmed by the actual model ID in history.
- Run now creates a history record, counters/error, and does not allow a
  concurrent job.
- The funnel matches control SQL aggregates and leads to filtered logs.
- Asset approval is idempotent, writes audit/version, and does not trigger a
  repeat promote.
- Source tables remain unchanged; dangerous mutations are absent.
- `make check` passes; tests are added for auth, query filters, job lock,
  rule/asset workflow, and chat tool permissions; an AppSecGate MCP scan has
  been performed.
