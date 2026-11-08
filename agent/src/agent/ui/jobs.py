"""Job history and manual job execution for the UI.

History lives in the append-only table ``security_logs.job_runs`` (see
``clickhouse/init/30_ui.sql``). Manual runs execute in-process (asyncio task),
guarded by a per-kind lock so a job kind never runs twice concurrently —
including against the remote ``agent-observer``: starting agent jobs from a
local UI requires the remote observer to be stopped first (AGENTS.md).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from clickhouse_connect.driver import Client

logger = logging.getLogger(__name__)

JOB_KINDS = ("observe", "correlate", "propose", "approve-assets")

_JOB_COLUMNS = (
    "job_id",
    "job_type",
    "trigger",
    "requested_model",
    "effective_model",
    "started_at",
    "finished_at",
    "status",
    "counters",
    "error",
    "operator",
    "updated_at",
)

_locks: dict[str, asyncio.Lock] = {kind: asyncio.Lock() for kind in JOB_KINDS}


def is_running(kind: str) -> bool:
    lock = _locks.get(kind)
    return bool(lock and lock.locked())


def list_job_runs(reader: Client, limit: int = 50) -> list[dict[str, Any]]:
    """Newest job runs. Empty list when the table does not exist yet."""
    try:
        return list(
            reader.query(
                "SELECT * FROM security_logs.job_runs FINAL ORDER BY started_at DESC "
                "LIMIT {limit:UInt32}",
                parameters={"limit": max(1, min(limit, 500))},
            ).named_results()
        )
    except Exception as exc:  # noqa: BLE001 — table may not exist yet
        logger.warning("job_runs unavailable: %s", exc)
        return []


def _insert_run(writer: Client, row: dict[str, Any]) -> None:
    writer.insert(
        "security_logs.job_runs",
        [tuple(row[c] for c in _JOB_COLUMNS)],
        column_names=list(_JOB_COLUMNS),
    )


def _run_kind(kind: str) -> dict[str, Any]:
    """Execute one agent pass synchronously (called in a thread)."""
    from agent.db import get_asset_promoter, get_promoter, get_reader, get_writer

    if kind == "observe":
        from agent.observer.observer import run_once as observe_once

        return observe_once(get_reader(), get_writer())
    if kind == "correlate":
        from agent.correlator import run_once as correlate_once

        return correlate_once(get_reader(), get_promoter())
    if kind == "propose":
        from agent.rule_engine import run_once as propose_once

        return propose_once(get_reader(), get_writer())
    if kind == "approve-assets":
        from agent.asset_promoter import promote_once

        return promote_once(get_reader(), get_writer(), get_asset_promoter())
    raise ValueError(f"unknown job kind: {kind}")


async def start_job(
    kind: str,
    writer: Client,
    model: str = "",
    operator: str = "ui",
) -> str:
    """Start a job in the background; returns job_id. Raises if already running."""
    if kind not in JOB_KINDS:
        raise ValueError(f"unknown job kind: {kind}")
    lock = _locks[kind]
    if lock.locked():
        raise RuntimeError(f"job '{kind}' is already running")

    job_id = str(uuid.uuid4())
    started = datetime.now(UTC)
    _insert_run(
        writer,
        {
            "job_id": uuid.UUID(job_id),
            "job_type": kind,
            "trigger": "manual",
            "requested_model": model,
            "effective_model": "",
            "started_at": started,
            "finished_at": None,
            "status": "running",
            "counters": "{}",
            "error": "",
            "operator": operator,
            "updated_at": started,
        },
    )

    async def runner() -> None:
        async with lock:
            status, counters, error = "success", {}, ""
            try:
                counters = await asyncio.to_thread(_run_kind, kind)
                if counters.get("error"):
                    status, error = "error", str(counters["error"])
            except Exception as exc:  # noqa: BLE001 — record, never crash the UI
                status, error = "error", str(exc)[:500]
                logger.exception("job %s (%s) failed", job_id, kind)
            try:
                _insert_run(
                    writer,
                    {
                        "job_id": uuid.UUID(job_id),
                        "job_type": kind,
                        "trigger": "manual",
                        "requested_model": model,
                        "effective_model": model,
                        "started_at": started,
                        "finished_at": datetime.now(UTC),
                        "status": status,
                        "counters": json.dumps(counters, ensure_ascii=False, default=str),
                        "error": error,
                        "operator": operator,
                        "updated_at": datetime.now(UTC),
                    },
                )
            except Exception:  # noqa: BLE001
                logger.exception("job %s: failed to write finish record", job_id)

    asyncio.get_running_loop().create_task(runner())
    return job_id
