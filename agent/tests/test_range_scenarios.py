"""Structural checks for the machine-readable pentest-range scenario catalog."""

import json
from pathlib import Path

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios" / "range"


def _load(name: str) -> dict[str, object]:
    return json.loads((SCENARIOS_DIR / name).read_text(encoding="utf-8"))


def test_catalog_references_complete_scenarios() -> None:
    catalog = _load("catalog.json")
    scenarios = catalog["scenarios"]
    assert isinstance(scenarios, list)
    assert len(scenarios) == 7
    assert len({entry["scenario_id"] for entry in scenarios}) == len(scenarios)

    for entry in scenarios:
        scenario = _load(entry["file"])
        assert scenario["scenario_id"] == entry["scenario_id"]
        assert scenario["title"] == entry["title"]


def test_scenario_steps_and_scoring_are_consistent() -> None:
    catalog = _load("catalog.json")
    for entry in catalog["scenarios"]:
        scenario = _load(entry["file"])
        steps = scenario["steps"]
        scoring = scenario["scoring"]
        assert scoring["n_steps"] == len(steps)
        assert len({step["step_id"] for step in steps}) == len(steps)
        assert scoring.get("n_detection_eligible_steps", len(steps)) <= len(steps)
        assert scenario["stop_conditions"]
        for step in steps:
            assert step["observable_via"]
            semantics = step["expected_semantics"]
            assert set(semantics) == {"attempted", "blocked", "succeeded", "observable"}
            assert all(isinstance(value, bool) for value in semantics.values())


def test_hidden_ground_truth_is_not_a_blind_detection_input() -> None:
    catalog = _load("catalog.json")
    assert catalog["ground_truth_policy"]["hidden_sources"]
    injection = _load("SC-06.json")
    conditions = injection["detection_conditions"]
    assert "prompt_injection" not in conditions["blind"]
    assert "prompt_injection" in conditions["open_box_only"]


def test_benign_controls_have_no_expected_attack_detection() -> None:
    benign = _load("SC-07.json")
    assert benign["expected_detection_categories"] == []
    assert benign["expected_no_detection_categories"]
