"""UI actions: rule/asset review workflow (versioned writes, audit, idempotency)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from agent.ui import actions


class _FakeResult:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def named_results(self):
        return iter(self._rows)


class _FakeReader:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def query(self, sql: str, parameters=None):
        return _FakeResult(self._rows)


class _FakeWriter:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, list]] = []

    def insert(self, table: str, rows: list, column_names: list[str]) -> None:
        self.inserts.append((table, rows))


def _rule_row(status: str = "draft") -> dict:
    return {
        "proposal_id": uuid.uuid4(),
        "proposed_query": "SELECT 1 AS a, 'low' AS severity FROM security_logs.assets",
        "rationale": "test",
        "hit_rate_sample": 0.0,
        "estimated_cost": 0.0,
        "status": status,
        "validation_log": "",
        "created_at": datetime.now(UTC),
    }


def _asset_row(status: str = "draft") -> dict:
    return {
        "proposal_id": uuid.uuid4(),
        "action": "create",
        "asset_key": "host:web-1",
        "proposed_data": "{}",
        "rationale": "seen",
        "confidence": 0.5,
        "status": status,
        "created_at": datetime.now(UTC),
    }


def test_approve_rule_appends_version_and_audit() -> None:
    row = _rule_row()
    reader, writer = _FakeReader([row]), _FakeWriter()
    actions.review_rule(reader, writer, str(row["proposal_id"]), "approved")
    tables = [t for t, _ in writer.inserts]
    assert tables == ["security_logs.rule_proposals", "security_logs.ui_audit"]
    version_row = writer.inserts[0][1][0]
    cols_status_index = 5
    assert version_row[cols_status_index] == "approved"


def test_reject_rule_requires_reason() -> None:
    row = _rule_row()
    with pytest.raises(ValueError, match="reason"):
        actions.review_rule(
            _FakeReader([row]), _FakeWriter(), str(row["proposal_id"]), "rejected", ""
        )


def test_already_reviewed_rule_is_idempotent() -> None:
    row = _rule_row(status="approved")
    with pytest.raises(ValueError, match="already approved"):
        actions.review_rule(_FakeReader([row]), _FakeWriter(), str(row["proposal_id"]), "approved")


def test_rule_not_found() -> None:
    with pytest.raises(ValueError, match="not found"):
        actions.review_rule(_FakeReader([]), _FakeWriter(), str(uuid.uuid4()), "approved")


def test_approve_asset() -> None:
    row = _asset_row()
    reader, writer = _FakeReader([row]), _FakeWriter()
    actions.review_asset(reader, writer, str(row["proposal_id"]), "approved")
    tables = [t for t, _ in writer.inserts]
    assert tables == ["security_logs.asset_proposals", "security_logs.ui_audit"]


def test_reject_asset_requires_reason() -> None:
    row = _asset_row()
    with pytest.raises(ValueError, match="reason"):
        actions.review_asset(
            _FakeReader([row]), _FakeWriter(), str(row["proposal_id"]), "rejected", " "
        )


def test_asset_double_approval_blocked() -> None:
    row = _asset_row(status="approved")
    with pytest.raises(ValueError, match="already approved"):
        actions.review_asset(_FakeReader([row]), _FakeWriter(), str(row["proposal_id"]), "approved")


def test_edit_rule_versions_back_to_draft() -> None:
    row = _rule_row(status="validated")
    reader, writer = _FakeReader([row]), _FakeWriter()
    new_query = "SELECT 2 AS a, 'low' AS severity FROM security_logs.assets"
    actions.edit_rule(reader, writer, str(row["proposal_id"]), new_query, "new rationale")
    version = writer.inserts[0][1][0]
    assert writer.inserts[0][0] == "security_logs.rule_proposals"
    assert version[1] == new_query
    assert version[2] == "new rationale"
    assert version[5] == "draft"
    assert writer.inserts[1][0] == "security_logs.ui_audit"


def test_edit_rule_rejects_invalid_sql() -> None:
    row = _rule_row()
    with pytest.raises(ValueError, match="Validator"):
        actions.edit_rule(
            _FakeReader([row]), _FakeWriter(), str(row["proposal_id"]), "DROP TABLE x", "r"
        )


def test_edit_rule_blocks_promoted() -> None:
    row = _rule_row(status="promoted")
    with pytest.raises(ValueError, match="editable"):
        actions.edit_rule(
            _FakeReader([row]),
            _FakeWriter(),
            str(row["proposal_id"]),
            row["proposed_query"],
            "r",
        )


def test_promote_rule_inserts_alert_rule_and_versions() -> None:
    row = _rule_row(status="approved")
    reader, writer, promoter = _FakeReader([row]), _FakeWriter(), _FakeWriter()
    rule_id = actions.promote_rule(reader, writer, promoter, str(row["proposal_id"]))
    assert uuid.UUID(rule_id)
    assert promoter.inserts[0][0] == "security_logs.alert_rules"
    inserted = promoter.inserts[0][1][0]
    assert inserted[1] == "test"  # rule name falls back to rationale
    assert inserted[3] == "low"  # severity extracted from the query
    assert writer.inserts[0][1][0][5] == "promoted"


def test_promote_rule_validates_query() -> None:
    row = _rule_row()
    row["proposed_query"] = "SELECT remote('http://x', 'numbers', '1')"
    with pytest.raises(ValueError, match="Validator"):
        actions.promote_rule(
            _FakeReader([row]), _FakeWriter(), _FakeWriter(), str(row["proposal_id"])
        )


def test_copy_rule_to_draft() -> None:
    writer = _FakeWriter()
    pid = actions.copy_rule_to_draft(writer, str(uuid.uuid4()), "r1", "SELECT 1")
    assert uuid.UUID(pid)
    assert writer.inserts[0][0] == "security_logs.rule_proposals"
    assert writer.inserts[0][1][0][5] == "draft"
    assert writer.inserts[1][0] == "security_logs.ui_audit"


def test_propose_asset_change_owner() -> None:
    writer = _FakeWriter()
    pid = actions.propose_asset_change(writer, "host:web-1", "owner", "secops", '{"team": "it"}')
    assert uuid.UUID(pid)
    table, rows = writer.inserts[0]
    assert table == "security_logs.asset_proposals"
    row = rows[0]
    assert row[1] == "update_owner"
    assert row[2] == "host:web-1"
    assert '"owner": "secops"' in row[3]
    assert '"team": "it"' in row[3]  # existing attributes are preserved
    assert row[6] == "draft"
    assert writer.inserts[1][0] == "security_logs.ui_audit"


def test_propose_asset_change_bad_field() -> None:
    with pytest.raises(ValueError, match="cannot edit"):
        actions.propose_asset_change(_FakeWriter(), "host:x", "asset_type", "model")


def test_propose_asset_change_empty_value() -> None:
    with pytest.raises(ValueError, match="empty"):
        actions.propose_asset_change(_FakeWriter(), "host:x", "owner", "  ")
