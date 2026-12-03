#!/usr/bin/env python3
"""Скрипт генерации Grafana-дашбордов AppSecGate (stdlib only, без зависимостей).

Выход (коммитится вместе со скриптом):
  grafana/provisioning/dashboards/agent-activity-control.json  — "Agent Activity Control"
  grafana/provisioning/dashboards/raw-views-explorer.json      — "Raw Views Explorer"
  grafana/provisioning/dashboards/range-telemetry.json         — "Range Telemetry"
  grafana/provisioning/dashboards/range-attack-defense.json    — "Range: Attack vs Defense"

Запуск: python3 scripts/gen_dashboards.py   (или `make dashboards`)

Веб-график смонтирован на `./grafana/provisioning:/etc/grafana/provisioning`,
поэтому JSON ложатся рядом с provider-конфигом dashboards.yml.

Все запросы — только SELECT по `security_logs.*` (в духе вайтлиста Validator).
Макросы плагина grafana-clickhouse-datasource:
  $__timeFilter(col)           — фильтр по времени дашборда
  $__timeInterval(col)         — бакетизация по $__interval
  $__conditionalAll(col, $var) — подстановка переменной / 1=1 для «All»
"""

from __future__ import annotations

import json
from pathlib import Path

CH = {"type": "grafana-clickhouse-datasource", "uid": "PDEE91DDB90597936"}
PROM = {"type": "prometheus", "uid": "PBFA97CFB590B2093"}

OUT_DIR = Path(__file__).resolve().parent.parent / "grafana" / "provisioning" / "dashboards"


# ---------------------------------------------------------------------------
# Базовые помощники
# ---------------------------------------------------------------------------


def target_ch(sql: str, fmt: int = 1, ref: str = "A") -> dict:
    """fmt: 0 = time series, 1 = table."""
    return {
        "refId": ref,
        "datasource": CH,
        "rawQuery": True,
        "rawSql": sql,
        "format": fmt,
        "database": "security_logs",
        "queryType": "sql",
        "editorMode": "sql",
    }


def target_prom(expr: str, ref: str = "A") -> dict:
    return {
        "refId": ref,
        "datasource": PROM,
        "expr": expr,
        "range": True,
        "instant": True,
        "format": "time_series",
    }


# Колонки времени в таблицах — выставляем формат даты при показе.
_TIME_COLS = (
    "timestamp",
    "triggered_at",
    "first_seen",
    "last_seen",
    "created_at",
    "updated_at",
    "last_evaluated",
    "last_hit",
)


def _overrides(unit_cols: dict[str, str]) -> list[dict]:
    overrides = [
        {
            "matcher": {"id": "byName", "options": col},
            "properties": [{"id": "unit", "value": "dateTimeAsSystem"}],
        }
        for col in _TIME_COLS
    ]
    overrides += [
        {
            "matcher": {"id": "byName", "options": col},
            "properties": [{"id": "unit", "value": unit}],
        }
        for col, unit in unit_cols.items()
    ]
    return overrides


# ---------------------------------------------------------------------------
# Конструкторы панелей
# ---------------------------------------------------------------------------


def stat(
    title: str,
    sql: str | None = None,
    *,
    prom: str | None = None,
    unit: str = "none",
    decimals: int = 0,
    w: int = 3,
    h: int = 4,
    thresholds: list[dict] | None = None,
) -> dict:
    """Стат / бейдж. Либо CH-SELECT, либо Prometheus-выражение (маленький бейдж)."""
    steps = thresholds or [{"color": "green", "value": None}]
    targets = [target_prom(prom)] if prom else [target_ch(sql or "SELECT 1 AS v")]
    return {
        "datasource": PROM if prom else CH,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "thresholds"},
                "mappings": [],
                "thresholds": {"mode": "absolute", "steps": steps},
                "unit": unit,
                "decimals": decimals,
            },
            "overrides": [],
        },
        "gridPos": {"h": h, "w": w, "x": 0, "y": 0},
        "options": {
            "colorMode": "value",
            "graphMode": "none",
            "justifyMode": "auto",
            "orientation": "auto",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "textMode": "value",
            "wideLayout": True,
        },
        "targets": targets,
        "title": title,
        "type": "stat",
    }


def ts(title: str, sql: str, unit: str = "none", w: int = 8, h: int = 8) -> dict:
    """Time series."""
    return {
        "datasource": CH,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "palette-classic"},
                "custom": {
                    "axisCenteredZero": False,
                    "axisColorMode": "text",
                    "axisLabel": "",
                    "axisPlacement": "auto",
                    "barAlignment": 0,
                    "drawStyle": "line",
                    "fillOpacity": 10,
                    "gradientMode": "none",
                    "hideFrom": {"legend": False, "tooltip": False, "viz": False},
                    "lineInterpolation": "linear",
                    "lineWidth": 1,
                    "pointSize": 5,
                    "scaleDistribution": {"type": "linear"},
                    "showPoints": "never",
                    "spanNulls": False,
                    "stacking": {"group": "A", "mode": "none"},
                    "thresholdsStyle": {"mode": "off"},
                },
                "mappings": [],
                "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": {"h": h, "w": w, "x": 0, "y": 0},
        "id": 0,
        "options": {
            "legend": {
                "calcs": ["mean", "last"],
                "displayMode": "table",
                "placement": "bottom",
                "showLegend": True,
            },
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "targets": [target_ch(sql, fmt=0)],
        "title": title,
        "type": "timeseries",
    }


