"""Tests for the detection-funnel report (scripts/funnel.py). No network."""

import importlib.util
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
FUNNEL_PY = REPO_ROOT / "scripts" / "funnel.py"


def _load_funnel_module() -> Any:
    spec = importlib.util.spec_from_file_location("funnel", FUNNEL_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["funnel"] = module
    spec.loader.exec_module(module)
    return module


funnel = _load_funnel_module()


def test_parse_rule_tables_covers_all_static_rules() -> None:
    tables = funnel.parse_rule_tables()
    assert len(tables) >= 18
    for fname, found in tables.items():
        assert found, f"{fname} references no security_logs tables"


def test_range_events_expansion_respects_source_filter() -> None:
    tables = funnel.parse_rule_tables()
    # Rule 11 reads range_events but filters source to network telemetry.
    fanout = tables["11_network_scan_fanout.sql"]
    assert "network_flows" in fanout
    assert "http_access_events" not in fanout
    # Rule 12 reads http_access_events directly.
    assert "http_access_events" in tables["12_http_discovery.sql"]


def test_classify_sources_splits_asset_and_attack() -> None:
    cats = funnel.classify_sources(funnel.parse_rule_tables())
    assert "attack_detection" in cats["network_flows"]
    # assets/mcp_tools are reference tables, not event streams.
    assert "assets" not in cats
    assert "mcp_tools" not in cats
    # Asset-inventory rules read audit events.
    assert "asset_detection" in cats["audit_events"]


def test_render_markdown_shapes_sections() -> None:
    report = funnel.FunnelReport(start="2026-12-05 00:00:00", end="2026-12-05 01:00:00")
    report.f0 = {"network_flow": 100, "waf": 10}
    report.sources = [
        funnel.SourceReport(
            source="network_flow",
            total=100,
            noise=90,
            categories={"attack_detection"},
        ),
        funnel.SourceReport(source="waf", total=10, categories={"unparsed"}),
    ]
    report.f1 = [{"rule_name": "r", "severity": "high", "n": 5}]
    report.uncovered = ["waf"]
    md = funnel.render_markdown(report)
    assert "## F0 raw events: 110" in md
    assert "## F1 incidents: 5" in md
    assert "no detection-rule coverage" in md
    assert "90 (90.0%)" in md


def test_noise_queries_are_select_only() -> None:
    from agent.validator import validate_sql

    for source, sql in funnel.NOISE_QUERIES.items():
        query = sql.format(
            start="toDateTime('2026-12-05 00:00:00', 'UTC')",
            end="toDateTime('2026-12-05 01:00:00', 'UTC')",
        )
        ok, reason = validate_sql(query)
        assert ok, f"{source}: {reason}"
