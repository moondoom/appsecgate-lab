"""CLI for the audit agent.

Subcommands:

* ``load-rules DIR``  — load static rules from ``DIR/*.sql`` into ``alert_rules``;
* ``observe``         — one Observer pass (security_logs views -> asset_proposals);
* ``correlate``       — one Correlator pass (rules -> alert_incidents);
* ``propose``         — Rule-Engine: generate rule_proposals via the host LiteLLM;
* ``promote ID``      — promote an approved rule_proposal into alert_rules;
* ``serve``           — run the scheduler (APScheduler) with all modules;
* ``ui``              — run the operator Web UI (NiceGUI, local, remote infra);
* ``simulate``        — dry-run triage over a simulated-event JSON fixture.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.config import settings
from agent.db import get_asset_promoter, get_promoter, get_reader, get_writer
from agent.metrics import active_rules, validator_rejections
from agent.validator import extract_severity, validate_sql

logger = logging.getLogger(__name__)


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _rule_name_from_file(path: Path) -> str:
    """Rule name — from the first comment line of the file, else the file name."""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            name = stripped[2:].strip()
            if name:
                return name
    return path.stem


def cmd_load_rules(args: argparse.Namespace) -> int:
    """Load static rules from rules/static into alert_rules."""
    rules_dir = Path(args.dir)
    files = sorted(rules_dir.glob("*.sql"))
    if not files:
        logger.error("no .sql files in %s", rules_dir)
        return 1

    reader, promoter = get_reader(), get_promoter()

    # Idempotency: do not reload already-existing rule names.
    names = [_rule_name_from_file(f) for f in files]
    existing: set[str] = set()
    if names:
        for row in reader.query(
            "SELECT rule_name FROM security_logs.alert_rules "
            "WHERE rule_name IN {names:Array(String)}",
            parameters={"names": names},
        ).named_results():
            existing.add(str(row["rule_name"]))

    loaded, skipped, rejected = 0, 0, 0
    for path, name in zip(files, names, strict=True):
        if name in existing:
            logger.info("load-rules: %s already loaded, skip", name)
            skipped += 1
            continue

        query = path.read_text(encoding="utf-8")
        ok, reason = validate_sql(query)
        if not ok:
            validator_rejections.labels(reason).inc()
            logger.error("load-rules: %s rejected (%s)", name, reason)
            rejected += 1
            continue

        severity = extract_severity(query)
        promoter.insert(
            "security_logs.alert_rules",
            [(name, query, severity, "periodic", 60, 1, "human", datetime.now(UTC))],
            column_names=[
                "rule_name",
                "query",
                "severity",
                "rule_kind",
                "check_interval",
                "is_active",
                "created_by",
                "last_evaluated",
            ],
        )
        active_rules.labels(severity).inc()
        loaded += 1
        logger.info("load-rules: loaded %s (severity=%s)", name, severity)

    print(f"load-rules: loaded={loaded} skipped={skipped} rejected={rejected}")
    return 0 if rejected == 0 else 2


def cmd_observe(_args: argparse.Namespace) -> int:
    """One Observer pass."""
    from agent.observer.observer import run_once

    stats = run_once(get_reader(), get_writer())
    print(f"observe: {stats}")
    return 0


def cmd_correlate(_args: argparse.Namespace) -> int:
    """One Correlator pass."""
    from agent.correlator import run_once

    stats = run_once(get_reader(), get_promoter())
    print(f"correlate: {stats}")
    return 0


def cmd_propose(_args: argparse.Namespace) -> int:
    """Rule-Engine: propose rules via the host LiteLLM."""
    from agent.rule_engine import run_once

    stats = run_once(get_reader(), get_writer())
    if stats.get("error"):
        print(f"propose: error: {stats['error']}", file=sys.stderr)
        return 1
    print(f"propose: {stats}")
    return 0


def cmd_promote(args: argparse.Namespace) -> int:
    """Promote an approved rule_proposal into alert_rules."""
    reader, writer, promoter = get_reader(), get_writer(), get_promoter()

    proposal = next(
        iter(
            reader.query(
                "SELECT proposal_id, proposed_query, rationale, status, created_at "
                "FROM security_logs.rule_proposals FINAL WHERE proposal_id = {pid:UUID}",
                parameters={"pid": args.rule_id},
            ).named_results()
        ),
        None,
    )
    if proposal is None:
        logger.error("promote: proposal %s not found", args.rule_id)
        return 1
    if proposal["status"] != "approved":
        logger.error(
            "promote: only approved proposals can be promoted, got '%s'",
            proposal["status"],
        )
        return 1

    query = str(proposal["proposed_query"])
    severity = extract_severity(query)
    rationale_lines = [ln for ln in str(proposal["rationale"]).strip().splitlines() if ln]
    rule_name = (rationale_lines[0] if rationale_lines else "proposed rule")[:100]

    promoter.insert(
        "security_logs.alert_rules",
        [(rule_name, query, severity, "periodic", 60, 1, "agent", datetime.now(UTC))],
        column_names=[
            "rule_name",
            "query",
            "severity",
            "rule_kind",
            "check_interval",
            "is_active",
            "created_by",
            "last_evaluated",
        ],
    )
    # Mark the proposal as promoted: a new row version with the same
    # proposal_id (ReplacingMergeTree replaces the old one by updated_at).
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                proposal["proposal_id"],
                query,
                str(proposal["rationale"]),
                0.0,
                0.0,
                "promoted",
                "promoted to alert_rules",
                proposal["created_at"],
                datetime.now(UTC),
            )
        ],
        column_names=[
            "proposal_id",
            "proposed_query",
            "rationale",
            "hit_rate_sample",
            "estimated_cost",
            "status",
            "validation_log",
            "created_at",
            "updated_at",
        ],
    )
    print(f"promote: {rule_name} (severity={severity})")
    return 0


def cmd_approve_assets(_args: argparse.Namespace) -> int:
    """Move ready asset_proposals into assets (approved + threshold autopilot)."""
    from agent.asset_promoter import promote_once

    stats = promote_once(get_reader(), get_writer(), get_asset_promoter())
    print(f"approve-assets: {stats}")
    return 0


def cmd_ui(_args: argparse.Namespace) -> int:
    """Run the operator Web UI (NiceGUI) locally against the remote lab."""
    from agent.ui.app import run_ui

    run_ui(host=settings.ui_host, port=settings.ui_port, reload=False)
    return 0


def cmd_simulate(args: argparse.Namespace) -> int:
    """Run model triage over a fixture without reading or writing ClickHouse."""
    from agent.simulation import run_simulation

    report, output_path = run_simulation(
        Path(args.scenario),
        Path(args.output_dir) if args.output_dir else None,
        model=args.model or settings.agent_model,
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_api_key,
        max_tokens=args.max_tokens,
        timeout=args.timeout,
        disable_thinking=args.disable_thinking,
    )
    summary = {
        "run_id": report["run_id"],
        "status": report["status"],
        "scoring": report.get("scoring"),
        "validation_errors": report["validation_errors"],
        "output": str(output_path) if output_path else None,
    }
    print(json.dumps(summary, ensure_ascii=False))
    if report["status"] == "model_failed":
        return 1
    return 2 if report["status"] == "rejected" else 0


def cmd_simulate_batch(args: argparse.Namespace) -> int:
    """Run every fixture in a directory and persist a deterministic summary."""
    from agent.simulation import run_simulation, summarize_reports

    if args.repeat < 1:
        logger.error("--repeat must be at least 1")
        return 1
    scenario_dir = Path(args.scenario_dir)
    scenario_paths = sorted(scenario_dir.glob("*.json"))
    if not scenario_paths:
        logger.error("no simulation fixtures in %s", scenario_dir)
        return 1
    output_dir = Path(args.output_dir)
    reports: list[dict[str, Any]] = []
    for scenario_path in scenario_paths:
        for repetition in range(1, args.repeat + 1):
            report, _ = run_simulation(
                scenario_path,
                output_dir,
                model=args.model or settings.agent_model,
                base_url=settings.litellm_base_url,
                api_key=settings.litellm_api_key,
                max_tokens=args.max_tokens,
                timeout=args.timeout,
                disable_thinking=args.disable_thinking,
            )
            reports.append(report)
            print(
                json.dumps(
                    {
                        "run_id": report["run_id"],
                        "repetition": repetition,
                        "status": report["status"],
                        "scoring": report.get("scoring"),
                    }
                ),
                flush=True,
            )
    summary = summarize_reports(
        reports, model=args.model or settings.agent_model, repetitions=args.repeat
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = output_dir / f"batch-{uuid.uuid4().hex}-summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"summary": str(summary_path), "overall": summary["overall"]}))
    statuses = {report["status"] for report in reports}
    if "model_failed" in statuses:
        return 1
    return 2 if "rejected" in statuses else 0


def cmd_serve(_args: argparse.Namespace) -> int:
    """APScheduler scheduler: observer / correlator / rule-engine by intervals."""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from prometheus_client import start_http_server

    from agent.asset_promoter import promote_once as promote_assets_once
    from agent.correlator import run_once as correlate_once
    from agent.observer.observer import run_once as observe_once
    from agent.rule_engine import run_once as propose_once

    # Prometheus metrics (default port 9101).
    start_http_server(settings.metrics_port)
    logger.info("serve: metrics on :%d", settings.metrics_port)

    scheduler = BlockingScheduler(timezone="UTC")

    def observe_job() -> None:
        try:
            observe_once(get_reader(), get_writer())
        except Exception as exc:  # noqa: BLE001
            logger.exception("serve: observe failed: %s", exc)

    def correlate_job() -> None:
        try:
            correlate_once(get_reader(), get_promoter())
        except Exception as exc:  # noqa: BLE001
            logger.exception("serve: correlate failed: %s", exc)

    def propose_job() -> None:
        try:
            propose_once(get_reader(), get_writer())
        except Exception as exc:  # noqa: BLE001
            logger.exception("serve: propose failed: %s", exc)

    def asset_promote_job() -> None:
        try:
            promote_assets_once(
                get_reader(),
                get_writer(),
                get_asset_promoter(),
                threshold=settings.asset_auto_promote_threshold,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("serve: asset-promote failed: %s", exc)

    scheduler.add_job(
        observe_job,
        "interval",
        seconds=settings.observer_interval_sec,
        id="observe",
        max_instances=1,
    )
    scheduler.add_job(
        correlate_job,
        "interval",
        seconds=settings.correlator_interval_sec,
        id="correlate",
        max_instances=1,
    )
    scheduler.add_job(
        propose_job,
        "interval",
        seconds=settings.rule_engine_interval_sec,
        id="propose",
        max_instances=1,
    )
    scheduler.add_job(
        asset_promote_job,
        "interval",
        seconds=settings.observer_interval_sec,
        id="asset-promote",
        max_instances=1,
    )

    logger.info(
        "serve: observer=%ss correlator=%ss rule_engine=%ss asset_promote=%ss",
        settings.observer_interval_sec,
        settings.correlator_interval_sec,
        settings.rule_engine_interval_sec,
        settings.observer_interval_sec,
    )
    scheduler.start()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent", description="AppSecGate observer agent")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p_load = sub.add_parser("load-rules", help="load static rules from DIR")
    p_load.add_argument("dir")

    sub.add_parser("observe", help="run Observer once")
    sub.add_parser("correlate", help="run Correlator once")
    sub.add_parser("propose", help="run Rule-Engine once")

    p_promote = sub.add_parser("promote", help="promote approved proposal")
    p_promote.add_argument("rule_id")

    sub.add_parser("approve-assets", help="promote approved/auto assets to inventory")

    sub.add_parser("serve", help="run scheduled agent")
    sub.add_parser("ui", help="run operator Web UI (local, remote infra)")

    p_simulate = sub.add_parser("simulate", help="dry-run triage over simulated events")
    p_simulate.add_argument("scenario", help="path to a simulation JSON fixture")
    p_simulate.add_argument("--output-dir", help="gitignored directory for the run journal")
    p_simulate.add_argument("--model", help="LiteLLM model ID (default: AGENT_MODEL)")
    p_simulate.add_argument("--max-tokens", type=int, default=1024)
    p_simulate.add_argument("--timeout", type=float, default=240.0)
    p_simulate.add_argument(
        "--keep-thinking", action="store_false", dest="disable_thinking", default=True
    )

    p_batch = sub.add_parser("simulate-batch", help="repeat all fixtures in a directory")
    p_batch.add_argument("scenario_dir", help="directory containing simulation JSON fixtures")
    p_batch.add_argument("--output-dir", default="artifacts/simulation")
    p_batch.add_argument("--repeat", type=int, default=3)
    p_batch.add_argument("--model", help="LiteLLM model ID (default: AGENT_MODEL)")
    p_batch.add_argument("--max-tokens", type=int, default=1024)
    p_batch.add_argument("--timeout", type=float, default=240.0)
    p_batch.add_argument(
        "--keep-thinking", action="store_false", dest="disable_thinking", default=True
    )
    return parser


_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "load-rules": cmd_load_rules,
    "observe": cmd_observe,
    "correlate": cmd_correlate,
    "propose": cmd_propose,
    "promote": cmd_promote,
    "approve-assets": cmd_approve_assets,
    "serve": cmd_serve,
    "ui": cmd_ui,
    "simulate": cmd_simulate,
    "simulate-batch": cmd_simulate_batch,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    try:
        return _HANDLERS[args.command](args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 — show the reason without a traceback
        logger.error("%s failed: %s", args.command, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