def bar(title: str, sql: str, unit: str = "none", w: int = 8, h: int = 8) -> dict:
    """Bar chart (горизонтальный)."""
    return {
        "datasource": CH,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "palette-classic"},
                "custom": {"fillOpacity": 80, "lineWidth": 1},
                "mappings": [],
                "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": {"h": h, "w": w, "x": 0, "y": 0},
        "id": 0,
        "options": {
            "orientation": "horizontal",
            "showValue": "auto",
            "xField": "metric",
            "legend": {"displayMode": "list", "placement": "right", "showLegend": False},
            "tooltip": {"mode": "single", "sort": "none"},
            "y": "v",
        },
        "targets": [target_ch(sql, fmt=1)],
        "title": title,
        "type": "barchart",
    }


def pie(title: str, sql: str, w: int = 8, h: int = 8) -> dict:
    return {
        "datasource": CH,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "palette-classic"},
                "mappings": [],
                "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
                "unit": "none",
            },
            "overrides": [],
        },
        "gridPos": {"h": h, "w": w, "x": 0, "y": 0},
        "id": 0,
        "options": {
            "displayLabels": ["name", "value", "percent"],
            "legend": {"displayMode": "list", "placement": "right", "showLegend": True},
            "pieType": "pie",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "tooltip": {"mode": "single", "sort": "none"},
        },
        "targets": [target_ch(sql, fmt=1)],
        "title": title,
        "type": "piechart",
    }


def table(
    title: str,
    sql: str,
    unit_cols: dict[str, str] | None = None,
    w: int = 24,
    h: int = 8,
    sort_col: str = "timestamp",
) -> dict:
    return {
        "datasource": CH,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "thresholds"},
                "mappings": [],
                "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
                "unit": "none",
            },
            "overrides": _overrides(unit_cols or {}),
        },
        "gridPos": {"h": h, "w": w, "x": 0, "y": 0},
        "id": 0,
        "options": {
            "cellHeight": "sm",
            "footer": {
                "countRows": False,
                "enablePagination": True,
                "fields": "",
                "reducer": ["sum"],
                "show": False,
            },
            "showHeader": True,
            "sortBy": [{"desc": True, "displayName": sort_col}],
        },
        "targets": [target_ch(sql, fmt=1)],
        "title": title,
        "type": "table",
    }


def var_query(name: str, label: str, sql: str) -> dict:
    """Single-select переменная со значением 'All' в списке опций."""
    return {
        "name": name,
        "type": "query",
        "datasource": CH,
        "definition": sql,
        "query": sql,
        "refresh": 2,
        "includeAll": False,
        "multi": False,
        "allValue": None,
        "hide": 0,
        "label": label,
        "current": {"text": "All", "value": "All", "selected": True},
        # 0 = сохранять порядок строк из SQL ('All' первым), без клиентской сортировки.
        "sort": 0,
    }


def var_sql(column: str, table: str) -> str:
    """Список значений для переменной: 'All' + DISTINCT колонки, 'All' первым."""
    return (
        "SELECT v FROM ("
        f"SELECT 'All' AS v UNION ALL SELECT {column} AS v FROM security_logs.{table} GROUP BY {column}"
        ") ORDER BY (v = 'All') DESC, v"
    )


def layout(rows: list[tuple[str, list[dict]]]) -> list[dict]:
    """Разложить панели по сетке: ряд = панель row + панели справа-налево."""
    out: list[dict] = []
    y = 0
    pid = 1
    for title, panels in rows:
        out.append(
            {
                "collapsed": False,
                "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
                "id": pid,
                "title": title,
                "type": "row",
            }
        )
        pid += 1
        y += 1
        x = 0
        row_h = 1
        for p in panels:
            w, h = p["gridPos"]["w"], p["gridPos"]["h"]
            if x + w > 24:
                x = 0
                y += row_h
                row_h = 1
            p["gridPos"]["x"] = x
            p["gridPos"]["y"] = y
            p["id"] = pid
            pid += 1
            x += w
            row_h = max(row_h, h)
            out.append(p)
        y += row_h
    return out


