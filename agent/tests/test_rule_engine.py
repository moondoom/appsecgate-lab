"""Rule-Engine tests: parsing the LLM JSON answer."""

import json
from typing import Any

import httpx
import pytest

from agent.config import settings
from agent.rule_engine import _call_llm, _extract_proposals

QUERY = "SELECT count() AS n FROM security_logs.assets WHERE asset_type = 'host'"


class TestExtractProposals:
    def test_valid_json(self) -> None:
        text = json.dumps(
            {"proposals": [{"rationale": "Shadow host", "query": QUERY}]},
            ensure_ascii=False,
        )
        result = _extract_proposals(text)
        assert len(result) == 1
        assert result[0]["query"] == QUERY
        assert result[0]["rationale"] == "Shadow host"

    def test_json_embedded_in_markdown(self) -> None:
        text = (
            "Here are the rules:\n```json\n"
            + json.dumps({"proposals": [{"rationale": "R", "query": QUERY}]})
            + "\n```\n"
        )
        assert len(_extract_proposals(text)) == 1

    def test_no_json(self) -> None:
        assert _extract_proposals("sorry, nothing found") == []

    def test_malformed_json(self) -> None:
        assert _extract_proposals("{not valid json}") == []

    def test_skips_items_without_query(self) -> None:
        text = json.dumps(
            {
                "proposals": [
                    {"rationale": "no query"},
                    {"query": QUERY, "rationale": "ok"},
                ]
            }
        )
        result = _extract_proposals(text)
        assert len(result) == 1
        assert result[0]["rationale"] == "ok"

    def test_non_list_proposals(self) -> None:
        assert _extract_proposals('{"proposals": "nope"}') == []


@pytest.mark.parametrize(
    ("model", "expected_think"),
    [("ollama/gemma4:q3-26b", False), ("external/model", None)],
)
def test_call_llm_controls_ollama_thinking(
    monkeypatch: pytest.MonkeyPatch, model: str, expected_think: bool | None
) -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"proposals": []}'}}]},
        )

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    def client_factory(timeout: float) -> httpx.Client:
        return original_client(timeout=timeout, transport=transport)

    monkeypatch.setattr("agent.rule_engine.httpx.Client", client_factory)
    monkeypatch.setattr(settings, "agent_model", model)
    monkeypatch.setattr(settings, "litellm_api_key", "test-only")
    monkeypatch.setattr(settings, "rule_engine_disable_thinking", True)
    assert _call_llm("test") == '{"proposals": []}'
    assert captured.get("think") == expected_think
