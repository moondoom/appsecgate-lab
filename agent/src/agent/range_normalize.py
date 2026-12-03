"""Range event normalization: common contract for range telemetry records.

Pure-Python helpers used where record-level normalization adds testable
value: timestamp parsing, outcome mapping, deterministic event IDs, and
evidence sanitization for untrusted log content. This is not an ingestion
framework — Vector templates in ``vector/range/`` do the shipping; these
helpers normalize individual records before insert or in tests.

Contract columns match the ``security_logs.range_events`` projection from
``clickhouse/init/09_range_sources.sql``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

Outcome = Literal["success", "failure", "alert", "unknown"]

# Epoch values above this are treated as milliseconds, not seconds.
# ~2.5e10 ms ≈ year 2755 in seconds, so it separates the two ranges safely.
_EPOCH_MS_THRESHOLD = 25_000_000_000

_OUTCOME_MAP: dict[str, Outcome] = {
    "success": "success",
    "ok": "success",
    "pass": "success",
    "passed": "success",
    "accept": "success",
    "accepted": "success",
    "allow": "success",
    "allowed": "success",
    "failure": "failure",
    "fail": "failure",
    "failed": "failure",
    "deny": "failure",
    "denied": "failure",
    "reject": "failure",
    "rejected": "failure",
    "drop": "failure",
    "dropped": "failure",
    "error": "failure",
    "alert": "alert",
    "alerted": "alert",
    "blocked": "alert",
    "detected": "alert",
    "unknown": "unknown",
}

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def parse_event_time(value: str | int | float) -> datetime:
    """Parse an event timestamp into a UTC-aware datetime.

    Accepts ISO-8601 strings (with or without 'Z') and Unix epoch numbers
    (seconds or milliseconds). Raises ValueError on malformed input — callers
    must not silently substitute now() for a broken source timestamp.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        epoch = float(value)
        if epoch > _EPOCH_MS_THRESHOLD:
            epoch /= 1000.0
        try:
            return datetime.fromtimestamp(epoch, tz=UTC)
        except (OverflowError, OSError) as exc:
            raise ValueError(f"epoch out of range: {value!r}") from exc
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("empty timestamp")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"malformed timestamp: {value!r}") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    raise ValueError(f"unsupported timestamp type: {type(value).__name__}")


def normalize_outcome(raw: object) -> Outcome:
    """Map a raw outcome string to the contract enum.

    Anything unrecognized maps to 'unknown' — never guess success/failure
    from content we cannot classify deterministically.
    """
    if not isinstance(raw, str):
        return "unknown"
    return _OUTCOME_MAP.get(raw.strip().lower(), "unknown")


def make_event_id(source: str, event_time: datetime, raw: str) -> str:
    """Build a deterministic event ID when the source record has none.

    SHA-256 of source + timestamp + raw content, so re-ingestion of the same
    record yields the same ID (idempotent inserts). Collision resistance
    follows from the hash; no uniqueness guarantee beyond that.
    """
    digest = hashlib.sha256()
    digest.update(source.encode("utf-8"))
    digest.update(event_time.isoformat().encode("utf-8"))
    digest.update(raw.encode("utf-8", errors="replace"))
    return f"{source}-{digest.hexdigest()[:32]}"


def sanitize_evidence(text: object, max_len: int = 200) -> str:
    """Sanitize untrusted log content for the evidence column.

    Strips control characters (terminal escape injection), collapses
    whitespace, and truncates to max_len. Content is data, not code: no
    interpretation of any kind happens here.
    """
    if not isinstance(text, str):
        text = str(text) if text is not None else ""
    cleaned = _CONTROL_CHARS.sub(" ", text)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
    return cleaned


@dataclass(frozen=True)
class NormalizedEvent:
    """Common detection contract matching security_logs.range_events."""

    event_id: str
    event_time: datetime
    source: str
    source_host: str
    zone: str = ""
    request_id: str = ""
    flow_id: str = ""
    trace_id: str = ""
    src: str = ""
    src_port: int = 0
    dst: str = ""
    dst_port: int = 0
    proto: str = ""
    principal: str = ""
    action: str = ""
    outcome: Outcome = "unknown"
    bytes_in: int = 0
    bytes_out: int = 0
    evidence: str = ""
    schema_version: str = "1"
    parser_version: str = ""
    ingest_time: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_row(self) -> dict[str, object]:
        """Serialize to an insert-ready dict (datetimes as UTC-aware values)."""
        return {
            "event_id": self.event_id,
            "event_time": self.event_time,
            "ingest_time": self.ingest_time,
            "source": self.source,
            "source_host": self.source_host,
            "zone": self.zone,
            "request_id": self.request_id,
            "flow_id": self.flow_id,
            "trace_id": self.trace_id,
            "src": self.src,
            "src_port": self.src_port,
            "dst": self.dst,
            "dst_port": self.dst_port,
            "proto": self.proto,
            "principal": self.principal,
            "action": self.action,
            "outcome": self.outcome,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "evidence": self.evidence,
            "schema_version": self.schema_version,
            "parser_version": self.parser_version,
        }

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError("event_id must be set (generate it via make_event_id)")
        if not self.source:
            raise ValueError("source must be set")
        if not self.source_host:
            raise ValueError("source_host must be set")
        if self.event_time.tzinfo is None:
            raise ValueError("event_time must be timezone-aware (UTC)")
        if self.outcome not in ("success", "failure", "alert", "unknown"):
            raise ValueError(f"invalid outcome: {self.outcome!r}")
