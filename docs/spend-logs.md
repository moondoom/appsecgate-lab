# `litellm.spend_logs` Table — Reference Report

> Collected on 29.10.2026 from live stand data (LiteLLM `main-latest`, API v1.109.0).

## 1. Role in the Project

`spend_logs` is the LiteLLM proxy spend/telemetry table. It is **the only real
source of LLM observability on the stand** (see [ADR-0002](adr/0002-defender-runtime-and-model-gateway.md)):
LiteLLM itself writes to `spend_logs` on every request.
The Observer agent reads it and turns observations into asset proposals
(`asset_proposals`).

LiteLLM on the stand: image `ghcr.io/berriai/litellm:main-latest`, API version
`litellm_api_version = 1.109.0` (visible in metadata).

## 2. Who Creates and Maintains the Schema

- The schema is created by **LiteLLM itself** via `ClickHouseSpendStorage.ensure_schema()`
  from `litellm.rust_bridge.clickhouse` — manually, because rust-bridge **does not call**
  `ensure_schema` on initialization (an operational requirement; the architectural
  context is described in [ADR-0002](adr/0002-defender-runtime-and-model-gateway.md)).
- In the project this is wrapped in `make ch-ensure`
  (`docker compose exec litellm python3 -c "..."`); `make up-full` = `up` + `ch-init` + `ch-ensure`.
- Connection: `CLICKHOUSE_URL: http://default:${CLICKHOUSE_DEFAULT_PASS}@clickhouse:8123`
  + `CLICKHOUSE_DATABASE: litellm` (docker-compose; only these two variables are
  read — other configuration variants do not work).
- Schema progress is stored in the `litellm._litellm_spend_migrations` table (MergeTree).
  At collection time, 5 migrations were applied:
  v6 "spend logs", v7 "spend logs ttl", v14 "spend unknown cost",
  v15 "spend gateway call id", v16 "spend provider request id".

## 3. Physical Structure

```sql
ENGINE = ReplacingMergeTree(end_time)   -- end_time as version for deduplication
PARTITION BY toYYYYMM(start_time)       -- partition = month
ORDER BY (team_id, start_time, request_id)  -- primary key
TTL toDateTime(start_time) + toIntervalDay(14)   -- data lives 14 days
SETTINGS materialize_ttl_recalculate_only = 1, index_granularity = 8192
```

- **5 bloom filters** (GRANULARITY 1): `idx_response_id`, `idx_trace_id`,
  `idx_litellm_call_id`, `idx_request_id`, `idx_provider_request_id` — for
  point lookups by UUID.
- State observed at collection time (historical, not current): **267 rows**, 5
  active parts, ~10.9 MB (compressed), 25 marks.
- Limitation: data is deleted 14 days after `start_time` — history is not kept longer.

## 4. Columns (37)

### Identifiers

| Column | Type | Description |
|---|---|---|
| `request_id` | `String` | Unique request ID through the proxy (UUID or W3C-trace-id-like) |
| `response_id` | `String` | Response ID |
| `provider_request_id` | `String DEFAULT ''` | ID on the provider side (from the `request-id` header) |
| `litellm_call_id` | `String DEFAULT ''` | Internal LiteLLM call ID |

### Subjects and Routing

| Column | Type | Description |
|---|---|---|
| `api_key` | `String` | Virtual key hash (`litellm_proxy_master_key` for the master key) |
| `key_alias` | `String` | Key alias |
| `team_id` / `team_alias` | `LowCardinality(String)` / `String` | Team |
| `organization_id` | `String` | Organization |
| `user` | `String` | Who calls through the proxy (in the observed data: `default_user_id`) |
| `end_user` | `String` | End user |
| `call_type` | `LowCardinality(String)` | Call type: `acompletion`, `completion`, ... |

### Model and Provider

| Column | Type | Description |
|---|---|---|
| `model` | `LowCardinality(String)` | `openai/deepseek/deepseek-v4-flash-0731` |
| `model_group` | `LowCardinality(String)` | `p/deepseek-v4-flash` |
| `model_id` | `String` | ID in the model catalog |
| `custom_llm_provider` | `LowCardinality(String)` | `openai`, `ollama`, ... |
| `api_base` | `String` | Endpoint URL (`https://api.proxyapi.ru/v1`) |

### Money and Tokens

| Column | Type | Description |
|---|---|---|
| `spend` | `Nullable(Float64) DEFAULT NULL` | Cost in $, `NULL` on failure |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | `UInt32` | Tokens |
| `cache_read_tokens` / `cache_write_tokens` | `UInt32` | Cache tokens |

### Time

