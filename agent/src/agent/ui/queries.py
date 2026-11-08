"""Parameterized read-only ClickHouse queries for the Web UI.

All SQL here is hand-written and parameterized (clickhouse-connect ``{name:Type}``
bindings) — user input never reaches the query text. LLM-generated SQL from the
chat goes through :func:`agent.validator.validate_sql` before execution.

Unified event projection columns (see docs/web-ui-spec.md §3)::

    event_id, timestamp, source_type, source_table, source_host,
    event_type, severity, status, agent_id, session_id, trace_id, request_id,
    asset_key, summary, details_json
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from clickhouse_connect.driver import Client

PROJECTION_COLUMNS = (
    "event_id",
    "timestamp",
    "source_type",
    "source_table",
    "source_host",
    "event_type",
    "severity",
    "status",
    "agent_id",
    "session_id",
    "trace_id",
    "request_id",
    "asset_key",
    "summary",
    "details_json",
)

# Per-source SELECTs producing exactly PROJECTION_COLUMNS. Each must expose
# ``timestamp`` and the common filterable columns; source-specific fields go
# into details_json.
_SOURCE_SELECTS: dict[str, str] = {
    "llm_requests": """
        SELECT
            request_id AS event_id,
            timestamp,
            'llm' AS source_type,
            'spend_logs_extended' AS source_table,
            '' AS source_host,
            'llm_request' AS event_type,
            '' AS severity,
            status,
            user_id AS agent_id,
            '' AS session_id,
            trace_id,
            request_id,
            '' AS asset_key,
            concat(model, ' · ', toString(total_tokens), ' tok · $',
                   toString(round(cost, 6))) AS summary,
            toJSONString(map(
                'model', model,
                'provider', custom_llm_provider,
                'cost', toString(cost),
                'prompt_tokens', toString(prompt_tokens),
                'completion_tokens', toString(completion_tokens),
                'total_tokens', toString(total_tokens),
                'latency_ms', toString(toUnixTimestamp64Milli(end_time) -
                                       toUnixTimestamp64Milli(timestamp)),
                'ttft_ms', toString(ttft_ms),
                'error', error_str,
                'tool_calls', toString(tool_calls_count),
                'guardrails', toString(guardrails_count),
                'api_key', api_key,
                'requester_ip', requester_ip
            )) AS details_json
        FROM security_logs.spend_logs_extended
    """,
    "tool_calls": """
        SELECT
            concat(request_id, ':', tool_call_id) AS event_id,
            timestamp,
            'llm' AS source_type,
            'events_tool_calls' AS source_table,
            '' AS source_host,
            'tool_call' AS event_type,
            '' AS severity,
            status,
            user_id AS agent_id,
            '' AS session_id,
            '' AS trace_id,
            request_id,
            '' AS asset_key,
            concat('tool ', tool_name) AS summary,
            toJSONString(map(
                'model', model,
                'tool_name', tool_name,
                'tool_call_id', tool_call_id,
                'arguments', arguments
            )) AS details_json
        FROM security_logs.events_tool_calls
    """,
    "guardrails": """
        SELECT
            concat(request_id, ':', guardrail_name) AS event_id,
            timestamp,
            'llm' AS source_type,
            'events_guardrails' AS source_table,
            '' AS source_host,
            'guardrail' AS event_type,
            '' AS severity,
            status,
            user_id AS agent_id,
            '' AS session_id,
            '' AS trace_id,
            request_id,
            '' AS asset_key,
            concat('guardrail ', guardrail_name, ' → ', action) AS summary,
            toJSONString(map(
                'model', model,
                'guardrail_name', guardrail_name,
                'provider', guardrail_provider,
                'mode', guardrail_mode,
                'action', action,
                'duration_ms', toString(duration_ms),
                'masked_entity_counts', masked_entity_counts,
                'entity_types', toString(entity_types)
            )) AS details_json
        FROM security_logs.events_guardrails
    """,
    "agent_tool_calls": """
        SELECT
            concat(trace_id, ':', span_id) AS event_id,
            timestamp,
            'agent' AS source_type,
            'agent_tool_calls' AS source_table,
            source_host,
            event_type,
            '' AS severity,
            status,
            agent_name AS agent_id,
            session_id,
            trace_id,
            '' AS request_id,
            '' AS asset_key,
            concat(agent_name, '/', tool_name, ' · ', result_summary) AS summary,
            toJSONString(map(
                'step', toString(step),
                'arguments', arguments,
                'error_type', error_type,
                'error_message', error_message,
                'latency_ms', toString(latency_ms),
                'input_tokens', toString(input_tokens),
                'output_tokens', toString(output_tokens)
            )) AS details_json
        FROM security_logs.agent_tool_calls
    """,
    "host_audit": """
        SELECT
            concat(source_host, ':', toString(toUnixTimestamp64Milli(timestamp)), ':',
                   toString(pid)) AS event_id,
            timestamp,
            'host' AS source_type,
            'audit_events' AS source_table,
            source_host,
            type AS event_type,
            '' AS severity,
            if(success = 1, 'success', 'fail') AS status,
            '' AS agent_id,
            session_id,
            trace_id,
            '' AS request_id,
            asset_key,
            concat(exe, ' ', substring(exe_args, 1, 80)) AS summary,
            toJSONString(map(
                'pid', toString(pid),
                'ppid', toString(ppid),
                'uid', toString(uid),
                'exe', exe,
                'exe_args', exe_args,
                'key', key
            )) AS details_json
        FROM security_logs.audit_events
    """,
    "incidents": """
        SELECT
            toString(incident_id) AS event_id,
            triggered_at AS timestamp,
            'incident' AS source_type,
            'alert_incidents' AS source_table,
            '' AS source_host,
            'incident' AS event_type,
            severity,
            disposition AS status,
            '' AS agent_id,
            '' AS session_id,
            '' AS trace_id,
            '' AS request_id,
            '' AS asset_key,
            concat(rule_name, ' · value=', toString(triggered_value)) AS summary,
            toJSONString(map(
                'incident_id', toString(incident_id),
                'rule_id', toString(rule_id),
                'rule_name', rule_name,
                'context', context,
                'resolved_at', toString(resolved_at),
                'disposition_by', disposition_by
            )) AS details_json
        FROM security_logs.alert_incidents
    """,
}

DEFAULT_SOURCES: tuple[str, ...] = tuple(_SOURCE_SELECTS)

#: Source type -> selectable model values live only in some sources.
_MODEL_SOURCES = frozenset(("llm_requests", "tool_calls", "guardrails"))


@dataclass(frozen=True)
class EventFilter:
    """Filters for the unified event projection. All values are bound parameters."""

    sources: tuple[str, ...] = DEFAULT_SOURCES
    time_from: datetime | None = None
    time_to: datetime | None = None
    model: str = ""
    status: str = ""
    severity: str = ""
    search: str = ""  # matches request_id / trace_id / session_id / event_id
    limit: int = 100
    params: Mapping[str, Any] = field(default_factory=dict)


def _build_filter_sql(flt: EventFilter, source: str) -> tuple[str, dict[str, Any]]:
    """WHERE clause and parameters for one source SELECT."""
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if flt.time_from is not None:
        clauses.append("timestamp >= {p_from:DateTime64(3)}")
        params["p_from"] = flt.time_from
    if flt.time_to is not None:
        clauses.append("timestamp <= {p_to:DateTime64(3)}")
        params["p_to"] = flt.time_to
    if flt.status:
        clauses.append("status = {p_status:String}")
        params["p_status"] = flt.status
    if flt.severity and source == "incidents":
        clauses.append("severity = {p_severity:String}")
        params["p_severity"] = flt.severity
    if flt.model and source in _MODEL_SOURCES:
        clauses.append("model = {p_model:String}")
        params["p_model"] = flt.model
    if flt.search:
        clauses.append(
            "(request_id = {p_search:String} OR trace_id = {p_search:String}"
            " OR session_id = {p_search:String} OR event_id = {p_search:String})"
        )
        params["p_search"] = flt.search
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def build_events_query(flt: EventFilter) -> tuple[str, dict[str, Any]]:
    """UNION ALL projection over the selected sources, newest first, limited."""
    sources = tuple(s for s in flt.sources if s in _SOURCE_SELECTS)
    if not sources:
        sources = DEFAULT_SOURCES
    params: dict[str, Any] = {}
    parts: list[str] = []
    for i, source in enumerate(sources):
        where, p = _build_filter_sql(flt, source)
        params.update({f"{k}_{i}": v for k, v in p.items()})
        # Rewrite parameter names per-source to keep them unique across UNION.
        select = _SOURCE_SELECTS[source]
        for k in p:
            select = select.replace(f"{{{k}:", f"{{{k}_{i}:")
        # Filters reference outer aliases; wrap the source select.
        if where:
            for k in p:
                where = where.replace(f"{{{k}:", f"{{{k}_{i}:")
            parts.append(f"SELECT * FROM ({select}){where}")
        else:
            parts.append(select)
    union = "\nUNION ALL\n".join(parts)
    limit = max(1, min(int(flt.limit), 1000))
    query = (
        f"SELECT {', '.join(PROJECTION_COLUMNS)} FROM (\n{union}\n) "
        f"ORDER BY timestamp DESC LIMIT {limit}"
    )
    return query, params


def list_events(reader: Client, flt: EventFilter) -> list[dict[str, Any]]:
    """Newest-first page of unified events (timestamps are tz-aware UTC)."""
    query, params = build_events_query(flt)
    rows = list(reader.query(query, parameters=params).named_results())
    for row in rows:
        ts = row.get("timestamp")
        if isinstance(ts, datetime) and ts.tzinfo is None:
            row["timestamp"] = ts.replace(tzinfo=UTC)
    return rows


def list_events_after(
    reader: Client,
    flt: EventFilter,
    watermark: datetime,
    overlap_sec: int = 30,
    lag_sec: int = 0,
) -> list[dict[str, Any]]:
    """Incremental poll for the Live Monitor.

    Re-reads ``overlap_sec`` before the watermark to catch late-arriving
    events; the caller deduplicates by ``event_id``. With ``lag_sec`` the
    upper bound is ``now - lag`` so ingestion pipelines can settle.
    """
    since = datetime.fromtimestamp(watermark.timestamp() - overlap_sec, tz=UTC)
    time_to = None
    if lag_sec > 0:
        time_to = datetime.now(UTC) - timedelta(seconds=lag_sec)
        if since >= time_to:
            return []
    return list_events(
        reader, EventFilter(**{**flt.__dict__, "time_from": since, "time_to": time_to})
    )


def get_trace(reader: Client, trace_id: str) -> list[dict[str, Any]]:
    """All events of one trace (chronological). Unlinked when trace_id is empty."""
    if not trace_id:
        return []
    flt = EventFilter(search=trace_id, limit=500)
    events = list_events(reader, flt)
    return sorted(events, key=lambda e: e["timestamp"])


def get_session(reader: Client, session_id: str) -> list[dict[str, Any]]:
    if not session_id:
        return []
    flt = EventFilter(search=session_id, limit=500)
    return sorted(list_events(reader, flt), key=lambda e: e["timestamp"])


def list_models(litellm_base_url: str, api_key: str) -> list[dict[str, Any]]:
    """Models from LiteLLM ``/v1/models`` (server-side only)."""
    import httpx

    url = f"{litellm_base_url.rstrip('/')}/v1/models"
    with httpx.Client(timeout=15.0) as client:
        resp = client.get(url, headers={"Authorization": f"Bearer {api_key}"})
    resp.raise_for_status()
    data = resp.json().get("data", [])
    return [{"id": m.get("id", ""), "owned_by": m.get("owned_by", "")} for m in data]


def funnel_counts(reader: Client, days: int) -> list[dict[str, Any]]:
    """Detection funnel: assets -> proposals -> rules -> incidents -> reviewed."""
    days = max(1, min(days, 90))
    return list(
        reader.query(
            """
            SELECT 'Observed asset proposals' AS stage, count() AS n
            FROM security_logs.asset_proposals FINAL
            WHERE created_at >= now() - INTERVAL {days:UInt32} DAY
            UNION ALL
            SELECT 'Assets in inventory', count()
            FROM security_logs.assets FINAL WHERE is_active = 1
            UNION ALL
            SELECT 'Rule proposals', count() FROM security_logs.rule_proposals FINAL
            WHERE created_at >= now() - INTERVAL {days:UInt32} DAY
            UNION ALL
            SELECT 'Active rules', count() FROM security_logs.alert_rules
            WHERE is_active = 1
            UNION ALL
            SELECT 'Incidents', count() FROM security_logs.alert_incidents
            WHERE triggered_at >= now() - INTERVAL {days:UInt32} DAY
            UNION ALL
            SELECT 'Reviewed incidents', count() FROM security_logs.alert_incidents
            WHERE triggered_at >= now() - INTERVAL {days:UInt32} DAY
              AND disposition != 'new'
            """,
            parameters={"days": days},
        ).named_results()
    )


def incidents_by_severity(reader: Client, days: int) -> list[dict[str, Any]]:
    days = max(1, min(days, 90))
    return list(
        reader.query(
            "SELECT severity, count() AS n FROM security_logs.alert_incidents "
            "WHERE triggered_at >= now() - INTERVAL {days:UInt32} DAY "
            "GROUP BY severity ORDER BY n DESC",
            parameters={"days": days},
        ).named_results()
    )


def tokens_by_model(reader: Client, days: int) -> list[dict[str, Any]]:
    days = max(1, min(days, 90))
    return list(
        reader.query(
            "SELECT model, sum(total_tokens) AS tokens, round(sum(cost), 4) AS cost "
            "FROM security_logs.spend_logs_extended "
            "WHERE timestamp >= now() - INTERVAL {days:UInt32} DAY "
            "GROUP BY model ORDER BY tokens DESC LIMIT 20",
            parameters={"days": days},
        ).named_results()
    )


def sankey_flows(reader: Client, days: int, top: int = 12) -> dict[str, list[dict[str, Any]]]:
    """Sankey flows: model → tool/guardrail → action, from real event links."""
    days = max(1, min(days, 90))
    top = max(1, min(top, 50))
    tools = list(
        reader.query(
            "SELECT model, tool_name AS target, count() AS n "
            "FROM security_logs.events_tool_calls "
            "WHERE timestamp >= now() - INTERVAL {days:UInt32} DAY "
            "GROUP BY model, target ORDER BY n DESC LIMIT {top:UInt32}",
            parameters={"days": days, "top": top},
        ).named_results()
    )
    guards = list(
        reader.query(
            "SELECT model, concat('gr: ', guardrail_name) AS target, count() AS n "
            "FROM security_logs.events_guardrails "
            "WHERE timestamp >= now() - INTERVAL {days:UInt32} DAY "
            "GROUP BY model, target ORDER BY n DESC LIMIT {top:UInt32}",
            parameters={"days": days, "top": top},
        ).named_results()
    )
    actions = list(
        reader.query(
            "SELECT concat('gr: ', guardrail_name) AS source, action AS target, "
            "count() AS n FROM security_logs.events_guardrails "
            "WHERE timestamp >= now() - INTERVAL {days:UInt32} DAY "
            "GROUP BY source, target ORDER BY n DESC LIMIT {top:UInt32}",
            parameters={"days": days, "top": top},
        ).named_results()
    )
    links: list[dict[str, Any]] = []
    for r in tools:
        links.append({"source": str(r["model"]), "target": str(r["target"]), "value": int(r["n"])})
    for r in guards:
        links.append({"source": str(r["model"]), "target": str(r["target"]), "value": int(r["n"])})
    for r in actions:
        links.append({"source": str(r["source"]), "target": str(r["target"]), "value": int(r["n"])})
    return {"links": links}


def mask_details(details_json: str) -> str:
    """Best-effort masking of secrets/PII in a details JSON string."""
    try:
        data: dict[str, Any] = json.loads(details_json)
    except (json.JSONDecodeError, TypeError):
        return details_json
    for key in ("api_key", "requester_ip", "arguments"):
        value = data.get(key)
        if isinstance(value, str) and value and key == "api_key":
            data[key] = value[:6] + "…" if len(value) > 6 else "***"
    return json.dumps(data, ensure_ascii=False, indent=2)


def run_validated_select(reader: Client, sql: str, max_rows: int = 200) -> list[dict[str, Any]]:
    """Run LLM-generated SQL after the Validator; hard row limit on top.

    Raises ValueError on validation failure.
    """
    from agent.validator import validate_sql

    ok, reason = validate_sql(sql)
    if not ok:
        raise ValueError(reason)
    max_rows = max(1, min(max_rows, 1000))
    wrapped = f"SELECT * FROM (\n{sql}\n) LIMIT {max_rows}"
    return list(reader.query(wrapped).named_results())


def events_per_source(reader: Client, minutes: int = 1) -> dict[str, int]:
    """Indicator band: events per source over the last ``minutes`` minutes."""
    minutes = max(1, min(minutes, 60))
    counts: dict[str, int] = {}
    queries = {
        "llm": "SELECT count() AS n FROM security_logs.spend_logs_extended "
        "WHERE timestamp >= now() - INTERVAL {m:UInt32} MINUTE",
        "tools": "SELECT count() AS n FROM security_logs.events_tool_calls "
        "WHERE timestamp >= now() - INTERVAL {m:UInt32} MINUTE",
        "guardrails": "SELECT count() AS n FROM security_logs.events_guardrails "
        "WHERE timestamp >= now() - INTERVAL {m:UInt32} MINUTE",
        "host": "SELECT count() AS n FROM security_logs.audit_events "
        "WHERE timestamp >= now() - INTERVAL {m:UInt32} MINUTE",
        "incidents": "SELECT count() AS n FROM security_logs.alert_incidents "
        "WHERE triggered_at >= now() - INTERVAL {m:UInt32} MINUTE",
    }
    for name, sql in queries.items():
        try:
            row = reader.query(sql, parameters={"m": minutes}).first_item
            counts[name] = int(row["n"]) if row else 0
        except Exception:  # noqa: BLE001 — a missing table must not break the band
            counts[name] = 0
    return counts


def rule_hit_stats(reader: Client, rule_id: str) -> dict[str, Any]:
    """Hit counters for one rule: day / week / all-time and the last hit."""
    row = next(
        iter(
            reader.query(
                "SELECT "
                "countIf(triggered_at >= now() - INTERVAL 1 DAY) AS day, "
                "countIf(triggered_at >= now() - INTERVAL 7 DAY) AS week, "
                "count() AS total, max(triggered_at) AS last_hit "
                "FROM security_logs.alert_incidents WHERE rule_id = {rid:UUID}",
                parameters={"rid": rule_id},
            ).named_results()
        ),
        None,
    )
    if row is None:
        return {"day": 0, "week": 0, "total": 0, "last_hit": None}
    return {
        "day": int(row["day"]),
        "week": int(row["week"]),
        "total": int(row["total"]),
        "last_hit": row["last_hit"],
    }


def rule_hit_series(reader: Client, rule_id: str, days: int = 14) -> list[dict[str, Any]]:
    """Daily hit counts for one rule over the last ``days`` days (chart data)."""
    days = max(1, min(days, 90))
    rows = reader.query(
        "SELECT toDate(triggered_at) AS day, count() AS n "
        "FROM security_logs.alert_incidents "
        "WHERE rule_id = {rid:UUID} AND triggered_at >= now() - INTERVAL {days:UInt32} DAY "
        "GROUP BY day ORDER BY day",
        parameters={"rid": rule_id, "days": days},
    ).named_results()
    by_day = {str(r["day"]): int(r["n"]) for r in rows}
    today = datetime.now(UTC).date()
    out = []
    for i in range(days):
        day = str(today - timedelta(days=days - 1 - i))
        out.append({"day": day, "n": by_day.get(day, 0)})
    return out


def rule_recent_incidents(reader: Client, rule_id: str, limit: int = 10) -> list[dict[str, Any]]:
    """Latest incidents of one rule for the drawer detail list."""
    limit = max(1, min(limit, 50))
    return list(
        reader.query(
            "SELECT incident_id, triggered_at, triggered_value, severity, disposition "
            "FROM security_logs.alert_incidents WHERE rule_id = {rid:UUID} "
            "ORDER BY triggered_at DESC LIMIT {limit:UInt32}",
            parameters={"rid": rule_id, "limit": limit},
        ).named_results()
    )


def chat_sessions(reader: Client, limit: int = 50) -> list[dict[str, Any]]:
    """Past chat sessions (from the ui_audit log), newest activity first."""
    limit = max(1, min(limit, 200))
    return list(
        reader.query(
            "SELECT session_id, min(created_at) AS started, max(created_at) AS last, "
            "count() AS msgs, anyIf(content, role = 'user') AS first_msg "
            "FROM security_logs.ui_audit WHERE kind = 'chat' "
            "GROUP BY session_id ORDER BY last DESC LIMIT {limit:UInt32}",
            parameters={"limit": limit},
        ).named_results()
    )


def chat_history(reader: Client, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Chronological messages of one chat session (from the ui_audit log)."""
    limit = max(1, min(limit, 1000))
    return list(
        reader.query(
            "SELECT role, content, created_at, model FROM security_logs.ui_audit "
            "WHERE kind = 'chat' AND session_id = {sid:String} "
            "ORDER BY created_at ASC LIMIT {limit:UInt32}",
            parameters={"sid": session_id, "limit": limit},
        ).named_results()
    )