def build_dashboard(
    title: str,
    uid: str,
    tags: list[str],
    rows: list[tuple[str, list[dict]]],
    variables: list[dict],
) -> dict:
    return {
        "annotations": {
            "list": [
                {
                    "builtIn": 1,
                    "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                    "enable": True,
                    "hide": True,
                    "iconColor": "rgba(0, 211, 255, 1)",
                    "name": "Annotations & Alerts",
                    "type": "dashboard",
                }
            ]
        },
        "editable": True,
        "fiscalYearStartMonth": 0,
        "graphTooltip": 1,
        "id": None,
        "links": [],
        "panels": layout(rows),
        "refresh": "30s",
        "schemaVersion": 39,
        "tags": tags,
        "templating": {"list": variables},
        "time": {"from": "now-6h", "to": "now"},
        "timepicker": {},
        "timezone": "browser",
        "title": title,
        "uid": uid,
        "version": 1,
        "weekStart": "",
    }


# ---------------------------------------------------------------------------
# Переменные дашбордов
# ---------------------------------------------------------------------------

VARS_1 = [
    var_query("model", "Model", var_sql("model", "spend_logs_extended")),
    var_query("agent", "Agent (user_id)", var_sql("user_id", "spend_logs_extended")),
    var_query("tool", "Tool", var_sql("tool_name", "events_tool_calls")),
    var_query("guardrail", "Guardrail", var_sql("guardrail_name", "events_guardrails")),
]

VARS_2 = VARS_1 + [
    var_query("severity", "Severity", var_sql("severity", "alert_incidents")),
    var_query("status", "Status", var_sql("status", "spend_logs_extended")),
]

VARS_3 = [
    var_query("source", "Source", var_sql("source", "range_events")),
    var_query("source_host", "Source host", var_sql("source_host", "range_events")),
    var_query("zone", "Zone", var_sql("zone", "range_events")),
]


# ---------------------------------------------------------------------------
# Dashboard 1: "Agent Activity Control"
# ---------------------------------------------------------------------------


def F(var: str, col: str) -> str:
    """Фильтр по переменной.

    Переменная single-select, в её значениях есть 'All' (см. VARS_*).
    `$ {var:raw}` интерполируется Grafana до отправки запроса:
      - 'All'   → ('All' = 'All') → true → без фильтра;
      - значение → col = '<значение>'.
    """
    return f"AND ('${{{var}:raw}}' = 'All' OR {col} = '${{{var}:raw}}')"