| Column | Type | Description |
|---|---|---|
| `start_time` | `DateTime64(3)` | Start (partitioning) |
| `end_time` | `DateTime64(3)` | End (version in ReplacingMergeTree) |
| `completion_start_time` | `Nullable(DateTime64(3))` | Generation start (TTFT) |

### Result and Observability

| Column | Type | Description |
|---|---|---|
| `status` | `LowCardinality(String)` | `success` / `failure` |
| `error_str` | `String` | Error text (e.g. `400: {'error': '... Invalid model name ...'}`) |
| `cache_hit` | `Bool` | Cache hit |
| `session_id` / `trace_id` / `span_id` | `String` | Tracing |
| `request_tags` | `Array(String)` | Request tags |
| `metadata` | `String CODEC(ZSTD(3))` | Service JSON object |
| `messages` | `String CODEC(ZSTD(3))` | The entire prompt (JSON array) |
| `response` | `String CODEC(ZSTD(3))` | Model response (JSON object) |
| `EngineReceivedMs` | `UInt64 DEFAULT 0` | Latency until accepted by the engine |

## 5. Payload Columns (in Detail)

Enabled by the `store_prompts_in_spend_logs: true` config (`litellm/config.yaml`).
Observed sizes (historical): `metadata` ~3.3–9.5 KB, `messages` ~18 KB–**800 KB**,
`response` ~1.5–49 KB; for failures `response = "{}"` (2 bytes).

### 5.1 `metadata` — Service JSON Object (~50 Fields)

Groups:

- **VirtualKey snapshot** (`user_api_key_*`): `token`, `api_key`, `hash`, `spend`,
  `total_spend`, `models`, `aliases`, `config`, `user_id`, `metadata`,
  `allowed_cache_controls`, `allowed_routes`, `permissions`, `model_spend`,
  `model_max_budget`, `budget_fallbacks`, `soft_budget_cooldown`, `rotation_count`,
  `auto_rotate`, `team_models`, `team_blocked`, `last_refreshed_at`, `user_role`,
  `request_route`, `is_session_token`, `team_id`, `team_alias`,
  `object_permission_id`, `team_object_permission_id`, `end_user_max_budget`,
  `auth_metadata`.
- **Guardrails (Presidio)**: `standard_logging_guardrail_information` — array of
  `presidio-pii-mask` calls (`guardrail_name`, `guardrail_provider`,
  `guardrail_mode: pre_call|post_call`, `guardrail_status`, `start_time`, `end_time`,
  `duration`, `guardrail_response: [{entity_type, start, end, score}]`,
  `masked_entity_count: {US_SSN: 1}`); `_pre_call_executed_guardrails`
  (IDs like `9204b6c7...:presidio-pii-mask`), `applied_guardrails`.
- **Routing/pricing**: `model_group`, `original_model_group`, `model_group_alias`,
  `deployment`, `deployment_model_name`, `api_base`,
  `model_info` (`{input_cost_per_token, output_cost_per_token, id, db_model,
  member_auto_router}`), `attempted_fallbacks`, `attempted_retries`, `max_retries`,
  `queue_time_seconds`, `kubernetes_pod_routing`, `caching_groups`, `routing_decision`.
- **Request**: `endpoint`, `user_agent`, `requester_ip_address`, `headers`,
  `requester_custom_headers`, `requester_metadata`
  (`{trace_id, headers, used_client_oauth_token}`), `used_client_oauth_token`,
  `trace_id`, `litellm_api_version`, `global_max_parallel_requests`,
  `cold_storage_object_key`.
- **Usage**: `usage_object` — `{completion_tokens, prompt_tokens, total_tokens,
  completion_tokens_details: {reasoning_tokens, ...},
  prompt_tokens_details: {cached_tokens, ...}, cost}`.
- **Provider internals**: `hidden_params` — `{provider_response_model,
  custom_llm_provider, created_at, model_id, api_base,
  additional_headers (provider response headers), response_cost, received_model_id}`.
- **Agent fields**: `agent_id`, `actor_agent_id`, `target_agent_id`, `billing_agent_id`,
  `agent_execution_mode`, `verified_human_user_id`.
- **Miscellaneous**: `_litellm_router_usage_counted_tokens`, `litellm_roi_estimator`,
  `litellm_lens_internal`, `spend_logs_metadata`, `prompt_management_metadata`,
  `mcp_tool_call_metadata`, `vector_store_request_metadata`, `team_id`, `team_alias`.

### 5.2 `messages` — JSON Array (the Entire Prompt)

The full `chat/completions` request. Elements: `{role: system|user|assistant|tool,
content, name?, tool_calls?: [{id, type: "function", function: {name, arguments}}],
tool_call_id?, function_call?, reasoning_content?}`. Contains the system prompt,
user messages, and tool-call results. Preserved on failed records as well.

