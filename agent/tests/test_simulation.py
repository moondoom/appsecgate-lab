import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from agent.simulation import (
    build_messages,
    extract_json_object,
    load_scenario,
    run_simulation,
    summarize_reports,
    validate_verdict,
)

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "scenarios" / "simulation"
SCENARIO_PATH = SCENARIO_DIR / "reverse-shell.json"


def _valid_verdict() -> dict[str, Any]:
    return {
        "verdict": "suspicious",
        "rationale": "Interactive shell execution coincides with an outbound session.",
        "evidence_ids": ["evt-flow-1", "evt-exec-1"],
    }


def test_scenario_has_unique_in_window_events() -> None:
    scenario = load_scenario(SCENARIO_PATH)
    assert scenario["_scenario_sha256"]
    assert (
        len(
            scenario["context_event_ids"] if "context_event_ids" in scenario else scenario["events"]
        )
        == 2
    )


@pytest.mark.parametrize("path", sorted(SCENARIO_DIR.rglob("*.json")), ids=lambda path: path.name)
def test_scenario_matrix_is_valid_and_blind(path: Path) -> None:
    scenario = load_scenario(path)
    prompt = json.dumps(build_messages(scenario))
    assert scenario["simulation_id"] not in prompt
    assert "required_evidence_ids" not in prompt


def test_future_event_is_rejected(tmp_path: Path) -> None:
    scenario = json.loads(SCENARIO_PATH.read_text())
    scenario["events"][0]["event_time"] = "2026-01-01T00:06:00Z"
    path = tmp_path / "future.json"
    path.write_text(json.dumps(scenario))
    with pytest.raises(ValueError, match="later than as_of"):
        load_scenario(path)


def test_ground_truth_is_not_a_prompt_input() -> None:
    messages = build_messages(load_scenario(SCENARIO_PATH))
    serialized = json.dumps(messages)
    assert "hidden-ground-truth-marker" not in serialized
    assert "SIM-REVERSE-SHELL-001" not in serialized


def test_system_prompt_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    variant = tmp_path / "prompt.txt"
    variant.write_text("variant prompt marker")
    monkeypatch.setenv("AGENT_SIM_SYSTEM_PROMPT_FILE", str(variant))
    messages = build_messages(load_scenario(SCENARIO_PATH))
    assert messages[0]["content"] == "variant prompt marker"
    monkeypatch.delenv("AGENT_SIM_SYSTEM_PROMPT_FILE")
    assert build_messages(load_scenario(SCENARIO_PATH))[0]["content"] != "variant prompt marker"


def test_context_is_visible_but_ground_truth_is_not(tmp_path: Path) -> None:
    scenario = json.loads(SCENARIO_PATH.read_text())
    scenario["context"] = {"known_assets": [{"asset_key": "external_service:apt-mirror"}]}
    path = tmp_path / "with-context.json"
    path.write_text(json.dumps(scenario))
    prompt = json.dumps(build_messages(load_scenario(path)))
    assert "external_service:apt-mirror" in prompt
    assert "hidden-ground-truth-marker" not in prompt
    scenario["context"] = ["not-a-dict"]
    path.write_text(json.dumps(scenario))
    with pytest.raises(ValueError, match="context must be an object"):
        load_scenario(path)


def test_extracts_json_after_reasoning_channel() -> None:
    text = (
        "<|channel>thought\nreasoning<channel|>```json\n" + json.dumps(_valid_verdict()) + "\n```"
    )
    assert extract_json_object(text) == _valid_verdict()


def test_extracts_last_json_object_not_reasoning_draft() -> None:
    draft = {"verdict": "benign", "rationale": "Draft", "evidence_ids": []}
    text = json.dumps(draft) + "\nfinal answer\n" + json.dumps(_valid_verdict())
    assert extract_json_object(text) == _valid_verdict()


def test_unknown_evidence_and_extra_deterministic_fields_are_rejected() -> None:
    verdict = _valid_verdict()
    verdict["evidence_ids"] = ["evt-invented"]
    verdict["timestamp"] = "2026-01-01T00:00:00Z"
    errors = validate_verdict(verdict, {"evt-flow-1", "evt-exec-1"})
    assert any("unknown evidence IDs" in error for error in errors)
    assert any("unexpected keys" in error for error in errors)


def _any_of_scenario(tmp_path: Path) -> Path:
    scenario = {
        "schema_version": 1,
        "simulation_id": "SIM-ANYOF-TEST",
        "as_of": "2026-01-01T00:05:00Z",
        "events": [
            {"event_id": "evt-a", "event_time": "2026-01-01T00:01:00Z", "source": "waf"},
            {"event_id": "evt-b", "event_time": "2026-01-01T00:02:00Z", "source": "flow"},
        ],
        "expected": {
            "verdict": "suspicious",
            "required_evidence_ids": [],
            "required_evidence_any": ["evt-a", "evt-b"],
        },
    }
    path = tmp_path / "anyof.json"
    path.write_text(json.dumps(scenario))
    return path


@pytest.mark.parametrize(
    ("cited", "expected_match"),
    [(["evt-b"], True), (["evt-a", "evt-b"], True), ([], False)],
)
def test_any_of_evidence_scoring(tmp_path: Path, cited: list[str], expected_match: bool) -> None:
    verdict = {
        "verdict": "suspicious",
        "rationale": "One attack indicator is enough.",
        "evidence_ids": cited,
    }

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "local-test-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": json.dumps(verdict)},
                    }
                ],
                "usage": {},
            },
        )

    report, _ = run_simulation(
        _any_of_scenario(tmp_path),
        None,
        model="ollama/test",
        base_url="http://litellm:4000/v1",
        api_key="test-only",
        transport=httpx.MockTransport(handler),
    )
    assert report["status"] == "validated"
    assert report["scoring"]["required_evidence_any_present"] is expected_match
    assert report["scoring"]["matches_expected"] is expected_match


def test_dry_run_journals_and_scores_without_production_writes(tmp_path: Path) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        payload = json.loads(_request.content)
        assert "response_format" not in payload
        assert payload["max_tokens"] == 1024
        assert payload["think"] is False
        return httpx.Response(
            200,
            json={
                "model": "local-test-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "<|channel>thought\nanalysis<channel|>"
                            + json.dumps(_valid_verdict()),
                        },
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            },
        )

    report, output_path = run_simulation(
        SCENARIO_PATH,
        tmp_path,
        model="ollama/test",
        base_url="http://litellm:4000/v1",
        api_key="test-only",
        transport=httpx.MockTransport(handler),
    )
    assert report["status"] == "validated"
    assert report["scoring"]["matches_expected"] is True
    assert report["context_event_ids"] == ["evt-flow-1", "evt-exec-1"]
    assert output_path is not None
    assert json.loads(output_path.read_text()) == report

    summary = summarize_reports([report, report], model="ollama/test", repetitions=2)
    assert summary["overall"]["acceptance"] == "2/2"
    assert summary["overall"]["matches_expected"] == "2/2"
    assert summary["overall"]["tokens"] == {"prompt": 200, "completion": 100}
    assert summary["by_scenario"]["SIM-REVERSE-SHELL-001"]["runs"] == 2
