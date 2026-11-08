"""UI jobs: per-kind lock and run history."""

from __future__ import annotations

import asyncio
import time

import pytest

from agent.ui import jobs


class _FakeWriter:
    def __init__(self) -> None:
        self.rows: list[tuple] = []

    def insert(self, table: str, rows: list[tuple], column_names: list[str]) -> None:
        assert table == "security_logs.job_runs"
        self.rows.extend(rows)


def test_is_running_flag() -> None:
    assert not jobs.is_running("observe")
    assert not jobs.is_running("unknown")


def test_start_job_unknown_kind() -> None:
    with pytest.raises(ValueError, match="unknown job kind"):
        asyncio.run(jobs.start_job("nope", _FakeWriter()))


def test_job_lock_blocks_concurrent(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(kind: str) -> dict:
        time.sleep(0.3)  # slow job running in a worker thread
        return {"n": 1}

    monkeypatch.setattr(jobs, "_run_kind", fake_run)
    writer = _FakeWriter()

    async def scenario() -> None:
        job1 = await jobs.start_job("observe", writer)
        assert job1
        await asyncio.sleep(0)  # let the runner acquire the lock
        assert jobs.is_running("observe")
        with pytest.raises(RuntimeError, match="already running"):
            await jobs.start_job("observe", writer)
        job2 = await jobs.start_job("correlate", writer)  # another kind is free
        assert job2
        await asyncio.sleep(1.0)
        assert not jobs.is_running("observe")

    asyncio.run(scenario())
    # start + finish rows for both jobs
    assert len(writer.rows) == 4
    statuses = [row[7] for row in writer.rows]
    assert statuses.count("running") == 2
    assert statuses.count("success") == 2