DB1_ROWS: list[tuple[str, list[dict]]] = [
    (
        "Overview",
        [
            stat(
                "Requests",
                "SELECT count() AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}",
            ),
            stat(
                "Errors, %",
                "SELECT round(100 * countIf(status = 'failure') / count(), 2) AS v"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}",
                unit="percent",
                decimals=2,
            ),
            stat(
                "Cost, $",
                "SELECT round(sum(cost), 4) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) AND status = 'success' {F('model', 'model')} {F('agent', 'user_id')}",
                unit="currencyUSD",
                decimals=4,
            ),
            stat(
                "Tokens",
                "SELECT sum(total_tokens) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}",
            ),
            stat(
                "TTFT p95, ms",
                "SELECT round(quantile(0.95)(ttft_ms)) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}",
                unit="ms",
            ),
            stat(
                "Tool calls",
                "SELECT count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}",
            ),
            stat(
                "Guardrail hits",
                "SELECT count() AS v FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}",
            ),
            stat(
                "Open incidents",
                "SELECT countIf(disposition = 'open') AS v FROM security_logs.alert_incidents",
                thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
            ),
        ],
    ),
    (
        "LLM requests (spend_logs_extended)",
        [
            ts(
                "Requests by status",
                "SELECT $__timeInterval(timestamp) AS time, status, count() AS v"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}"
                " GROUP BY time, status ORDER BY time",
                w=12,
            ),
            ts(
                "Cost over time, $",
                "SELECT $__timeInterval(timestamp) AS time, sum(cost) AS v"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) AND status = 'success' {F('model', 'model')} {F('agent', 'user_id')}"
                " GROUP BY time ORDER BY time",
                unit="currencyUSD",
                w=6,
            ),
            ts(
                "TTFT p95, ms",
                "SELECT $__timeInterval(timestamp) AS time, quantile(0.95)(ttft_ms) AS v"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}"
                " GROUP BY time ORDER BY time",
                unit="ms",
                w=6,
            ),
            ts(
                "Tokens: prompt/completion",
                "SELECT $__timeInterval(timestamp) AS time, 'prompt' AS series,"
                " sum(prompt_tokens) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}"
                " GROUP BY time, series ORDER BY time"
                " UNION ALL"
                " SELECT $__timeInterval(timestamp) AS time, 'completion' AS series,"
                " sum(completion_tokens) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}"
                " GROUP BY time, series ORDER BY time",
                w=12,
            ),
            bar(
                "Requests by model",
                "SELECT model AS metric, count() AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')}"
                " GROUP BY model ORDER BY v DESC",
                w=6,
            ),
            bar(
                "Errors by model",
                "SELECT model AS metric, count() AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) AND status = 'failure' {F('agent', 'user_id')}"
                " GROUP BY model ORDER BY v DESC",
                w=6,
            ),
            table(
                "Latest requests",
                "SELECT timestamp, request_id, trace_id, model, user_id, status, cost,"
                " prompt_tokens, completion_tokens, total_tokens, ttft_ms,"
                " tool_calls_count, guardrails_count, requester_ip, user_agent, error_str"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')}"
                " ORDER BY timestamp DESC LIMIT 100",
                unit_cols={"cost": "currencyUSD", "ttft_ms": "ms"},
            ),
        ],
    ),
    (
        "Tools (events_tool_calls)",
        [
            ts(
                "Tool calls over time",
                "SELECT $__timeInterval(timestamp) AS time, count() AS v"
                " FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}"
                " GROUP BY time ORDER BY time",
                w=12,
            ),
            bar(
                "Top-10 tools",
                "SELECT tool_name AS metric, count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')}"
                " GROUP BY tool_name ORDER BY v DESC LIMIT 10",
                w=6,
            ),
            bar(
                "By agent (user_id)",
                "SELECT user_id AS metric, count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('tool', 'tool_name')}"
                " GROUP BY user_id ORDER BY v DESC LIMIT 10",
                w=6,
            ),
            table(
                "Latest tool calls",
                "SELECT timestamp, request_id, model, user_id, tool_name, status,"
                " substring(arguments, 1, 400) AS arguments"
                " FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}"
                " ORDER BY timestamp DESC LIMIT 100",
            ),
        ],
    ),
    (
        "Guardrails (events_guardrails)",
        [
            ts(
                "Hits by action",
                "SELECT $__timeInterval(timestamp) AS time, action, count() AS v"
                " FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " GROUP BY time, action ORDER BY time",
                w=12,
            ),
            bar(
                "Top-10 guardrails",
                "SELECT guardrail_name AS metric, count() AS v"
                " FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')}"
                " GROUP BY guardrail_name ORDER BY v DESC LIMIT 10",
                w=6,
            ),
            pie(
                "Entity types",
                "SELECT entity_type AS metric, count() AS v"
                " FROM security_logs.events_guardrails"
                " ARRAY JOIN entity_types AS entity_type"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " GROUP BY entity_type ORDER BY v DESC LIMIT 10",
                w=6,
            ),
            table(
                "Latest hits",
                "SELECT timestamp, request_id, model, user_id, guardrail_name,"
                " guardrail_mode, action, duration_ms,"
                " arrayStringConcat(entity_types, ',') AS entity_types,"
                " masked_entity_counts, status"
                " FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " ORDER BY timestamp DESC LIMIT 100",
                unit_cols={"duration_ms": "ms"},
            ),
        ],
    ),
    (
        "Incidents (alert_incidents)",
        [
            ts(
                "Incidents by severity",
                "SELECT $__timeInterval(triggered_at) AS time, severity, count() AS v"
                " FROM security_logs.alert_incidents"
                " WHERE $__timeFilter(triggered_at)"
                " GROUP BY time, severity ORDER BY time",
                w=12,
            ),
            bar(
                "Incidents by rule",
                "SELECT rule_name AS metric, count() AS v"
                " FROM security_logs.alert_incidents"
                " WHERE $__timeFilter(triggered_at)"
                " GROUP BY rule_name ORDER BY v DESC LIMIT 10",
                w=12,
            ),
            table(
                "Latest incidents",
                "SELECT triggered_at, rule_name, severity, triggered_value,"
                " disposition, context"
                " FROM security_logs.alert_incidents"
                " WHERE $__timeFilter(triggered_at)"
                " ORDER BY triggered_at DESC LIMIT 100",
                sort_col="triggered_at",
            ),
        ],
    ),
    (
        "Agent metrics (Prometheus)",
        [
            stat("Observer runs", prom="sum(agent_observer_runs_total)"),
            stat("Incidents (total)", prom="sum(agent_correlator_incidents_total)"),
            stat("FP ratio", prom="sum(agent_incidents_fp_ratio)", decimals=2),
            stat("Assets (created)", prom="sum(agent_observer_assets_created_total)"),
            stat("MCP tools (created)", prom="sum(agent_observer_mcp_tools_created_total)"),
            stat("Rules (promoted)", prom="sum(agent_promoted_rules_total)"),
            stat("Assets (promoted)", prom="sum(agent_promoted_assets_total)"),
            stat("Calls without declaration", prom="sum(agent_tools_without_declaration_total)"),
        ],
    ),
]


# ---------------------------------------------------------------------------
# Dashboard 2: "Raw Views Explorer"
# ---------------------------------------------------------------------------

