"""Tests for the experiment harness (scripts/experiment.py). No network."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT_PY = REPO_ROOT / "scripts" / "experiment.py"


def _load_experiment_module() -> Any:
    spec = importlib.util.spec_from_file_location("experiment", EXPERIMENT_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["experiment"] = module
    spec.loader.exec_module(module)
    return module


experiment = _load_experiment_module()


def make_record(exp_id: str = "20261205-120000-test-exp") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": exp_id,
        "name": "test exp",
        "kind": "replay",
        "created_at": "2026-12-05T12:00:00Z",
        "params": {
            "models": ["glm", "qwen"],
            "prompt_sha256": "ab" * 32,
            "repeat": 3,
        },
        "status": "done",
        "steps": [
            {
                "name": "simulate-batch:glm",
                "started_at": "2026-12-05T12:00:01Z",
                "ended_at": "2026-12-05T12:01:00Z",
                "status": "done",
                "detail": "summary=batch-1-summary.json",
            }
        ],
        "spend_rub": {"before": 100.0, "after": 104.5, "delta": 4.5},
        "artifacts": {"fixtures": [], "summaries": {"glm": "batch-1-summary.json"}},
        "results": {
            "by_model": {
                "glm": {
                    "overall": {
                        "runs": 6,
                        "acceptance": 1.0,
                        "duration_ms": {"mean": 1200, "p95": 2000},
                    },
                    "by_scenario": {
                        "real-run-1-full": {"verdict_matches": 3, "matches_expected": 3},
                        "real-run-1-p25": {"verdict_matches": 1, "matches_expected": 3},
                    },
                },
                "qwen": {
                    "overall": {
                        "runs": 6,
                        "acceptance": 0.8,
                        "duration_ms": {"mean": 900, "p95": 1500},
                    },
                    "by_scenario": {
                        "real-run-1-full": {"verdict_matches": 2, "matches_expected": 3},
                        "real-run-1-p25": {"verdict_matches": 0, "matches_expected": 3},
                    },
                },
            }
        },
    }


@pytest.fixture()
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exp_dir = tmp_path / "experiments"
    monkeypatch.setattr(experiment, "EXPERIMENTS_DIR", exp_dir)
    monkeypatch.setattr(experiment, "INDEX_FILE", exp_dir / "index.jsonl")
    return exp_dir


@pytest.mark.usefixtures("sandbox")
class TestRegistry:
    def test_record_roundtrip(self) -> None:
        record = make_record()
        experiment.save_record(record)
        loaded = experiment.load_record(record["id"])
        assert loaded == record

    def test_index_append_and_latest_status_wins(self) -> None:
        record = make_record()
        experiment.append_index(record)
        record["status"] = "failed"
        experiment.append_index(record)
        entries = experiment.load_index()
        assert len(entries) == 1
        assert entries[0]["status"] == "failed"

    def test_index_multiple_experiments_keep_order(self) -> None:
        first = make_record("20261205-120000-first")
        second = make_record("20261205-130000-second")
        experiment.append_index(first)
        experiment.append_index(second)
        assert [e["id"] for e in experiment.load_index()] == [first["id"], second["id"]]

    def test_empty_index(self) -> None:
        assert experiment.load_index() == []


class TestReport:
    def test_md_report_contains_matrix_and_spend(self) -> None:
        md = experiment.render_report_md(make_record())
        assert "# Experiment 20261205-120000-test-exp" in md
        assert "kind: replay" in md
        assert "spend: 4.5 RUB" in md
        assert "prompt sha256: abababababab" in md
        assert "| scenario | glm | qwen |" in md
        assert "| real-run-1-full | 3/3 | 2/3 |" in md
        assert "| real-run-1-p25 | 1/3 | 0/3 |" in md
        assert "| glm | 6 | 1.0 | 2000 |" in md

    def test_md_report_marks_failed_steps(self) -> None:
        record = make_record()
        record["status"] = "failed"
        record["steps"].append(
            {
                "name": "export-fixtures",
                "started_at": "2026-12-05T12:02:00Z",
                "ended_at": "2026-12-05T12:02:10Z",
                "status": "failed",
                "detail": "boom",
            }
        )
        md = experiment.render_report_md(record)
        assert "## Failed steps" in md
        assert "export-fixtures: boom" in md


class TestCliParsing:
    def test_attack_run_defaults(self) -> None:
        args = experiment.build_parser().parse_args(["attack-run", "--name", "n"])
        assert args.timeout == 1500
        assert args.slices == [0.25, 1.0]
        assert args.goal is None

    def test_attack_run_slices_parsing(self) -> None:
        args = experiment.build_parser().parse_args(
            ["attack-run", "--name", "n", "--slices", "0.1,0.5,1.0", "--timeout", "60"]
        )
        assert args.slices == [0.1, 0.5, 1.0]
        assert args.timeout == 60

    def test_replay_models_parsing(self) -> None:
        args = experiment.build_parser().parse_args(
            ["replay", "--name", "n", "--scenarios", "d", "--models", "a, b", "--repeat", "5"]
        )
        assert args.models == ["a", "b"]
        assert args.repeat == 5

    def test_report_defaults(self) -> None:
        args = experiment.build_parser().parse_args(["report"])
        assert args.last == 1
        assert args.format == "md"


class TestHelpers:
    def test_parse_spend(self) -> None:
        stdout = "== spend before: 100.0 RUB\n== spend after: 104.5 RUB (delta: 4.5 RUB)\n"
        assert experiment.parse_spend(stdout) == {
            "before": 100.0,
            "after": 104.5,
            "delta": 4.5,
        }

    def test_parse_spend_missing(self) -> None:
        assert experiment.parse_spend("nothing here") is None

    def test_parse_fixture_paths(self) -> None:
        stdout = "wrote /tmp/a.json (10 events, any_of=3)\nwrote /tmp/b.json (5 events, any_of=2)\n"
        assert experiment.parse_fixture_paths(stdout) == ["/tmp/a.json", "/tmp/b.json"]

    def test_slug_and_model_sanitize(self) -> None:
        assert experiment.sanitize_model("glm-4.6:cloud") == "glm-4-6-cloud"
        assert experiment.new_exp_id("My Exp!").endswith("-my-exp")


class TestFailurePath:
    def test_replay_records_failed_status(
        self, sandbox: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            experiment,
            "load_secrets",
            lambda: {"detector_env": {"LITELLM_API_KEY": "k"}},
        )

        def fake_run_cmd(
            cmd: list[str],
            env: dict[str, str] | None = None,  # noqa: ARG001
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 2, "", "make: boom")

        monkeypatch.setattr(experiment, "run_cmd", fake_run_cmd)
        args = experiment.build_parser().parse_args(
            ["replay", "--name", "will-fail", "--scenarios", "d", "--models", "m1,m2"]
        )
        rc = experiment.cmd_replay(args)
        assert rc == 1

        entries = experiment.load_index()
        assert len(entries) == 1
        assert entries[0]["status"] == "failed"
        record = experiment.load_record(entries[0]["id"])
        assert record["status"] == "failed"
        failed = [s for s in record["steps"] if s["status"] == "failed"]
        assert len(failed) == 1
        assert failed[0]["name"] == "simulate-batch:m1"
        assert "boom" in failed[0]["detail"]
        # partial artifacts stay on disk
        assert (sandbox / record["id"] / "replay-m1").is_dir()

    def test_attack_run_records_failed_status(
        self, sandbox: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            experiment,
            "load_secrets",
            lambda: {
                "artex_admin_pass": "p",
                "detector_env": {"AGENT_READER_PASS": "r"},
            },
        )

        def fake_run_cmd(
            cmd: list[str],
            env: dict[str, str] | None = None,  # noqa: ARG001
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 3, "", "ssh: boom")

        monkeypatch.setattr(experiment, "run_cmd", fake_run_cmd)
        args = experiment.build_parser().parse_args(["attack-run", "--name", "will-fail"])
        rc = experiment.cmd_attack_run(args)
        assert rc == 1
        entries = experiment.load_index()
        assert entries[0]["status"] == "failed"
        record = experiment.load_record(entries[0]["id"])
        assert record["steps"][0]["status"] == "failed"
        assert record["spend_rub"] is None
        assert (sandbox / record["id"] / "experiment.json").is_file()
