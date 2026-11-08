"""Rule and asset approval workflows for the UI (versioned, audited).

Approvals never mutate source data: a decision appends a new row version to
``rule_proposals`` / ``asset_proposals`` (ReplacingMergeTree by updated_at).
Actual promotion into ``alert_rules`` / ``assets`` stays with the existing
promoter code paths and their narrow privileges. Every decision is appended to
``security_logs.ui_audit``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from clickhouse_connect.driver import Client

logger = logging.getLogger(__name__)

_RULE_DECISIONS = ("approved", "rejected")
_ASSET_DECISIONS = ("approved", "rejected")
_RULE_EDITABLE = ("draft", "validated")


def _audit(writer: Client, kind: str, content: str, session_id: str = "", model: str = "") -> None:
    try:
        writer.insert(
            "security_logs.ui_audit",
            [(uuid.uuid4(), session_id, kind, "operator", content, model, datetime.now(UTC))],
            column_names=[
                "event_id",
                "session_id",
                "kind",
                "role",
                "content",
                "model",
                "created_at",
            ],
        )
    except Exception:  # noqa: BLE001
        logger.exception("ui audit write failed (%s)", kind)


def _get_rule(reader: Client, proposal_id: str) -> dict[str, Any] | None:
    return next(
        iter(
            reader.query(
                "SELECT * FROM security_logs.rule_proposals FINAL WHERE proposal_id = {pid:UUID}",
                parameters={"pid": proposal_id},
            ).named_results()
        ),
        None,
    )


def review_rule(
    reader: Client, writer: Client, proposal_id: str, decision: str, reason: str = ""
) -> None:
    """Approve or reject a rule proposal (new row version + audit)."""
    if decision not in _RULE_DECISIONS:
        raise ValueError(f"unknown decision: {decision}")
    if decision == "rejected" and not reason.strip():
        raise ValueError("reject requires a reason")
    proposal = _get_rule(reader, proposal_id)
    if proposal is None:
        raise ValueError("proposal not found")
    if proposal["status"] not in ("draft", "validated"):
        raise ValueError(f"proposal already {proposal['status']}")
    now = datetime.now(UTC)
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                uuid.UUID(proposal_id),
                str(proposal["proposed_query"]),
                str(proposal["rationale"]),
                float(proposal["hit_rate_sample"]),
                float(proposal["estimated_cost"]),
                decision,
                f"ui review: {reason}" if reason else "ui review",
                proposal["created_at"],
                now,
                now,
                "ui",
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
            "reviewed_at",
            "reviewed_by",
        ],
    )
    _audit(writer, "rule_review", f"{decision} rule {proposal_id}: {reason}")


def edit_rule(
    reader: Client,
    writer: Client,
    proposal_id: str,
    query: str,
    rationale: str,
) -> None:
    """Save operator edits to a draft/validated proposal (new version + audit).

    The edited query must pass the Validator; the version falls back to
    ``draft`` status so it re-enters the review pipeline.
    """
    from agent.validator import validate_sql

    proposal = _get_rule(reader, proposal_id)
    if proposal is None:
        raise ValueError("proposal not found")
    if proposal["status"] not in _RULE_EDITABLE:
        raise ValueError(f"only draft/validated proposals are editable, got {proposal['status']}")
    if not query.strip():
        raise ValueError("query must not be empty")
    ok, reason = validate_sql(query)
    if not ok:
        raise ValueError(f"Validator rejected the query: {reason}")
    now = datetime.now(UTC)
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                uuid.UUID(proposal_id),
                query.strip(),
                rationale.strip() or str(proposal["rationale"]),
                float(proposal["hit_rate_sample"]),
                float(proposal["estimated_cost"]),
                "draft",
                "edited in ui",
                proposal["created_at"],
                now,
                now,
                "ui",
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
            "reviewed_at",
            "reviewed_by",
        ],
    )
    _audit(writer, "rule_edit", f"edited rule {proposal_id}")


def promote_rule(
    reader: Client,
    writer: Client,
    promoter: Client,
    proposal_id: str,
    rule_name: str = "",
    check_interval: int = 60,
) -> str:
    """Promote a proposal into ``alert_rules`` (draft-to-work in one action).

    The query is re-validated, inserted via the narrow ``agent_promoter``
    account, and the proposal is versioned to ``promoted``. Returns the new
    ``rule_id``.
    """
    from agent.validator import extract_severity, validate_sql

    proposal = _get_rule(reader, proposal_id)
    if proposal is None:
        raise ValueError("proposal not found")
    if proposal["status"] not in (*_RULE_EDITABLE, "approved"):
        raise ValueError(f"cannot promote a {proposal['status']} proposal")
    query = str(proposal["proposed_query"])
    ok, reason = validate_sql(query)
    if not ok:
        raise ValueError(f"Validator rejected the query: {reason}")
    rationale_lines = [ln for ln in str(proposal["rationale"]).strip().splitlines() if ln]
    name = (rule_name.strip() or (rationale_lines[0] if rationale_lines else "proposed rule"))[:100]
    severity = extract_severity(query)
    rule_id = uuid.uuid4()
    promoter.insert(
        "security_logs.alert_rules",
        [(rule_id, name, query, severity, "periodic", check_interval, 1, "human")],
        column_names=[
            "rule_id",
            "rule_name",
            "query",
            "severity",
            "rule_kind",
            "check_interval",
            "is_active",
            "created_by",
        ],
    )
    now = datetime.now(UTC)
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                uuid.UUID(proposal_id),
                query,
                str(proposal["rationale"]),
                float(proposal["hit_rate_sample"]),
                float(proposal["estimated_cost"]),
                "promoted",
                f"promoted to alert_rules as {rule_id}",
                proposal["created_at"],
                now,
                now,
                "ui",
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
            "reviewed_at",
            "reviewed_by",
        ],
    )
    _audit(writer, "rule_promote", f"promoted rule {proposal_id} -> {rule_id} ({name})")
    return str(rule_id)


def copy_rule_to_draft(writer: Client, rule_id: str, rule_name: str, query: str) -> str:
    """Copy an active rule into the proposal pipeline as a fresh draft."""
    proposal_id = uuid.uuid4()
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                proposal_id,
                query,
                f"edit of active rule: {rule_name}",
                0.0,
                0.0,
                "draft",
                "copied from alert_rules for editing",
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
        ],
    )
    _audit(writer, "rule_copy", f"copied active rule {rule_id} to draft {proposal_id}")
    return str(proposal_id)


_ASSET_EDIT_ACTIONS = {"owner": "update_owner", "criticality": "update_criticality"}


def propose_asset_change(
    writer: Client, asset_key: str, field: str, value: str, current_attributes: str = ""
) -> str:
    """Propose an owner/criticality change for an inventory asset (draft proposal)."""
    import json

    if field not in _ASSET_EDIT_ACTIONS:
        raise ValueError(f"cannot edit asset field: {field}")
    if not value.strip():
        raise ValueError("value must not be empty")
    try:
        data = json.loads(current_attributes) if current_attributes.strip() else {}
        if not isinstance(data, dict):
            data = {}
    except json.JSONDecodeError:
        data = {}
    data[field] = value.strip()
    proposal_id = uuid.uuid4()
    now = datetime.now(UTC)
    writer.insert(
        "security_logs.asset_proposals",
        [
            (
                proposal_id,
                _ASSET_EDIT_ACTIONS[field],
                asset_key,
                json.dumps(data, ensure_ascii=False),
                f"ui edit: set {field} = {value.strip()}",
                1.0,
                "draft",
                now,
                now,
            )
        ],
        column_names=[
            "proposal_id",
            "action",
            "asset_key",
            "proposed_data",
            "rationale",
            "confidence",
            "status",
            "created_at",
            "updated_at",
        ],
    )
    _audit(writer, "asset_edit", f"proposed {field}={value.strip()} for {asset_key}")
    return str(proposal_id)


def _get_asset_proposal(reader: Client, proposal_id: str) -> dict[str, Any] | None:
    return next(
        iter(
            reader.query(
                "SELECT * FROM security_logs.asset_proposals FINAL WHERE proposal_id = {pid:UUID}",
                parameters={"pid": proposal_id},
            ).named_results()
        ),
        None,
    )


def review_asset(
    reader: Client, writer: Client, proposal_id: str, decision: str, reason: str = ""
) -> None:
    """Approve or reject an asset proposal (new row version + audit).

    Idempotent: an already decided proposal raises instead of creating a second
    promotion path. The Asset Promoter performs the actual inventory insert.
    """
    if decision not in _ASSET_DECISIONS:
        raise ValueError(f"unknown decision: {decision}")
    if decision == "rejected" and not reason.strip():
        raise ValueError("reject requires a reason")
    proposal = _get_asset_proposal(reader, proposal_id)
    if proposal is None:
        raise ValueError("proposal not found")
    if proposal["status"] != "draft":
        raise ValueError(f"proposal already {proposal['status']}")
    now = datetime.now(UTC)
    writer.insert(
        "security_logs.asset_proposals",
        [
            (
                uuid.UUID(proposal_id),
                str(proposal["action"]),
                str(proposal["asset_key"]),
                str(proposal["proposed_data"]),
                str(proposal["rationale"]),
                float(proposal["confidence"]),
                decision,
                proposal["created_at"],
                now,
                now,
            )
        ],
        column_names=[
            "proposal_id",
            "action",
            "asset_key",
            "proposed_data",
            "rationale",
            "confidence",
            "status",
            "created_at",
            "updated_at",
            "reviewed_at",
        ],
    )
    _audit(writer, "asset_review", f"{decision} asset {proposal['asset_key']}: {reason}")