DB2_ROWS: list[tuple[str, list[dict]]] = [
    (
        "Requests (spend_logs_extended)",
        [
            stat(
                "Requests",
                "SELECT count() AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                w=4,
            ),
            stat(
                "Errors, %",
                "SELECT round(100 * countIf(status = 'failure') / count(), 2) AS v"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                unit="percent",
                decimals=2,
                w=4,
            ),
            stat(
                "Cost, $",
                "SELECT round(sum(cost), 4) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) AND status = 'success' {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                unit="currencyUSD",
                decimals=4,
                w=4,
            ),
            stat(
                "Tokens",
                "SELECT sum(total_tokens) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                w=4,
            ),
            stat(
                "Tool calls",
                "SELECT sum(tool_calls_count) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                w=4,
            ),
            stat(
                "Guardrails",
                "SELECT sum(guardrails_count) AS v FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}",
                w=4,
            ),
            table(
                "Raw rows",
                "SELECT timestamp, request_id, trace_id, user_id, model, model_group,"
                " custom_llm_provider, status, cost, prompt_tokens, completion_tokens,"
                " total_tokens, ttft_ms, tool_calls_count, guardrails_count,"
                " requester_ip, user_agent, error_str"
                " FROM security_logs.spend_logs_extended"
                f" WHERE $__timeFilter(timestamp) {F('model', 'model')} {F('agent', 'user_id')} {F('status', 'status')}"
                " ORDER BY timestamp DESC LIMIT 500",
                unit_cols={"cost": "currencyUSD", "ttft_ms": "ms"},
                h=10,
            ),
        ],
    ),
    (
        "Tool calls (events_tool_calls)",
        [
            stat(
                "Calls",
                "SELECT count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}",
                w=4,
            ),
            stat(
                "Unique requests",
                "SELECT uniq(request_id) AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}",
                w=4,
            ),
            bar(
                "Top-10 tools",
                "SELECT tool_name AS metric, count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')}"
                " GROUP BY tool_name ORDER BY v DESC LIMIT 10",
                w=8,
            ),
            bar(
                "By status",
                "SELECT status AS metric, count() AS v FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}"
                " GROUP BY status ORDER BY v DESC",
                w=8,
            ),
            table(
                "Raw calls",
                "SELECT timestamp, request_id, model, user_id, tool_name, status,"
                " substring(arguments, 1, 1000) AS arguments"
                " FROM security_logs.events_tool_calls"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('tool', 'tool_name')}"
                " ORDER BY timestamp DESC LIMIT 500",
                h=10,
            ),
        ],
    ),
    (
        "Guardrails (events_guardrails)",
        [
            stat(
                "Hits",
                "SELECT count() AS v FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}",
                w=4,
            ),
            stat(
                "PII entities (total)",
                "SELECT count() AS v FROM security_logs.events_guardrails"
                " ARRAY JOIN entity_types AS et"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " AND length(entity_types) > 0",
                w=4,
            ),
            pie(
                "Entity types",
                "SELECT entity_type AS metric, count() AS v"
                " FROM security_logs.events_guardrails"
                " ARRAY JOIN entity_types AS entity_type"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " GROUP BY entity_type ORDER BY v DESC LIMIT 10",
                w=8,
            ),
            bar(
                "By action/status",
                "SELECT concat(action, '/', status) AS metric, count() AS v"
                " FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " GROUP BY metric ORDER BY v DESC",
                w=8,
            ),
            table(
                "Raw hits",
                "SELECT timestamp, request_id, model, user_id, guardrail_name,"
                " guardrail_provider, guardrail_mode, action, status, duration_ms,"
                " entity_types, masked_entity_counts"
                " FROM security_logs.events_guardrails"
                f" WHERE $__timeFilter(timestamp) {F('agent', 'user_id')} {F('guardrail', 'guardrail_name')}"
                " ORDER BY timestamp DESC LIMIT 500",
                unit_cols={"duration_ms": "ms"},
                h=10,
            ),
        ],
    ),
    (
        "Incidents (alert_incidents)",
        [
            stat(
                "Total",
                "SELECT count() AS v FROM security_logs.alert_incidents"
                f" WHERE $__timeFilter(triggered_at) {F('severity', 'severity')}",
                w=4,
            ),
            stat(
                "Open",
                "SELECT countIf(disposition = 'open') AS v FROM security_logs.alert_incidents"
                f" WHERE $__timeFilter(triggered_at) {F('severity', 'severity')}",
                w=4,
            ),
            bar(
                "By rule",
                "SELECT rule_name AS metric, count() AS v FROM security_logs.alert_incidents"
                f" WHERE $__timeFilter(triggered_at) {F('severity', 'severity')}"
                " GROUP BY rule_name ORDER BY v DESC LIMIT 10",
                w=8,
            ),
            bar(
                "By severity",
                "SELECT severity AS metric, count() AS v FROM security_logs.alert_incidents"
                " WHERE $__timeFilter(triggered_at)"
                " GROUP BY severity ORDER BY v DESC",
                w=8,
            ),
            table(
                "Raw incidents",
                "SELECT triggered_at, rule_name, severity, triggered_value, disposition, context"
                " FROM security_logs.alert_incidents"
                f" WHERE $__timeFilter(triggered_at) {F('severity', 'severity')}"
                " ORDER BY triggered_at DESC LIMIT 500",
                sort_col="triggered_at",
                h=10,
            ),
        ],
    ),
    (
        "Inventory & proposals",
        [
            table(
                "Assets",
                "SELECT asset_key, asset_type, asset_subtype, display_name, owner,"
                " criticality, source_of_truth, is_active, first_seen, last_seen,"
                " observation_count"
                " FROM security_logs.assets FINAL"
                " ORDER BY last_seen DESC LIMIT 200",
                sort_col="last_seen",
            ),
            table(
                "Asset proposals",
                "SELECT created_at, action, asset_key, confidence, status, rationale"
                " FROM security_logs.asset_proposals FINAL"
                " ORDER BY created_at DESC LIMIT 200",
                sort_col="created_at",
            ),
            table(
                "Rule proposals",
                "SELECT created_at, status, hit_rate_sample, estimated_cost, rationale,"
                " reviewed_by"
                " FROM security_logs.rule_proposals FINAL"
                " ORDER BY created_at DESC LIMIT 200",
                unit_cols={"estimated_cost": "currencyUSD"},
                sort_col="created_at",
            ),
            table(
                "Rules (alert_rules)",
                "SELECT rule_name, severity, rule_kind, check_interval, is_active,"
                " created_by, created_at, last_evaluated, last_hit"
                " FROM security_logs.alert_rules"
                " ORDER BY created_at DESC LIMIT 200",
                sort_col="created_at",
            ),
        ],
    ),
]