### 5.3 `response` — JSON Object (Model Response)

OpenAI-compatible: `{id, created, model, object: "chat.completion",
system_fingerprint, service_tier,
choices: [{finish_reason: stop|tool_calls|..., index,
message: {role: "assistant", content, tool_calls, function_call, reasoning_content}}],
usage: {prompt_tokens, completion_tokens, total_tokens, completion_tokens_details,
prompt_tokens_details, cost}}`. On failures — `{}`.


## 6. Successful vs Failed Record Behavior

| Aspect | success | failure |
|---|---|---|
| `spend` | a number, e.g. `0.0075954` | `0.0` (or `NULL`) |
| Tokens | real (`prompt=11912, completion=249`) | `0` |
| `response` | full JSON | `{}` |
| `error_str` | empty | error text |
| `provider`/`api_base` | populated | empty (e.g. `ollama/gemma4:26b`) |
| `messages` | preserved | also preserved (up to 800 KB!) |
| `cache_read_tokens` | e.g. `6144` | `0` |

Failure example: `400: Invalid model name passed` means the selected model
is not registered in the current LiteLLM configuration. The model identifier must
be pinned in the experiment manifest and verified before the run.

## 7. Who Reads and Writes

- **Writes**: only LiteLLM (rust-bridge) under the user from `CLICKHOUSE_URL`
  (`default`). The agent cannot and must not write to it.
- **Reads**: the Observer (`agent/src/agent/observer/observer.py`) via `agent_reader`
  — only the derived views `security_logs.*` (`08_derived_views.sql`);
  it does not query `litellm.spend_logs` directly (heavy `messages` column):

  ```sql
  -- 1. spend_logs_extended: 1:1 with spend_logs + computed fields
  SELECT timestamp, user_id, end_user, api_base, model, model_group,
         custom_llm_provider, tool_calls_count, guardrails_count,
         requester_ip, user_agent
  FROM security_logs.spend_logs_extended
  WHERE timestamp >= now() - INTERVAL 30 MINUTE

  -- 2. events_tool_calls: grouped tool calls
  SELECT tool_name, user_id, model, uniq(request_id) AS calls
  FROM security_logs.events_tool_calls
  WHERE timestamp >= now() - INTERVAL 30 MINUTE
  GROUP BY tool_name, user_id, model

  -- 3. events_guardrails: grouped guardrail firings
  SELECT guardrail_name, guardrail_provider, guardrail_mode, action,
         uniq(request_id) AS firings
  FROM security_logs.events_guardrails
  WHERE timestamp >= now() - INTERVAL 30 MINUTE
  GROUP BY guardrail_name, guardrail_provider, guardrail_mode, action
  ```

  Then `extract_candidates` maps: `api_base` → `external_api` asset,
  `user_id` → `ai_agent`, `end_user` → `user`, `tool_name` → `tool`,
  `guardrail_name` → `guardrail`, and writes to `security_logs.asset_proposals`
  (`agent_writer` rights, see [ADR-0003](adr/0003-derived-events-and-proposal-storage.md)).
  The correlator runs static rules
  01–10; rules 06–10 read the same `security_logs.*` views.

## 8. Nuances and Risk Areas (for Consideration)

1. **14-day TTL** — historical data disappears; if long-term analytics are needed,
   a separate archive is required.
2. **Payload = sensitive data**: `messages`/`metadata` hold full prompts, responses,
   key snapshots, and PII. `REDACTED` / `<PHONE_NUMBER>` / `<US_SSN>` in outputs are
   masking applied by the MCP gateway at read time; the data in the table itself is
   raw. Hence the AGENTS.md rule: a mandatory Presidio filter before writing to
   `alert_incidents.context`.
3. **Large `messages`** (up to ~800 KB in the historical sample) — heavy
   `SELECT *` reads are undesirable; the Observer correctly selects only the
   columns required by its extraction logic.
4. **Duplicates under ReplacingMergeTree**: collapsing by
   `(team_id, start_time, request_id)` is asynchronous — without `FINAL`/`PREWHERE`
   duplicates are possible; the Observer relies on `setdefault`
   + checks against `assets`/`asset_proposals` when deduplicating candidates.
5. **`spend` on failures** = `0.0`/`NULL` — when computing total costs, filter by
   `status='success'`.
6. **Dependence on `main-latest`**: the schema (37 columns, migrations v6–v16) is tied
   to a specific version of the `ghcr.io/berriai/litellm:main-latest` image; an image
   update may change the schema (migrations are applied by `make ch-ensure`).
7. **`cache_read_tokens` ≠ 0 when `cache_hit=false`** — judging by the examples,
   cache tokens are recorded even on misses (provider prompt cache); this should be
   accounted for in the rules.
