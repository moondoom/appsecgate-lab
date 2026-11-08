"""UI queries: event projection builder, validated SELECT, masking."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agent.ui.queries import (
    EventFilter,
    build_events_query,
    mask_details,
    run_validated_select,
)


def test_build_events_query_union_and_limit() -> None:
    query, params = build_events_query(EventFilter())
    assert "UNION ALL" in query
    assert "security_logs.spend_logs_extended" in query
    assert "security_logs.alert_incidents" in query
    assert "LIMIT 100" in query
    assert params == {}


def test_build_events_query_filters_are_parameterized() -> None:
    flt = EventFilter(
        sources=("llm_requests",),
        time_from=datetime(2026, 1, 1, tzinfo=UTC),
        status="failure",
        model="gpt-x'; DROP TABLE security_logs.assets; --",
        search="req-1",
        limit=10,
    )
    query, params = build_events_query(flt)
    # hostile input must stay a bound parameter, never reach the SQL text
    assert "gpt-x" not in query
    assert any(v == flt.model for v in params.values())
    assert "LIMIT 10" in query
    assert "status = {p_status_0:String}" in query
    assert "model = {p_model_0:String}" in query


def test_build_events_query_unknown_source_falls_back() -> None:
    query, _ = build_events_query(EventFilter(sources=("nope",)))
    assert "security_logs.spend_logs_extended" in query


def test_limit_clamped() -> None:
    query, _ = build_events_query(EventFilter(limit=99999))
    assert "LIMIT 1000" in query


class _FakeResult:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def named_results(self):
        return iter(self._rows)


class _FakeReader:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def query(self, sql: str, parameters=None):
        self.queries.append(sql)
        return _FakeResult([{"a": 1}])


def test_run_validated_select_rejects_bad_sql() -> None:
    reader = _FakeReader()
    with pytest.raises(ValueError, match="not_select"):
        run_validated_select(reader, "DELETE FROM security_logs.assets")
    assert reader.queries == []


def test_run_validated_select_wraps_limit() -> None:
    reader = _FakeReader()
    rows = run_validated_select(reader, "SELECT 1 AS a FROM security_logs.assets")
    assert rows == [{"a": 1}]
    assert "LIMIT 200" in reader.queries[0]


def test_mask_details() -> None:
    masked = mask_details('{"api_key": "sk-abcdef123456", "model": "m1"}')
    assert "sk-abcdef123456" not in masked
    assert "sk-abc…" in masked
    assert '"model": "m1"' in masked
