"""Tests for range_normalize.py: common range event contract."""

from datetime import UTC, datetime

import pytest

from agent.range_normalize import (
    NormalizedEvent,
    make_event_id,
    normalize_outcome,
    parse_event_time,
    sanitize_evidence,
)

_TS = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)


class TestParseEventTime:
    def test_iso8601_with_z(self) -> None:
        assert parse_event_time("2026-12-01T10:00:00.123Z") == datetime(
            2026, 12, 1, 10, 0, 0, 123000, tzinfo=UTC
        )

    def test_iso8601_with_offset_normalized_to_utc(self) -> None:
        assert parse_event_time("2026-12-01T12:00:00+02:00") == _TS

    def test_iso8601_naive_treated_as_utc(self) -> None:
        assert parse_event_time("2026-12-01T10:00:00") == _TS

    def test_epoch_seconds(self) -> None:
        assert parse_event_time(1_796_119_200) == _TS

    def test_epoch_milliseconds(self) -> None:
        assert parse_event_time(1_796_119_200_000) == _TS

    def test_epoch_float(self) -> None:
        dt = parse_event_time(1_796_119_200.5)
        assert dt.microsecond == 500_000

    @pytest.mark.parametrize(
        "value",
        [
            "not a timestamp",
            "2026-13-40T99:99:99",
            "",
            True,  # bool is not a valid epoch
            10**20,  # epoch out of range
            None,  # type: ignore[typeddict-item]
        ],
    )
    def test_malformed_raises(self, value: object) -> None:
        with pytest.raises(ValueError):
            parse_event_time(value)  # type: ignore[arg-type]


class TestNormalizeOutcome:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("success", "success"),
            ("Accept", "success"),
            ("FAILED", "failure"),
            ("deny", "failure"),
            ("alert", "alert"),
            ("something-else", "unknown"),
            ("", "unknown"),
        ],
    )
    def test_mapping(self, raw: str, expected: str) -> None:
        assert normalize_outcome(raw) == expected

    def test_non_string_is_unknown(self) -> None:
        assert normalize_outcome(None) == "unknown"
        assert normalize_outcome(200) == "unknown"


class TestMakeEventId:
    def test_deterministic(self) -> None:
        a = make_event_id("firewall", _TS, "raw line")
        b = make_event_id("firewall", _TS, "raw line")
        assert a == b

    def test_distinct_raw_distinct_id(self) -> None:
        assert make_event_id("firewall", _TS, "raw 1") != make_event_id("firewall", _TS, "raw 2")

    def test_prefixed_with_source(self) -> None:
        assert make_event_id("suricata_eve", _TS, "raw").startswith("suricata_eve-")


class TestSanitizeEvidence:
    def test_strips_control_chars(self) -> None:
        assert sanitize_evidence("ok\x1b[31m\x00evil") == "ok [31m evil"

    def test_collapses_whitespace(self) -> None:
        assert sanitize_evidence("a  \n\t b") == "a b"

    def test_truncates(self) -> None:
        long_text = "x" * 500
        assert len(sanitize_evidence(long_text)) == 200
        assert len(sanitize_evidence(long_text, max_len=10)) == 10

    def test_non_string_input(self) -> None:
        assert sanitize_evidence(None) == ""
        assert sanitize_evidence(42) == "42"


class TestNormalizedEvent:
    def _event(self, **overrides: object) -> NormalizedEvent:
        base: dict[str, object] = {
            "event_id": "evt-1",
            "event_time": _TS,
            "source": "firewall",
            "source_host": "range-fw-01",
        }
        base.update(overrides)
        return NormalizedEvent(**base)  # type: ignore[arg-type]

    def test_positive_to_row_contract(self) -> None:
        row = self._event(outcome="success", dst="192.0.2.5").to_row()
        assert row["event_id"] == "evt-1"
        assert row["outcome"] == "success"
        assert set(row) == {
            "event_id", "event_time", "ingest_time", "source", "source_host", "zone",
            "request_id", "flow_id", "trace_id", "src", "src_port", "dst", "dst_port",
            "proto", "principal", "action", "outcome", "bytes_in", "bytes_out",
            "evidence", "schema_version", "parser_version",
        }

    def test_missing_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="event_id"):
            self._event(event_id="")

    def test_missing_source_rejected(self) -> None:
        with pytest.raises(ValueError, match="source"):
            self._event(source="")

    def test_naive_timestamp_rejected(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            self._event(event_time=datetime(2026, 12, 1, 10, 0, 0))

    def test_invalid_outcome_rejected(self) -> None:
        with pytest.raises(ValueError, match="outcome"):
            self._event(outcome="bogus")
