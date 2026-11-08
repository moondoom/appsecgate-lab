"""Jobs / Runs page: manual job cards with lock + run history."""

from __future__ import annotations

import asyncio

from nicegui import app, run, ui

from agent.db import get_reader, get_writer
from agent.ui import jobs
from agent.ui.components import confirm_dialog, shell
from agent.ui.pages.common import require_auth

_JOB_TITLES = {
    "observe": "Observer",
    "correlate": "Correlator",
    "propose": "Rule Engine",
    "approve-assets": "Asset Promoter",
}


@ui.page("/jobs")
@require_auth
def jobs_page() -> None:
    shell("/jobs")

    ui.label(
        "Manual runs execute in this UI process. Before starting agent jobs from "
        "a local UI, the remote agent-observer must be stopped (AGENTS.md)."
    ).classes("text-xs text-orange px-4")

    cards = ui.row().classes("w-full gap-4 px-4 flex-wrap")

    columns = [
        {"name": n, "label": lbl, "field": n, "align": "left"}
        for n, lbl in (
            ("started_at", "Started"),
            ("job_type", "Job"),
            ("trigger", "Trigger"),
            ("status", "Status"),
            ("requested_model", "Model"),
            ("counters", "Counters"),
            ("error", "Error"),
            ("operator", "Operator"),
        )
    ]
    table = ui.table(columns=columns, rows=[], row_key="job_id").classes("w-full px-4")

    async def refresh() -> None:
        rows = await run.io_bound(jobs.list_job_runs, get_reader(), 50)
        table.rows = [{k: ("" if v is None else str(v)) for k, v in row.items()} for row in rows]
        table.update()

    async def run_job(kind: str) -> None:
        try:
            job_id = await jobs.start_job(
                kind,
                get_writer(),
                model=str(app.storage.user.get("chat_model", "")),
            )
            ui.notify(f"started {kind} ({job_id[:8]}…)", color="positive")
        except RuntimeError as exc:
            ui.notify(str(exc), color="warning")
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"failed to start {kind}: {exc}", color="negative")
        await refresh()

    with cards:
        for kind in jobs.JOB_KINDS:
            with ui.card().classes("w-56"):
                ui.label(_JOB_TITLES.get(kind, kind)).classes("text-h6")

                def _run(k: str = kind) -> None:
                    dlg = confirm_dialog(
                        f"Run {_JOB_TITLES.get(k, k)} now?",
                        "The job runs in this UI process against the remote "
                        "ClickHouse/LiteLLM. Confirm the remote agent-observer "
                        "is stopped and you have approval for this run.",
                        on_yes=lambda: asyncio.ensure_future(run_job(k)),
                    )
                    dlg.open()

                ui.button(
                    "Run now",
                    icon="play_arrow",
                    on_click=_run,
                ).props("dense unelevated")

    ui.timer(5.0, refresh)
    ui.timer(0.1, refresh, once=True)
