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
        vector_dir = RULES_DIR.parents[1] / "vector" / "central"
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


VECTOR_DIR = Path(__file__).resolve().parents[2] / "vector"


class TestCentralSensorTopology:
    """Central/sensor split: sensors are thin forwarders without ClickHouse
    credentials; the central receiver owns parsing and all CH sinks."""

    def test_sensor_configs_hold_no_clickhouse(self) -> None:
        sensor_dir = VECTOR_DIR / "sensor"
        configs = list(sensor_dir.glob("*.yaml"))
        assert configs, "no sensor configs"
        for path in configs:
            text = path.read_text(encoding="utf-8")
            assert "type: clickhouse" not in text, f"{path.name} has a ClickHouse sink"
            assert "VECTOR_CH_" not in text and "CLICKHOUSE_HOST" not in text, path.name
            assert "8123" not in text, f"{path.name} references the ClickHouse port"

    def test_sensor_forwarder_is_disk_buffered_acked_native_v2(self) -> None:
        text = (VECTOR_DIR / "sensor" / "forward.yaml").read_text(encoding="utf-8")
        assert "type: vector" in text
        assert 'version: "2"' in text
        assert "type: disk" in text
        assert "acknowledgements" in text
        assert "timeout_secs: 2" in text
        assert "${VECTOR_CENTRAL_ADDRESS}" in text
        assert "data_dir: /var/lib/vector" in text

    def test_data_dir_is_declarative_not_an_unsupported_cli_flag(self) -> None:
        central = (VECTOR_DIR / "central" / "receiver.yaml").read_text(encoding="utf-8")
        assert "data_dir: /var/lib/vector-central" in central
        service = (VECTOR_DIR.parent / "ansible" / "roles" / "vector_shipper" / "templates" / "vector.service.j2").read_text(encoding="utf-8")
        assert "--data-dir" not in service

    def test_modsec_parser_supports_deployed_timestamp_and_headers(self) -> None:
        text = (VECTOR_DIR / "central" / "modsec_waf.yaml").read_text(encoding="utf-8")
        assert "%a %b %e %T %Y" in text
        assert 'req.headers."user-agent"' in text
        assert ".request_id = tid" in text
        assert 'if tid == "" && exists(txn.unique_id)' in text
        assert 'intervention = "inferred_http_403"' in text

    def test_suricata_ja4_uses_a_pinned_suricata_8_package(self) -> None:
        vars_text = (VECTOR_DIR.parent / "ansible" / "inventory" / "group_vars" / "router.yml").read_text(encoding="utf-8")
        config_text = (VECTOR_DIR.parent / "ansible" / "roles" / "router" / "templates" / "suricata.yaml.j2").read_text(encoding="utf-8")
        assert 'suricata_package_version: "1:8.0.8-0ubuntu0"' in vars_text
        assert "ja4-fingerprints: yes" in config_text
        parser = (VECTOR_DIR / "central" / "suricata_eve.yaml").read_text(encoding="utf-8")
        assert 'if v == "" { v = to_string(.tls.ja4) ?? "" }' in parser

    def test_central_receiver_native_v2_on_6000(self) -> None:
        text = (VECTOR_DIR / "central" / "receiver.yaml").read_text(encoding="utf-8")
        assert "type: vector" in text
        assert "0.0.0.0:6000" in text
        assert 'version: "2"' in text
        # Every routing key used by the sensors has a central route.
        for key in ("suricata_eve", "network_flow", "firewall", "http_access", "app_auth",
                    "auth_journald", "host_container", "auditd_raw", "waf", "heartbeat"):
            assert f'{key}: \'.source == "{key}"\'' in text, f"missing route for {key}"

    def test_sensor_sources_match_central_routes(self) -> None:
        """Every envelope source key emitted by a sensor config is routed."""
        receiver = (VECTOR_DIR / "central" / "receiver.yaml").read_text(encoding="utf-8")
        for path in (VECTOR_DIR / "sensor").glob("*.yaml"):
            if path.name == "forward.yaml":
                continue  # sink-only file
            text = path.read_text(encoding="utf-8")
            lines = [ln.strip() for ln in text.splitlines()]
            marker = next((ln for ln in lines if ln.startswith(".source = ")), None)
            assert marker, f"{path.name}: no .source assignment"
            key = marker.split('"')[1]
            assert f'"{key}"' in receiver, f"{path.name}: source {key} not routed centrally"

    def test_waf_pipeline_and_table(self) -> None:
        sensor = (VECTOR_DIR / "sensor" / "modsec_audit.yaml").read_text(encoding="utf-8")
        assert "/var/log/nginx/modsec_audit.log" in sensor
        central = (VECTOR_DIR / "central" / "modsec_waf.yaml").read_text(encoding="utf-8")
        assert "table: waf_events" in central
        for field in ("rule_ids", "transaction_id", "anomaly_score", "intervention",
                      "details.ruleId", "parser_version"):
            assert field in central, f"modsec_waf.yaml missing {field}"
        init = INIT_FILE.read_text(encoding="utf-8")
        assert "CREATE TABLE IF NOT EXISTS security_logs.waf_events" in init
        assert "FROM security_logs.waf_events" in init

    def test_suricata_tls_fields_in_parser_and_table(self) -> None:
        central = (VECTOR_DIR / "central" / "suricata_eve.yaml").read_text(encoding="utf-8")
        init = INIT_FILE.read_text(encoding="utf-8")
        for field in ("tls_sni", "tls_version", "ja3_hash", "ja3_string",
                      "ja3s_hash", "ja3s_string", "ja4_hash", "ja4s_hash"):
            assert field in central, f"suricata parser missing {field}"
            assert field in init, f"suricata_eve_events missing column {field}"