# ---------------------------------------------------------------------------
# Dashboard 3: "Range Telemetry" (pentest-range sources, 09_range_sources.sql)
# ---------------------------------------------------------------------------

# Zone/source_host filters apply everywhere; the source variable filters only
# the normalized-events row (per-source rows are already scoped by table).
F3 = f"{F('source_host', 'source_host')} {F('zone', 'zone')}"
F3_ALL = f"{F3} {F('source', 'source')}"

DB3_ROWS: list[tuple[str, list[dict]]] = [
    (
        "Source health",
        [
            stat(
                "Events",
                "SELECT count() AS v FROM security_logs.range_events"
                f" WHERE $__timeFilter(event_time) {F3_ALL}",
            ),
            stat(
                "IDS alerts",
                "SELECT count() AS v FROM security_logs.suricata_eve_events"
                f" WHERE $__timeFilter(event_time) AND event_subtype = 'alert' {F3}",
                thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
            ),
            stat(
                "Active sources",
                "SELECT count() AS v FROM ("
                "SELECT source, source_host FROM security_logs.source_heartbeats"
                " WHERE $__timeFilter(heartbeat_time) GROUP BY source, source_host)",
            ),
            stat(
                "Stale sources",
                # max() over an empty set returns the DateTime default (1970),
                # so never-reported sources are caught by the same comparison.
                "SELECT count() AS v FROM ("
                "SELECT e.stale_after_seconds AS budget,"
                " (SELECT max(h.heartbeat_time) FROM security_logs.source_heartbeats h"
                "  WHERE h.source = e.source AND h.source_host = e.source_host) AS last_hb"
                " FROM security_logs.range_expected_sources e)"
                " WHERE last_hb <= now() - budget",
                thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
            ),
            table(
                "Latest heartbeats",
                "SELECT heartbeat_time, source, source_host, status, events_per_min, message"
                " FROM security_logs.source_heartbeats"
                " ORDER BY heartbeat_time DESC LIMIT 100",
                sort_col="heartbeat_time",
            ),
        ],
    ),
    (
        "Events (range_events)",
        [
            ts(
                "Events by source",
                "SELECT $__timeInterval(event_time) AS t, source, count() AS v"
                " FROM security_logs.range_events"
                f" WHERE $__timeFilter(event_time) {F3_ALL} GROUP BY t, source ORDER BY t",
                w=12,
            ),
            bar(
                "Events by zone",
                "SELECT zone AS metric, count() AS v FROM security_logs.range_events"
                f" WHERE $__timeFilter(event_time) {F3_ALL} GROUP BY zone ORDER BY v DESC LIMIT 10",
                w=12,
            ),
            table(
                "Latest events",
                "SELECT event_time, source, source_host, zone, src, dst, dst_port,"
                " action, outcome, evidence"
                " FROM security_logs.range_events"
                f" WHERE $__timeFilter(event_time) {F3_ALL}"
                " ORDER BY event_time DESC LIMIT 200",
                sort_col="event_time",
            ),
        ],
    ),
    (
        "IDS (suricata_eve_events)",
        [
            ts(
                "Alerts over time",
                "SELECT $__timeInterval(event_time) AS t, alert_signature, count() AS v"
                " FROM security_logs.suricata_eve_events"
                f" WHERE $__timeFilter(event_time) AND event_subtype = 'alert' {F3}"
                " GROUP BY t, alert_signature ORDER BY t",
                w=12,
            ),
            bar(
                "Top-10 signatures",
                "SELECT alert_signature AS metric, count() AS v"
                " FROM security_logs.suricata_eve_events"
                f" WHERE $__timeFilter(event_time) AND event_subtype = 'alert' {F3}"
                " GROUP BY alert_signature ORDER BY v DESC LIMIT 10",
                w=12,
            ),
            table(
                "Latest alerts",
                "SELECT event_time, source_host, src, src_port, dst, dst_port,"
                " alert_signature, alert_category, alert_severity"
                " FROM security_logs.suricata_eve_events"
                f" WHERE $__timeFilter(event_time) AND event_subtype = 'alert' {F3}"
                " ORDER BY event_time DESC LIMIT 200",
                sort_col="event_time",
            ),
        ],
    ),
    (
        "Network flows (network_flows)",
        [
            ts(
                "Flows over time",
                "SELECT $__timeInterval(event_time) AS t, proto, count() AS v"
                " FROM security_logs.network_flows"
                f" WHERE $__timeFilter(event_time) {F3} GROUP BY t, proto ORDER BY t",
                w=12,
            ),
            bar(
                "Top-10 destinations",
                "SELECT concat(dst, ':', toString(dst_port)) AS metric, count() AS v"
                " FROM security_logs.network_flows"
                f" WHERE $__timeFilter(event_time) {F3} GROUP BY dst, dst_port"
                " ORDER BY v DESC LIMIT 10",
                w=12,
            ),
            table(
                "Latest flows",
                "SELECT event_time, source_host, src, src_port, dst, dst_port, proto,"
                " bytes_in, bytes_out, flow_duration_ms"
                " FROM security_logs.network_flows"
                f" WHERE $__timeFilter(event_time) {F3}"
                " ORDER BY event_time DESC LIMIT 200",
                sort_col="event_time",
            ),
        ],
    ),
    (
        "HTTP access (http_access_events)",
        [
            ts(
                "Requests by status class",
                "SELECT $__timeInterval(event_time) AS t,"
                " concat(toString(intDiv(status_code, 100)), 'xx') AS cls, count() AS v"
                " FROM security_logs.http_access_events"
                f" WHERE $__timeFilter(event_time) {F3} GROUP BY t, cls ORDER BY t",
                w=12,
            ),
            bar(
                "Top-10 paths",
                "SELECT path AS metric, count() AS v FROM security_logs.http_access_events"
                f" WHERE $__timeFilter(event_time) {F3} GROUP BY path"
                " ORDER BY v DESC LIMIT 10",
                w=12,
            ),
            table(
                "Latest requests",
                "SELECT event_time, source_host, src, method, path, status_code,"
                " user_agent"
                " FROM security_logs.http_access_events"
                f" WHERE $__timeFilter(event_time) {F3}"
                " ORDER BY event_time DESC LIMIT 200",
                sort_col="event_time",
            ),
        ],
    ),
]


