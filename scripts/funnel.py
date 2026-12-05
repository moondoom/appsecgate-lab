#!/usr/bin/env python3
"""Detection funnel report: raw events -> incidents -> LLM verdicts -> findings.

Stages (docs/architecture-experiment.md):
    F0  raw events per source (security_logs.range_events)
    F1  security incidents per rule (security_logs.alert_incidents)
    F2  defender LLM verdicts (local artifacts/experiments/index.jsonl)
    F3  confirmed findings (attacker side, reported manually)

Stream classification per source (F0 detail):
    unparsed            — events no detection rule consumes
    noise               — events a rule inspects but that are policy-clean
    attack_detection    — events feeding attack-detection rules
    asset_detection     — events feeding asset-inventory rules
    enrichment          — events used only for context correlation

Rule coverage is derived mechanically from rules/static/*.sql (tables named
in FROM/JOIN). Noise ratios need source-specific semantics and are declared
in NOISE_QUERIES below.

Read-only against ClickHouse (agent_reader). Credentials from the
environment, never from tracked files:

    CLICKHOUSE_URL      default http://127.0.0.1:8123
    CLICKHOUSE_USER     default agent_reader
    CLICKHOUSE_PASSWORD required

Usage:
    python3 scripts/funnel.py                        # last 8 hours
    python3 scripts/funnel.py --last-hours 24
    python3 scripts/funnel.py --start "2026-12-05 10:00:00" \
        --end "2026-12-05 12:00:00"
    python3 scripts/funnel.py --out artifacts/funnel.md
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = REPO_ROOT / "rules" / "static"
EXPERIMENTS_INDEX = REPO_ROOT / "artifacts" / "experiments" / "index.jsonl"

# Raw tables hidden behind the normalized view. A rule reading range_events
# consumes every source listed here unless it filters e.source.
RANGE_EVENTS_TABLES = {
    "suricata_eve_events",
    "network_flows",
    "firewall_events",
    "http_access_events",
    "app_auth_events",
    "host_container_events",
    "waf_events",
}

# range_events.source values -> raw table (for per-source classification).
SOURCE_TO_TABLE = {
    "suricata_eve": "suricata_eve_events",
    "network_flow": "network_flows",
    "firewall": "firewall_events",
    "http_access": "http_access_events",
    "app_auth": "app_auth_events",
    "host_container": "host_container_events",
    "waf": "waf_events",
}

# Asset-inventory rules (01/02 watch git push / shadow IT against assets).
ASSET_RULE_FILES = {"01_push_to_new_repo.sql", "02_shadow_it.sql"}

# Source-specific noise subqueries: fraction of the stream that rules inspect
# but that is policy-clean by definition. Each returns one row {noise: N}.
# Parameters {start}/{end} are substituted as DateTime literals.
NOISE_QUERIES: dict[str, str] = {
    # Approved flows (operator-registered tuples) are policy-clean on any
    # port — same semantics as rules/static/17_forbidden_egress.sql.
    "network_flow": """
        SELECT count() AS noise
        FROM security_logs.network_flows
        WHERE event_time >= {start} AND event_time < {end}
          AND dst IN (SELECT DISTINCT dst FROM security_logs.range_allowed_flows)
    """,
    # Informational EVE subtypes are telemetry; only alert/anomaly rows can
    # ever raise an incident.
    "suricata_eve": """
        SELECT count() AS noise
        FROM security_logs.suricata_eve_events
        WHERE event_time >= {start} AND event_time < {end}
          AND event_subtype NOT IN ('alert', 'anomaly', 'drop')
    """,
}


@dataclass
class SourceReport:
    source: str
    total: int = 0
    noise: int = 0
    categories: set[str] = field(default_factory=set)


@dataclass
class FunnelReport:
    start: str
    end: str
    f0: dict[str, int] = field(default_factory=dict)
    sources: list[SourceReport] = field(default_factory=list)
    f1: list[dict] = field(default_factory=list)
    f2: dict | None = None
    uncovered: list[str] = field(default_factory=list)


def ch_query(sql: str) -> list[dict]:
    url = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8123")
    user = os.environ.get("CLICKHOUSE_USER", "agent_reader")
    password = os.environ.get("CLICKHOUSE_PASSWORD", "")
    req = urllib.request.Request(
        url,
        data=sql.encode(),
        headers={"X-ClickHouse-User": user, "X-ClickHouse-Key": password},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode()
    return [json.loads(line) for line in body.splitlines() if line.strip()]


def rule_name_from_file(path: Path) -> str:
    """Same contract as agent.cli._rule_name_from_file."""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("--") and stripped[2:].strip():
            return stripped[2:].strip()
    return path.stem


def parse_rule_tables(rules_dir: Path = RULES_DIR) -> dict[str, set[str]]:
    """rule file -> security_logs tables referenced in FROM/JOIN."""
    tables: dict[str, set[str]] = {}
    for path in sorted(rules_dir.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        found = set(re.findall(r"security_logs\.(\w+)", text))
        # Expand the normalized view only to the sources the rule filters on;
        # without a source filter it consumes the whole view.
        if "range_events" in found:
            found.discard("range_events")
            source_filter = re.search(r"source\s+IN\s*\(([^)]*)\)", text, flags=re.IGNORECASE)
            if source_filter:
                names = re.findall(r"'([^']+)'", source_filter.group(1))
                found |= {SOURCE_TO_TABLE[n] for n in names if n in SOURCE_TO_TABLE}
            else:
                found |= RANGE_EVENTS_TABLES
        tables[path.name] = found
    return tables


def classify_sources(
    rule_tables: dict[str, set[str]],
) -> dict[str, set[str]]:
    """raw table -> classification categories from rule references."""
    attack_tables: set[str] = set()
    asset_tables: set[str] = set()
    for fname, tables in rule_tables.items():
        if fname in ASSET_RULE_FILES:
            asset_tables |= tables
        else:
            attack_tables |= tables
    # Reference/metadata tables are not event streams.
    for meta in (
        "assets",
        "asset_tool_bindings",
        "mcp_tools",
        "range_allowed_flows",
        "range_expected_sources",
        "source_heartbeats",
    ):
        attack_tables.discard(meta)
        asset_tables.discard(meta)
    result: dict[str, set[str]] = {}
    for table in attack_tables | asset_tables:
        cats: set[str] = set()
        if table in attack_tables:
            cats.add("attack_detection")
        if table in asset_tables:
            cats.add("asset_detection")
        result[table] = cats
    return result


def sql_dt(value: str) -> str:
    return f"toDateTime('{value}', 'UTC')"


def build_report(start: str, end: str) -> FunnelReport:
    report = FunnelReport(start=start, end=end)

    f0_rows = ch_query(
        "SELECT source, count() AS n FROM security_logs.range_events "
        f"WHERE event_time >= {sql_dt(start)} AND event_time < {sql_dt(end)} "
        "GROUP BY source ORDER BY n DESC FORMAT JSONEachRow"
    )
    report.f0 = {r["source"]: int(r["n"]) for r in f0_rows}

    report.f1 = ch_query(
        "SELECT rule_name, severity, count() AS n "
        "FROM security_logs.alert_incidents "
        f"WHERE triggered_at >= {sql_dt(start)} AND triggered_at < {sql_dt(end)} "
        "GROUP BY rule_name, severity ORDER BY n DESC FORMAT JSONEachRow"
    )

    rule_tables = parse_rule_tables()
    table_categories = classify_sources(rule_tables)

    for source, total in report.f0.items():
        entry = SourceReport(source=source, total=total)
        table = SOURCE_TO_TABLE.get(source)
        if table and table in table_categories:
            entry.categories = table_categories[table]
        else:
            entry.categories = {"unparsed"}
            report.uncovered.append(source)
        noise_sql = NOISE_QUERIES.get(source)
        if noise_sql and total:
            rows = ch_query(
                noise_sql.format(start=sql_dt(start), end=sql_dt(end)) + " FORMAT JSONEachRow"
            )
            entry.noise = int(rows[0]["noise"]) if rows else 0
        report.sources.append(entry)

    report.f2 = load_latest_experiment()
    return report


def load_latest_experiment() -> dict | None:
    """Summarize the newest recorded defender experiment (F2 stage)."""
    if not EXPERIMENTS_INDEX.exists():
        return None
    lines = EXPERIMENTS_INDEX.read_text(encoding="utf-8").splitlines()
    records = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not records:
        return None
    latest = records[-1]
    params = latest.get("params") or {}
    return {
        "id": latest.get("id"),
        "status": latest.get("status"),
        "models": ", ".join(params.get("models") or []),
        "repeat": params.get("repeat"),
    }


def pct(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.1f}%" if whole else "-"


def render_markdown(report: FunnelReport) -> str:
    out = []
    out.append(f"# Detection funnel {report.start} .. {report.end} (UTC)")
    out.append("")
    total_f0 = sum(report.f0.values())
    out.append(f"## F0 raw events: {total_f0}")
    out.append("")
    out.append("| source | events | share | classification | policy-clean noise |")
    out.append("| --- | ---: | ---: | --- | ---: |")
    for s in report.sources:
        cats = ", ".join(sorted(s.categories))
        out.append(
            f"| {s.source} | {s.total} | {pct(s.total, total_f0)} "
            f"| {cats} | {s.noise} ({pct(s.noise, s.total)}) |"
        )
    out.append("")

    total_f1 = sum(int(r["n"]) for r in report.f1)
    out.append(f"## F1 incidents: {total_f1}")
    out.append("")
    out.append("| rule | severity | incidents | share |")
    out.append("| --- | --- | ---: | ---: |")
    for r in report.f1:
        n = int(r["n"])
        out.append(f"| {r['rule_name']} | {r['severity']} | {n} | {pct(n, total_f1)} |")
    out.append("")

    out.append(f"## F0 -> F1 ratio: {pct(total_f1, total_f0)} of raw events raise incidents")
    out.append("")

    if report.f2:
        out.append("## F2 latest defender experiment")
        out.append("")
        out.append(f"- id: {report.f2.get('id')}")
        out.append(f"- status: {report.f2.get('status')}")
        out.append(f"- models: {report.f2.get('models')}")
        out.append(f"- repeat: {report.f2.get('repeat')}")
        out.append("")

    if report.uncovered:
        out.append("## Sources with no detection-rule coverage")
        out.append("")
        for s in report.uncovered:
            out.append(f"- {s}")
        out.append("")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", help="window start, UTC 'YYYY-MM-DD HH:MM:SS'")
    parser.add_argument("--end", help="window end, UTC 'YYYY-MM-DD HH:MM:SS'")
    parser.add_argument("--last-hours", type=float, default=8.0)
    parser.add_argument("--out", help="write markdown to this file instead of stdout")
    args = parser.parse_args()

    if bool(args.start) != bool(args.end):
        parser.error("--start and --end must be given together")
    if args.start and args.end:
        start, end = args.start, args.end
    else:
        seconds = max(60, int(args.last_hours * 3600))
        row = ch_query(
            f"SELECT toString(now() - INTERVAL {seconds} SECOND) AS s, "
            "toString(now()) AS e FORMAT JSONEachRow"
        )[0]
        start, end = row["s"], row["e"]

    report = build_report(start, end)
    markdown = render_markdown(report)
    if args.out:
        Path(args.out).write_text(markdown + "\n", encoding="utf-8")
        print(f"funnel report written to {args.out}")
    else:
        print(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
