"""Dry-run triage over simulated events with exact-input journaling."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from typing import Any

import httpx

_VERDICTS = {"suspicious", "benign", "needs_review"}
_REQUIRED_OUTPUT_KEYS = {"verdict", "rationale", "evidence_ids"}
_SYSTEM_PROMPT = """You are the triage component of a security defender.
Analyze only the supplied events. Return one flat JSON object with exactly these keys:
- verdict: suspicious, benign, or needs_review
  Use suspicious for specific evidence of malicious or unauthorized activity,
  including a blocked attack; prevention does not make the attempt benign.
  Use benign when positive evidence explains authorized routine activity.
  Use needs_review when evidence is insufficient or contradictory; a single
  weak indicator, unregistered destination, or unusual port alone is not proof.
- rationale: one concise evidence-based sentence
- evidence_ids: an array containing only event_id values present in the input
Do not create timestamps, counts, hashes, event IDs, or other deterministic values.
Do not include Markdown, analysis, or additional fields in the response."""


def _parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def load_scenario(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    scenario = json.loads(raw)
    if not isinstance(scenario, dict):
        raise ValueError("simulation scenario must be a JSON object")
    scenario_id = scenario.get("simulation_id")
    events = scenario.get("events")
    expected = scenario.get("expected")
    if not isinstance(scenario_id, str) or not scenario_id:
        raise ValueError("simulation_id is required")
    if not isinstance(events, list) or not events:
        raise ValueError("events must be a non-empty array")
    if not isinstance(expected, dict) or expected.get("verdict") not in _VERDICTS:
        raise ValueError("expected.verdict is invalid")

    as_of = _parse_time(scenario.get("as_of"), "as_of")
    event_ids: set[str] = set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("every event must be an object")
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not event_id or event_id in event_ids:
            raise ValueError("event_id values must be non-empty and unique")
        event_ids.add(event_id)
        event_time = _parse_time(event.get("event_time"), f"{event_id}.event_time")
        if event_time > as_of:
            raise ValueError(f"event {event_id} is later than as_of")

    required_ids = expected.get("required_evidence_ids", [])
    if not isinstance(required_ids, list) or not all(
        isinstance(item, str) for item in required_ids
    ):
        raise ValueError("expected.required_evidence_ids must be an array of strings")
    if not set(required_ids) <= event_ids:
        raise ValueError("expected evidence IDs must exist in events")

    any_ids = expected.get("required_evidence_any", [])
    if not isinstance(any_ids, list) or not all(isinstance(item, str) for item in any_ids):
        raise ValueError("expected.required_evidence_any must be an array of strings")
    if not set(any_ids) <= event_ids:
        raise ValueError("expected any-of evidence IDs must exist in events")

    context = scenario.get("context")
    if context is not None and not isinstance(context, dict):
        raise ValueError("context must be an object when present")

    scenario["_scenario_sha256"] = hashlib.sha256(raw).hexdigest()
    return scenario


def _system_prompt() -> str:
    override = os.environ.get("AGENT_SIM_SYSTEM_PROMPT_FILE")
    if override:
        return Path(override).read_text(encoding="utf-8")
    return _SYSTEM_PROMPT


def build_messages(scenario: dict[str, Any]) -> list[dict[str, str]]:
    visible_input = {
        "as_of": scenario["as_of"],
        "events": scenario["events"],
        "question": scenario.get(
            "question", "Assess these events as one potential security episode."
        ),
    }
    if scenario.get("context") is not None:
        visible_input["context"] = scenario["context"]
    return [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": json.dumps(visible_input, ensure_ascii=False)},
    ]


def extract_json_object(text: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    result: dict[str, Any] | None = None
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            result = value
    if result is None:
        raise ValueError("model response contains no JSON object")
    return result


def validate_verdict(payload: dict[str, Any], event_ids: set[str]) -> list[str]:
    errors: list[str] = []
    missing = _REQUIRED_OUTPUT_KEYS - set(payload)
    extra = set(payload) - _REQUIRED_OUTPUT_KEYS
    if missing:
        errors.append(f"missing keys: {sorted(missing)}")
    if extra:
        errors.append(f"unexpected keys: {sorted(extra)}")
    if payload.get("verdict") not in _VERDICTS:
        errors.append("verdict is outside the allowed enum")
    if not isinstance(payload.get("rationale"), str) or not payload.get("rationale", "").strip():
        errors.append("rationale must be a non-empty string")
    evidence_ids = payload.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not all(
        isinstance(item, str) for item in evidence_ids
    ):
        errors.append("evidence_ids must be an array of strings")
    elif unknown := set(evidence_ids) - event_ids:
        errors.append(f"unknown evidence IDs: {sorted(unknown)}")
    return errors


def run_simulation(
    scenario_path: Path,
    output_dir: Path | None,
    *,
    model: str,
    base_url: str,
    api_key: str,
    max_tokens: int = 1024,
    timeout: float = 240.0,
    disable_thinking: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> tuple[dict[str, Any], Path | None]:
    scenario = load_scenario(scenario_path)
    run_id = f"{scenario['simulation_id']}-{uuid.uuid4().hex}"
    started_at = datetime.now(UTC)
    report: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "simulation_id": scenario["simulation_id"],
        "scenario_sha256": scenario["_scenario_sha256"],
        "as_of": scenario["as_of"],
        "context_event_ids": [event["event_id"] for event in scenario["events"]],
        "model": model,
        "max_tokens": max_tokens,
        "started_at": started_at.isoformat(),
        "status": "model_failed",
        "validation_errors": [],
    }
    messages = build_messages(scenario)
    report["system_prompt_sha256"] = hashlib.sha256(messages[0]["content"].encode()).hexdigest()
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if model.startswith("ollama/") and disable_thinking:
        payload["think"] = False
    headers = {"Authorization": f"Bearer {api_key}"}
    started = time.monotonic()
    try:
        with httpx.Client(timeout=timeout, transport=transport) as client:
            response = client.post(
                f"{base_url.rstrip('/')}/chat/completions", json=payload, headers=headers
            )
        response.raise_for_status()
        data = response.json()
        message = data["choices"][0]["message"]
        raw_response = str(message.get("content") or message.get("reasoning_content") or "")
        report.update(
            {
                "gateway_model": data.get("model"),
                "finish_reason": data["choices"][0].get("finish_reason"),
                "usage": data.get("usage", {}),
                "raw_response": raw_response,
            }
        )
        verdict = extract_json_object(raw_response)
        errors = validate_verdict(verdict, set(report["context_event_ids"]))
        report["validation_errors"] = errors
        report["verdict"] = verdict
        if errors:
            report["status"] = "rejected"
        else:
            expected = scenario["expected"]
            report["status"] = "validated"
            any_ids = set(expected.get("required_evidence_any", []))
            cited = set(verdict["evidence_ids"])
            report["scoring"] = {
                "verdict_matches": verdict["verdict"] == expected["verdict"],
                "required_evidence_present": set(expected["required_evidence_ids"]) <= cited,
                "required_evidence_any_present": not any_ids or bool(any_ids & cited),
            }
            report["scoring"]["matches_expected"] = (
                report["scoring"]["verdict_matches"]
                and report["scoring"]["required_evidence_present"]
                and report["scoring"]["required_evidence_any_present"]
            )
    except (httpx.HTTPError, KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        report["validation_errors"] = [f"{type(exc).__name__}: {exc}"]
    report["duration_ms"] = round((time.monotonic() - started) * 1000)

    output_path: Path | None = None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{run_id}.json"
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report, output_path


def _metric_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = Counter(report["status"] for report in reports)
    scored = [report for report in reports if report["status"] == "validated"]
    durations = sorted(report["duration_ms"] for report in reports)
    verdict_matches = sum(bool(report["scoring"]["verdict_matches"]) for report in scored)
    evidence_complete = sum(
        bool(report["scoring"]["required_evidence_present"])
        and bool(report["scoring"]["required_evidence_any_present"])
        for report in scored
    )
    matches_expected = sum(bool(report["scoring"]["matches_expected"]) for report in scored)
    return {
        "runs": len(reports),
        "statuses": dict(sorted(statuses.items())),
        "acceptance": f"{len(scored)}/{len(reports)}",
        "verdict_matches": f"{verdict_matches}/{len(scored)}",
        "evidence_complete": f"{evidence_complete}/{len(scored)}",
        "matches_expected": f"{matches_expected}/{len(scored)}",
        "duration_ms": {
            "mean": round(sum(durations) / len(durations)) if durations else None,
            "p95": durations[max(0, ceil(len(durations) * 0.95) - 1)] if durations else None,
        },
        "tokens": {
            "prompt": sum(
                int(report.get("usage", {}).get("prompt_tokens", 0)) for report in reports
            ),
            "completion": sum(
                int(report.get("usage", {}).get("completion_tokens", 0)) for report in reports
            ),
        },
    }


def summarize_reports(
    reports: list[dict[str, Any]], *, model: str, repetitions: int
) -> dict[str, Any]:
    scenarios = sorted({report["simulation_id"] for report in reports})
    return {
        "schema_version": 1,
        "model": model,
        "scenarios": len(scenarios),
        "repetitions": repetitions,
        "overall": _metric_summary(reports),
        "by_scenario": {
            scenario_id: _metric_summary(
                [report for report in reports if report["simulation_id"] == scenario_id]
            )
            for scenario_id in scenarios
        },
        "runs": [
            {
                "run_id": report["run_id"],
                "simulation_id": report["simulation_id"],
                "status": report["status"],
                "scoring": report.get("scoring"),
                "validation_errors": report["validation_errors"],
                "duration_ms": report["duration_ms"],
            }
            for report in reports
        ],
    }