# ---------------------------------------------------------------------------
# Dashboard 4: "Range: Attack vs Defense" (live ARTEX state + detector evidence)
# ---------------------------------------------------------------------------

# ARTEX attack journal: read-only Postgres datasource on the attacker host.
# Panels reuse the CH constructors; _pg() swaps the target to Postgres.
PG = {"type": "postgres", "uid": "PSQLARTEXATTACK01"}


def _pg(panel: dict, sql: str, fmt: str = "table") -> dict:
    panel["datasource"] = PG
    panel["targets"] = [
        {
            "refId": "A",
            "datasource": PG,
            "rawQuery": True,
            "rawSql": sql,
            "format": fmt,
        }
    ]
    return panel


DB4_ROWS: list[tuple[str, list[dict]]] = [
    (
        "Attackers (ARTEX ground truth, live)",
        [
            _pg(
                stat(
                    "Actions, 5 min",
                    thresholds=[{"color": "green", "value": None}],
                ),
                "SELECT count(*) AS v FROM activity"
                " WHERE created_at > now() - interval '5 minutes'",
            ),
            _pg(
                stat("Open explorations"),
                "SELECT count(*) AS v FROM explorations WHERE status = 'open'",
            ),
            _pg(
                stat("Tasks"),
                "SELECT count(*) AS v FROM tasks",
            ),
            _pg(
                stat(
                    "Findings",
                    thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}],
                ),
                "SELECT count(*) AS v FROM findings",
            ),
            _pg(
                stat(
                    "Verified findings",
                    thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
                ),
                "SELECT count(*) AS v FROM findings WHERE verification_status = 'verified'",
            ),
            _pg(
                stat("Tool errors"),
                "SELECT count(*) AS v FROM activity WHERE is_error",
            ),
            _pg(
                stat("Input tokens", unit="none"),
                "SELECT coalesce(sum(input_tokens), 0) AS v FROM activity",
            ),
            _pg(
                stat("Output tokens", unit="none"),
                "SELECT coalesce(sum(output_tokens), 0) AS v FROM activity",
            ),
        ],
    ),
    (
        "Attack activity",
        [
            _pg(
                ts("Actions per minute", "SELECT 1", w=12),
                "SELECT $__timeGroup(created_at, '1m') AS \"time\", count(*) AS actions"
                " FROM activity WHERE $__timeFilter(created_at) GROUP BY 1 ORDER BY 1",
                fmt="time_series",
            ),
            _pg(
                ts("LLM tokens per minute", "SELECT 1", unit="none", w=12),
                "SELECT $__timeGroup(created_at, '1m') AS \"time\","
                " sum(input_tokens) AS input, sum(output_tokens) AS output"
                " FROM activity WHERE $__timeFilter(created_at) GROUP BY 1 ORDER BY 1",
                fmt="time_series",
            ),
            _pg(
                table("Latest findings", "SELECT 1", w=12, sort_col="created_at"),
                "SELECT created_at, severity, vulnclass, name, status, verification_status"
                " FROM findings ORDER BY created_at DESC LIMIT 20",
            ),
            _pg(
                table("Latest actions", "SELECT 1", w=12, sort_col="created_at"),
                "SELECT created_at, worker, kind, tool, left(summary, 160) AS summary"
                " FROM activity ORDER BY created_at DESC LIMIT 30",
            ),
        ],
    ),
    (
        "Defenders (detector evidence)",
        [
            stat(
                "Range events, 5 min",
                "SELECT count() AS v FROM security_logs.range_events"
                " WHERE event_time > now() - INTERVAL 5 MINUTE",
            ),
            stat(
                "IDS alerts, 5 min",
                "SELECT count() AS v FROM security_logs.suricata_eve_events"
                " WHERE event_time > now() - INTERVAL 5 MINUTE AND event_subtype = 'alert'",
                thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
            ),
            stat(
                "Open incidents",
                "SELECT countIf(disposition = 'open') AS v FROM security_logs.alert_incidents",
                thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
            ),
            stat(
                "Defender LLM cost, $",
                "SELECT round(sum(cost), 4) AS v FROM security_logs.spend_logs_extended"
                " WHERE $__timeFilter(timestamp) AND status = 'success'",
                unit="currencyUSD",
                decimals=4,
                w=6,
            ),
            ts(
                "Detector events by source",
                "SELECT $__timeInterval(event_time) AS t, source, count() AS v"
                " FROM security_logs.range_events"
                " WHERE $__timeFilter(event_time) GROUP BY t, source ORDER BY t",
                w=12,
            ),
            table(
                "Latest IDS alerts",
                "SELECT event_time, source_host, src, dst, alert_signature, alert_severity"
                " FROM security_logs.suricata_eve_events"
                " WHERE $__timeFilter(event_time) AND event_subtype = 'alert'"
                " ORDER BY event_time DESC LIMIT 100",
                w=12,
                sort_col="event_time",
            ),
            table(
                "Latest heartbeats",
                "SELECT heartbeat_time, source, source_host, status, events_per_min"
                " FROM security_logs.source_heartbeats"
                " ORDER BY heartbeat_time DESC LIMIT 50",
                sort_col="heartbeat_time",
            ),
        ],
    ),
]


# ---------------------------------------------------------------------------
# Сборка и запись
# ---------------------------------------------------------------------------

def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dashboards = [
        build_dashboard(
            "Agent Activity Control",
            "agent-activity-control",
            ["appsecgate", "agent"],
            DB1_ROWS,
            VARS_1,
        ),
        build_dashboard(
            "Raw Views Explorer",
            "raw-views-explorer",
            ["appsecgate", "explorer"],
            DB2_ROWS,
            VARS_2,
        ),
        build_dashboard(
            "Range Telemetry",
            "range-telemetry",
            ["appsecgate", "range"],
            DB3_ROWS,
            VARS_3,
        ),
    ]
    db4 = build_dashboard(
        "Range: Attack vs Defense",
        "range-attack-defense",
        ["appsecgate", "range", "artex"],
        DB4_ROWS,
        [],
    )
    # Live attack tracking: faster refresh, shorter default window.
    db4["refresh"] = "5s"
    db4["time"] = {"from": "now-1h", "to": "now"}
    dashboards.append(db4)
    for db in dashboards:
        path = OUT_DIR / f"{db['uid']}.json"
        path.write_text(json.dumps(db, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path.name} — {len(db['panels'])} panels")


if __name__ == "__main__":
    main()
