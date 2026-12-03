"""Tests for static range rules 11-18: Validator policy and output contract."""

from pathlib import Path

import sqlglot
from sqlglot import exp

from agent.validator import extract_severity, validate_sql

RULES_DIR = Path(__file__).resolve().parents[2] / "rules" / "static"
RANGE_RULES = [
    RULES_DIR / f"{name}.sql"
    for name in (
        "11_network_scan_fanout",
        "12_http_discovery",
        "13_password_spraying",
        "14_reverse_shell_c2",
        "15_beaconing",
        "16_bulk_exfil",
        "17_forbidden_egress",
        "18_source_silence",
    )
]

_SEVERITIES = {"low", "medium", "high", "critical"}


def _aliases(query: str) -> set[str]:
    stmt = sqlglot.parse_one(query, dialect="clickhouse")
    return {a.alias.lower() for a in stmt.find_all(exp.Alias)}


class TestRangeRulesValidator:
    def test_rules_exist(self) -> None:
        for path in RANGE_RULES:
            assert path.is_file(), f"missing rule file: {path.name}"

    def test_all_range_rules_pass_validator(self) -> None:
        for path in RANGE_RULES:
            ok, reason = validate_sql(path.read_text(encoding="utf-8"))
            assert ok, f"{path.name}: {reason}"

    def test_severity_extractable_and_valid(self) -> None:
        for path in RANGE_RULES:
            severity = extract_severity(path.read_text(encoding="utf-8"))
            assert severity in _SEVERITIES, f"{path.name}: {severity}"


class TestRangeRulesContract:
    def test_incident_fields_present(self) -> None:
        """Correlator expects severity, triggered_value and context per row."""
        for path in RANGE_RULES:
            aliases = _aliases(path.read_text(encoding="utf-8"))
            missing = {"severity", "triggered_value", "context"} - aliases
            assert not missing, f"{path.name}: missing aliases {missing}"

    def test_evidence_ids_in_context(self) -> None:
        """Event rules must carry evidence IDs; 18 (health) has no event IDs
        and instead reports last_heartbeat, which is its evidence."""
        for path in RANGE_RULES:
            text = path.read_text(encoding="utf-8")
            marker = "last_heartbeat" if path.stem.startswith("18_") else "evidence_ids"
            assert marker in text, f"{path.name}: context lacks {marker}"

    def test_beaconing_has_explicit_telemetry_suppression(self) -> None:
        text = (RULES_DIR / "15_beaconing.sql").read_text(encoding="utf-8")
        assert "LEFT ANTI JOIN security_logs.range_allowed_flows" in text
        assert "x.suppress_beaconing = 1" in text

    def test_vector_templates_normalize_outcomes(self) -> None:
        vector_dir = RULES_DIR.parents[1] / "vector" / "range"
        for name in ("app_auth", "host_container", "flow_logs"):
            text = (vector_dir / f"{name}.yaml").read_text(encoding="utf-8")
            assert ".outcome = if includes(" in text
            for raw in ('"failed"', '"denied"', '"accepted"', '"blocked"'):
                assert raw in text, f"{name}: missing outcome mapping for {raw}"

    def test_window_is_bounded(self) -> None:
        for path in RANGE_RULES:
            text = path.read_text(encoding="utf-8").upper()
            # Rule 18 bounds via per-source stale_after_seconds instead of a
            # fixed INTERVAL.
            assert "INTERVAL" in text or "STALE_AFTER_SECONDS" in text, path.name


INIT_FILE = Path(__file__).resolve().parents[2] / "clickhouse" / "init" / "09_range_sources.sql"

_RFC1918 = (
    "1" + "0.",
    "172." + str(16) + ".",
    "172." + str(17) + ".",
    "192." + str(168) + ".",
)


class TestRangeReferenceTables:
    def test_init_defines_reference_tables(self) -> None:
        text = INIT_FILE.read_text(encoding="utf-8")
        assert "CREATE TABLE IF NOT EXISTS security_logs.range_allowed_flows" in text
        assert "CREATE TABLE IF NOT EXISTS security_logs.range_expected_sources" in text

    def test_no_rfc1918_literals_in_range_rules(self) -> None:
        """Tracked rules carry no private-address literals; policy lives in
        reference tables with pseudonym endpoints."""
        for path in RANGE_RULES:
            text = path.read_text(encoding="utf-8")
            for prefix in _RFC1918:
                assert prefix not in text, f"{path.name}: contains {prefix!r}"

    def test_no_rfc1918_literals_in_init(self) -> None:
        text = INIT_FILE.read_text(encoding="utf-8")
        for prefix in _RFC1918:
            assert prefix not in text, f"{INIT_FILE.name}: contains {prefix!r}"
