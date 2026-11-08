"""UI chat v2: tool permissions (validated read-only SQL, pandas, drafts)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from agent.ui import chat as chat_mod


class _FakeWriter:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, list]] = []

    def insert(self, table: str, rows: list, column_names: list[str]) -> None:
        self.inserts.append((table, rows))


class _FakeReader:
    def __init__(self) -> None:
        self.queries: list[str] = []

    class _Result:
        def named_results(self):
            return iter([{"n": 1, "model": "m1"}])

    def query(self, sql: str, parameters=None):
        self.queries.append(sql)
        return self._Result()


def _patch_llm(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> None:
    it = iter(answers)

    async def fake(messages: list[dict[str, str]], model: str, meta: dict | None = None):
        yield next(it, '{"answer": "done"}')

    monkeypatch.setattr(chat_mod, "_stream_llm", fake)


def _collect(reader, writer, *args, **kwargs) -> list[dict[str, Any]]:
    async def go() -> list[dict[str, Any]]:
        return [e async for e in chat_mod.run_chat(reader, writer, *args, **kwargs)]

    return asyncio.run(go())


def test_plain_answer_no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_llm(monkeypatch, ['{"answer": "All quiet."}'])
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "hi", mode="ask")
    assert events[-1]["type"] == "answer"
    assert events[-1]["text"] == "All quiet."
    assert reader.queries == []
    assert all(t == "security_logs.ui_audit" for t, _ in writer.inserts)


def test_query_tool_validated_then_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_llm(
        monkeypatch,
        [
            json.dumps({"query": "SELECT 1 AS n FROM security_logs.assets"}),
            '{"answer": "There is 1 row."}',
        ],
    )
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "count assets", mode="ask")
    kinds = [e["type"] for e in events if e["type"] != "status"]
    assert kinds == ["token", "tokens_discard", "step", "token", "tokens_discard", "answer"]
    step = next(e for e in events if e["type"] == "step")
    assert step["rows"] == 1
    assert "LIMIT 500" in reader.queries[0]
    assert events[-1]["text"] == "There is 1 row."


def test_python_tool_runs_pandas(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_llm(
        monkeypatch,
        [
            json.dumps(
                {
                    "query": "SELECT 1 AS n FROM security_logs.assets",
                    "python": "result = f'total {df[\"n\"].sum()} assets'",
                }
            ),
            '{"answer": "done"}',
        ],
    )
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "sum", mode="analyze")
    steps = [e for e in events if e["type"] == "step"]
    assert [s["tool"] for s in steps] == ["run_query", "run_python"]
    assert "total 1 assets" in str(steps[-1].get("result", ""))


def test_python_tool_blocks_imports() -> None:
    out = chat_mod.run_python("import os\nresult = os.getcwd()", [{"a": 1}])
    assert "error" in out


def test_python_tool_chart_passthrough() -> None:
    code = (
        "chart = {'series': [{'type': 'bar', 'data': [1]}], "
        "'xAxis': {'type': 'category', 'data': ['a']}}"
    )
    out = chat_mod.run_python(code, [{"a": 1}])
    assert out["chart"]["series"][0]["data"] == [1]


def test_python_tool_chart_numpy_sanitized() -> None:
    """numpy scalars/arrays in a chart spec must become JSON-native types."""
    code = (
        "import numpy as np\n"
        "s = df['a'].sum()\n"
        "chart = {'series': [{'type': 'bar', 'data': [s]}], "
        "'xAxis': {'type': 'category', 'data': df.index.tolist()}}"
    ).replace("import numpy as np\n", "")
    out = chat_mod.run_python(code, [{"a": 1}, {"a": 2}])
    assert "chart" in out, out.get("error")
    json.dumps(out["chart"])  # must serialize without a default hook
    assert out["chart"]["series"][0]["data"] == [3]


def test_dangerous_sql_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_llm(
        monkeypatch,
        [json.dumps({"query": "DROP TABLE security_logs.assets"}), '{"answer": "cannot do that"}'],
    )
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "drop everything", mode="ask")
    steps = [e for e in events if e["type"] == "step"]
    assert steps[0]["error"].startswith("not_select")
    assert reader.queries == []


def test_draft_rule_saved_only_in_draft_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = "SELECT 1 AS triggered_value, 'low' AS severity FROM security_logs.assets"
    directive = json.dumps({"draft_rule": {"rationale": "r", "query": sql}})
    _patch_llm(monkeypatch, [directive])
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "draft a rule", mode="draft_rule")
    drafts = [e for e in events if e["type"] == "draft"]
    assert drafts and drafts[0]["saved"]
    assert any(t == "security_logs.rule_proposals" for t, _ in writer.inserts)

    # same directive in ask mode is ignored (falls through to a final answer)
    _patch_llm(monkeypatch, [directive])
    reader2, writer2 = _FakeReader(), _FakeWriter()
    events2 = _collect(reader2, writer2, "s1", "draft a rule", mode="ask")
    assert all(t == "security_logs.ui_audit" for t, _ in writer2.inserts)


def test_unknown_mode_rejected() -> None:
    events = _collect(_FakeReader(), _FakeWriter(), "s1", "hi", mode="shell")
    assert events[0]["type"] == "error"


def test_redact_drops_secret_lines() -> None:
    redacted = chat_mod._redact("ok line\nAuthorization: Bearer sk-abc\npassword=123")
    assert "Bearer" not in redacted
    assert "password" not in redacted
    assert "ok line" in redacted


def test_strip_thought_channels() -> None:
    raw = '<|channel>thought\nreasoning with {"answer": "junk"}\n<channel|>Real answer.'
    assert chat_mod._strip_thought(raw) == "Real answer."
    assert chat_mod._strip_thought("plain") == "plain"
    assert chat_mod._strip_thought("<|channel>thought\npartial") == ""


def test_parse_refs_filters_and_clamps() -> None:
    refs = chat_mod._parse_refs(
        [
            {"type": "trace", "id": "t-1", "label": "burst trace"},
            {"type": "rule", "id": "r-1"},
            {"type": "nonsense", "id": "x"},
            {"type": "range", "minutes": 999999, "label": "week"},
            {"type": "asset", "id": "  "},
            "junk",
        ]
    )
    assert [r["type"] for r in refs] == ["trace", "rule", "range"]
    assert refs[2]["minutes"] == 10080
    assert "id" not in refs[2]


def test_answer_directive_emits_refs(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps(
        {"answer": "see this trace", "refs": [{"type": "trace", "id": "t-9", "label": "t"}]}
    )
    _patch_llm(monkeypatch, [payload])
    reader, writer = _FakeReader(), _FakeWriter()
    events = _collect(reader, writer, "s1", "hi", mode="ask")
    ref_events = [e for e in events if e["type"] == "refs"]
    assert ref_events and ref_events[0]["refs"][0]["id"] == "t-9"
    assert events[-1]["type"] == "answer"