def get_object_details(reader: Client, kind: str, object_id: str) -> dict[str, Any] | None:
    """Fetch one referenced object (rule / asset / incident) for the drawer."""
    if kind == "rule":
        row = next(
            iter(
                reader.query(
                    "SELECT 'alert_rules' AS source, rule_id, rule_name AS title, "
                    "query, severity, is_active, last_evaluated, last_hit "
                    "FROM security_logs.alert_rules WHERE rule_id = {rid:UUID}",
                    parameters={"rid": object_id},
                ).named_results()
            ),
            None,
        )
        if row is not None:
            return row
        return next(
            iter(
                reader.query(
                    "SELECT 'rule_proposals' AS source, proposal_id, rationale AS title, "
                    "proposed_query AS query, status, updated_at "
                    "FROM security_logs.rule_proposals FINAL WHERE proposal_id = {rid:UUID}",
                    parameters={"rid": object_id},
                ).named_results()
            ),
            None,
        )
    if kind == "asset":
        return next(
            iter(
                reader.query(
                    "SELECT 'assets' AS source, asset_key, display_name AS title, "
                    "asset_type, owner, criticality, attributes, observation_count, "
                    "last_seen FROM security_logs.assets FINAL WHERE asset_key = {k:String}",
                    parameters={"k": object_id},
                ).named_results()
            ),
            None,
        )
    if kind == "incident":
        return next(
            iter(
                reader.query(
                    "SELECT 'alert_incidents' AS source, incident_id, rule_name AS title, "
                    "severity, triggered_value, context, triggered_at, disposition "
                    "FROM security_logs.alert_incidents WHERE incident_id = {rid:UUID}",
                    parameters={"rid": object_id},
                ).named_results()
            ),
            None,
        )
    return None
