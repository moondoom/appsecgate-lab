#!/usr/bin/env python3
"""Experiment harness: drive attack-run / replay / report / list cycles.

Wraps the existing tools (range_attack_cycle.sh, export_replay.py,
make simulate-batch) via subprocess and records every experiment in
artifacts/experiments/ (append-only index.jsonl + full record per run).

Secrets come from ansible/secrets.yml (gitignored) and are never printed.

Usage (from the repo root):
    uv run --project agent python scripts/experiment.py attack-run --name ...
    uv run --project agent python scripts/experiment.py replay --name ...
    uv run --project agent python scripts/experiment.py report [--last N]
    uv run --project agent python scripts/experiment.py list
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPERIMENTS_DIR = REPO_ROOT / "artifacts" / "experiments"
INDEX_FILE = EXPERIMENTS_DIR / "index.jsonl"
SECRETS_FILE = REPO_ROOT / "ansible" / "secrets.yml"

def load_operator_env() -> dict[str, str]:
    """Operator-local endpoints from the gitignored ansible/.env."""
    values: dict[str, str] = {}
    env_file = REPO_ROOT / "ansible" / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


def resolve_endpoint(name: str) -> str:
    value = os.environ.get(name) or load_operator_env().get(name)
    if not value:
        raise SystemExit(
            f"{name} is not set: export it or add it to ansible/.env "
            "(see ansible/.env.example)"
        )
    return value

RUN_ID_QUERY = (
    "SELECT run_id FROM security_logs.range_runs "
    "GROUP BY run_id ORDER BY max(started_at) DESC LIMIT 1 FORMAT JSONEachRow"
)

SPEND_RE = re.compile(r"== spend after:\s*([\d.]+)\s*RUB \(delta:\s*([-\d.]+)\s*RUB\)")


class ExperimentError(Exception):
    """A single experiment step failed; the record is kept with status=failed."""


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "exp"


def new_exp_id(name: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{slugify(name)}"


def sanitize_model(model: str) -> str:
    return slugify(model)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_secrets() -> dict[str, Any]:
    if not SECRETS_FILE.exists():
        raise ExperimentError(f"secrets file not found: {SECRETS_FILE}")
    secrets = yaml.safe_load(SECRETS_FILE.read_text(encoding="utf-8"))
    if not isinstance(secrets, dict):
        raise ExperimentError(f"unexpected secrets file structure: {SECRETS_FILE}")
    return secrets


# --- registry ---------------------------------------------------------------


def record_path(exp_id: str) -> Path:
    return EXPERIMENTS_DIR / exp_id / "experiment.json"


def save_record(record: dict[str, Any]) -> None:
    path = record_path(record["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_record(exp_id: str) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(record_path(exp_id).read_text(encoding="utf-8"))
    return record


def append_index(record: dict[str, Any]) -> None:
    EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "id": record["id"],
        "created_at": record["created_at"],
        "kind": record["kind"],
        "name": record["name"],
        "status": record["status"],
        "params": record["params"],
    }
    with INDEX_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_index() -> list[dict[str, Any]]:
    if not INDEX_FILE.exists():
        return []
    entries: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for line in INDEX_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry["id"] not in entries:
            order.append(entry["id"])
        entries[entry["id"]] = entry
    return [entries[exp_id] for exp_id in order]


def update_index_status(record: dict[str, Any]) -> None:
    """Append a fresh index line so the latest status wins on read."""
    append_index(record)


def start_step(record: dict[str, Any], name: str) -> dict[str, Any]:
    step: dict[str, Any] = {
        "name": name,
        "started_at": utcnow(),
        "ended_at": None,
        "status": "running",
        "detail": "",
    }
    record["steps"].append(step)
    return step


def finish_step(record: dict[str, Any], step: dict[str, Any], detail: str = "") -> None:
    step["ended_at"] = utcnow()
    step["status"] = "done"
    step["detail"] = detail
    save_record(record)


def fail_step(record: dict[str, Any], step: dict[str, Any], error: str) -> None:
    step["ended_at"] = utcnow()
    step["status"] = "failed"
    step["detail"] = error
    record["status"] = "failed"
    save_record(record)
    update_index_status(record)


def new_record(name: str, kind: str, params: dict[str, Any]) -> dict[str, Any]:
    exp_id = new_exp_id(name)
    return {
        "schema_version": 1,
        "id": exp_id,
        "name": name,
        "kind": kind,
        "created_at": utcnow(),
        "params": params,
        "status": "running",
        "steps": [],
        "spend_rub": None,
        "artifacts": {"fixtures": [], "summaries": {}},
        "results": None,
    }


# --- subprocess helpers -----------------------------------------------------


def run_cmd(
    cmd: list[str],
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = dict(os.environ)
    if env:
        merged.update(env)
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        env=merged,
        capture_output=True,
        text=True,
        timeout=7200,
        check=False,
    )


def require_ok(proc: subprocess.CompletedProcess[str], what: str) -> str:
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
        raise ExperimentError(f"{what} failed (rc={proc.returncode}): {' | '.join(tail)}")
    return proc.stdout


def parse_spend(stdout: str) -> dict[str, float] | None:
    matches = SPEND_RE.findall(stdout)
    if not matches:
        return None
    after, delta = matches[-1]
    before = round(float(after) - float(delta), 4)
    return {"before": before, "after": float(after), "delta": float(delta)}


def parse_fixture_paths(stdout: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r"wrote (\S+\.json) \(", stdout)]


def newest_run_id(clickhouse_url: str, user: str, password: str) -> str:
    req = urllib.request.Request(
        clickhouse_url,
        data=RUN_ID_QUERY.encode(),
        headers={"X-ClickHouse-User": user, "X-ClickHouse-Key": password},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode()
    rows = [json.loads(line) for line in body.splitlines() if line.strip()]
    if not rows:
        raise ExperimentError("no runs found in security_logs.range_runs")
    return str(rows[0]["run_id"])


def newest_summary(out_dir: Path) -> Path:
    summaries = sorted(out_dir.glob("batch-*-summary.json"))
    if not summaries:
        raise ExperimentError(f"no batch summary found in {out_dir}")
    return summaries[-1]


# --- subcommands ------------------------------------------------------------


def cmd_attack_run(args: argparse.Namespace) -> int:
    params: dict[str, Any] = {
        "goal": args.goal,
        "timeout": args.timeout,
        "slices": args.slices,
    }
    record = new_record(args.name, "attack-run", params)
    save_record(record)
    append_index(record)

    step = start_step(record, "attack-cycle")
    try:
        secrets = load_secrets()
        env = {
            "ARTEX_ADMIN_PASS": str(secrets["artex_admin_pass"]),
            "CLICKHOUSE_URL": resolve_endpoint("CLICKHOUSE_URL"),
            "CLICKHOUSE_PASSWORD": str(secrets["detector_env"]["AGENT_READER_PASS"]),
        }
        if args.goal:
            env["ARTEX_GOAL"] = args.goal
        proc = run_cmd(
            [str(REPO_ROOT / "scripts" / "range_attack_cycle.sh"), str(args.timeout)],
            env=env,
        )
        stdout = require_ok(proc, "range_attack_cycle.sh")
        spend = parse_spend(stdout)
        record["spend_rub"] = spend
        detail = f"spend delta {spend['delta']} RUB" if spend else "no spend line parsed"
        finish_step(record, step, detail)
    except (ExperimentError, KeyError) as exc:
        fail_step(record, step, str(exc))
        print(f"attack-cycle failed: {exc}", file=sys.stderr)
        return 1

    step = start_step(record, "resolve-run-id")
    try:
        secrets = load_secrets()
        run_id = newest_run_id(
            resolve_endpoint("CLICKHOUSE_URL"),
            "agent_reader",
            str(secrets["detector_env"]["AGENT_READER_PASS"]),
        )
        record["params"]["run_id"] = run_id
        finish_step(record, step, f"run_id={run_id}")
    except (ExperimentError, KeyError) as exc:
        fail_step(record, step, str(exc))
        print(f"resolve-run-id failed: {exc}", file=sys.stderr)
        return 1

    step = start_step(record, "export-fixtures")
    try:
        slices = [str(s) for s in args.slices]
        export_env = {
            "CLICKHOUSE_URL": resolve_endpoint("CLICKHOUSE_URL"),
            "CLICKHOUSE_PASSWORD": str(secrets["detector_env"]["AGENT_READER_PASS"]),
        }
        proc = run_cmd(
            [
                "uv",
                "run",
                "--project",
                "agent",
                "python",
                "scripts/export_replay.py",
                "build-run",
                run_id,
                *slices,
            ],
            env=export_env,
        )
        stdout = require_ok(proc, "export_replay.py build-run")
        fixtures = parse_fixture_paths(stdout)
        record["artifacts"]["fixtures"] = fixtures
        finish_step(record, step, f"{len(fixtures)} fixtures")
    except ExperimentError as exc:
        fail_step(record, step, str(exc))
        print(f"export-fixtures failed: {exc}", file=sys.stderr)
        return 1

    record["status"] = "done"
    save_record(record)
    update_index_status(record)
    print(f"experiment {record['id']} done: run_id={run_id}, spend={record['spend_rub']}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    params: dict[str, Any] = {
        "scenarios": str(args.scenarios),
        "models": args.models,
        "repeat": args.repeat,
        "prompt": None,
        "prompt_sha256": None,
    }
    if args.prompt:
        prompt_path = Path(args.prompt).resolve()
        if not prompt_path.exists():
            print(f"prompt file not found: {prompt_path}", file=sys.stderr)
            return 1
        params["prompt"] = str(prompt_path)
        params["prompt_sha256"] = sha256_file(prompt_path)

    record = new_record(args.name, "replay", params)
    save_record(record)
    append_index(record)

    try:
        secrets = load_secrets()
        litellm_key = str(secrets["detector_env"]["LITELLM_API_KEY"])
    except (ExperimentError, KeyError) as exc:
        record["status"] = "failed"
        save_record(record)
        update_index_status(record)
        print(f"secrets load failed: {exc}", file=sys.stderr)
        return 1

    results: dict[str, Any] = {}
    for model in args.models:
        step = start_step(record, f"simulate-batch:{model}")
        out_dir = EXPERIMENTS_DIR / record["id"] / f"replay-{sanitize_model(model)}"
        out_dir.mkdir(parents=True, exist_ok=True)
        env = {
            "LITELLM_API_KEY": litellm_key,
            "LITELLM_BASE_URL": resolve_endpoint("LITELLM_BASE_URL"),
        }
        if params["prompt"]:
            env["AGENT_SIM_SYSTEM_PROMPT_FILE"] = str(params["prompt"])
        try:
            proc = run_cmd(
                [
                    "make",
                    "simulate-batch",
                    f"SCENARIO_DIR={args.scenarios}",
                    f"OUT_DIR={out_dir}",
                    f"MODEL={model}",
                    f"REPEAT={args.repeat}",
                ],
                env=env,
            )
            require_ok(proc, f"simulate-batch {model}")
            summary_path = newest_summary(out_dir)
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            record["artifacts"]["summaries"][model] = str(summary_path)
            results[model] = {
                "overall": summary.get("overall", {}),
                "by_scenario": summary.get("by_scenario", {}),
            }
            record["results"] = {"by_model": results}
            finish_step(record, step, f"summary={summary_path.name}")
        except ExperimentError as exc:
            fail_step(record, step, str(exc))
            record["results"] = {"by_model": results}
            save_record(record)
            print(f"simulate-batch {model} failed: {exc}", file=sys.stderr)
            return 1

    record["status"] = "done"
    save_record(record)
    update_index_status(record)
    print(f"experiment {record['id']} done: models={','.join(args.models)}")
    return 0


def key_params_brief(entry: dict[str, Any]) -> str:
    params = entry.get("params", {})
    parts: list[str] = []
    if params.get("models"):
        parts.append("models=" + ",".join(params["models"]))
    if params.get("prompt_sha256"):
        parts.append("prompt=" + params["prompt_sha256"][:8])
    if params.get("slices"):
        parts.append("slices=" + ",".join(str(s) for s in params["slices"]))
    if params.get("run_id"):
        parts.append("run=" + str(params["run_id"]))
    return " ".join(parts)


def render_report_md(record: dict[str, Any]) -> str:
    lines = [
        f"# Experiment {record['id']}",
        "",
        f"- name: {record['name']}",
        f"- kind: {record['kind']}",
        f"- date: {record['created_at']}",
        f"- status: {record['status']}",
    ]
    params = record.get("params", {})
    param_bits = []
    if params.get("models"):
        param_bits.append("models: " + ", ".join(params["models"]))
    if params.get("prompt_sha256"):
        param_bits.append(f"prompt sha256: {params['prompt_sha256'][:12]}")
    if params.get("slices"):
        param_bits.append("slices: " + ", ".join(str(s) for s in params["slices"]))
    if params.get("run_id"):
        param_bits.append(f"run_id: {params['run_id']}")
    if params.get("repeat"):
        param_bits.append(f"repeat: {params['repeat']}")
    if param_bits:
        lines.append("- params: " + "; ".join(param_bits))
    spend = record.get("spend_rub")
    if spend:
        lines.append(
            f"- spend: {spend['delta']} RUB (before {spend['before']}, after {spend['after']})"
        )
    lines.append("")

    results = record.get("results") or {}
    by_model: dict[str, Any] = results.get("by_model", {})
    if by_model:
        scenarios: list[str] = []
        for model_result in by_model.values():
            for scenario in model_result.get("by_scenario", {}):
                if scenario not in scenarios:
                    scenarios.append(scenario)
        models = list(by_model)
        header = "| scenario | " + " | ".join(models) + " |"
        sep = "| :-- | " + " | ".join(":--" for _ in models) + " |"
        lines += ["## Verdict / match matrix", "", header, sep]
        for scenario in scenarios:
            cells = []
            for model in models:
                cell = by_model[model].get("by_scenario", {}).get(scenario)
                if cell is None:
                    cells.append("-")
                else:
                    cells.append(
                        f"{cell.get('verdict_matches', 0)}/{cell.get('matches_expected', 0)}"
                    )
            lines.append("| " + scenario + " | " + " | ".join(cells) + " |")
        lines.append("")
        lines.append("Cell format: verdict_matches/matches_expected.")
        lines.append("")

        lines += [
            "## Overall",
            "",
            "| model | runs | acceptance | duration p95 ms |",
            "| :-- | :-- | :-- | :-- |",
        ]
        for model in models:
            overall = by_model[model].get("overall", {})
            duration = overall.get("duration_ms", {})
            lines.append(
                f"| {model} | {overall.get('runs', '-')} | "
                f"{overall.get('acceptance', '-')} | {duration.get('p95', '-')} |"
            )
        lines.append("")

    failed = [s for s in record.get("steps", []) if s.get("status") == "failed"]
    if failed:
        lines += ["## Failed steps", ""]
        for step in failed:
            lines.append(f"- {step['name']}: {step['detail']}")
        lines.append("")
    return "\n".join(lines)


def select_experiments(exp_id: str | None, last: int) -> list[dict[str, Any]]:
    entries = load_index()
    if exp_id:
        matches = [e for e in entries if e["id"] == exp_id or e["id"].startswith(exp_id)]
        if not matches:
            raise ExperimentError(f"experiment not found: {exp_id}")
        entries = matches[-1:]
    else:
        entries = entries[-last:] if last > 0 else entries
    return [load_record(e["id"]) for e in entries]


def cmd_report(args: argparse.Namespace) -> int:
    try:
        records = select_experiments(args.experiment, args.last)
    except ExperimentError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(records, ensure_ascii=False, indent=2))
    else:
        print("\n---\n".join(render_report_md(r) for r in records))
    return 0


def cmd_list(_args: argparse.Namespace) -> int:
    entries = load_index()
    if not entries:
        print("no experiments recorded yet")
        return 0
    print(f"{'id':<32} {'date':<20} {'kind':<10} {'status':<8} name / params")
    for entry in entries:
        brief = key_params_brief(entry)
        label = entry["name"] + (f" ({brief})" if brief else "")
        print(
            f"{entry['id']:<32} {entry['created_at']:<20} "
            f"{entry['kind']:<10} {entry['status']:<8} {label}"
        )
    return 0


# --- CLI --------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Experiment harness for attack-run / replay cycles"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_attack = sub.add_parser("attack-run", help="run one attack cycle + fixture export")
    p_attack.add_argument("--name", required=True)
    p_attack.add_argument("--goal", default=None)
    p_attack.add_argument("--timeout", type=int, default=1500)
    p_attack.add_argument(
        "--slices",
        type=lambda s: [float(x) for x in s.split(",")],
        default=[0.25, 1.0],
    )
    p_attack.set_defaults(func=cmd_attack_run)

    p_replay = sub.add_parser("replay", help="replay fixtures through defender models")
    p_replay.add_argument("--name", required=True)
    p_replay.add_argument("--scenarios", required=True, type=Path)
    p_replay.add_argument(
        "--models", required=True, type=lambda s: [m.strip() for m in s.split(",")]
    )
    p_replay.add_argument("--prompt", default=None, type=Path)
    p_replay.add_argument("--repeat", type=int, default=3)
    p_replay.set_defaults(func=cmd_replay)

    p_report = sub.add_parser("report", help="render experiment reports")
    p_report.add_argument("--experiment", default=None)
    p_report.add_argument("--last", type=int, default=1)
    p_report.add_argument("--format", choices=["md", "json"], default="md")
    p_report.set_defaults(func=cmd_report)

    p_list = sub.add_parser("list", help="list all experiments")
    p_list.set_defaults(func=cmd_list)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
