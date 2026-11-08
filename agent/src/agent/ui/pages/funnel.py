"""Funnel / Analytics page: Sankey flow + supporting charts."""

from __future__ import annotations

from typing import Any

from nicegui import run, ui

from agent.db import get_reader
from agent.ui.charts import bar_option, funnel_option, sankey_option
from agent.ui.components import shell
from agent.ui.pages.common import require_auth
from agent.ui.queries import (
    funnel_counts,
    incidents_by_severity,
    sankey_flows,
    tokens_by_model,
)


@ui.page("/funnel")
@require_auth
async def funnel_page() -> None:
    shell("/funnel")

    with ui.row().classes("gap-3 px-4 items-center"):
        days_sel = ui.select({7: "7 days", 14: "14 days", 30: "30 days"}, value=7, label="Window")
    ui.label(
        "Flows: model → tool / guardrail → action (real links via request_id "
        "sources). Funnel shrinkage is not quality growth: TP/FP/NR are shown "
        "only where human labels exist."
    ).classes("text-xs text-orange px-4")

    sankey_chart = ui.echart({}).classes("w-full h-[420px] px-4")
    with ui.row().classes("w-full px-4 gap-4 flex-wrap"):
        funnel_chart = ui.echart({}).classes("w-[40rem] h-72")
        sev_chart = ui.echart({}).classes("w-[30rem] h-72")
        tokens_chart = ui.echart({}).classes("w-[40rem] h-72")

    def _set(chart: ui.echart, opts: dict[str, Any]) -> None:
        chart.options.clear()
        chart.options.update(opts)
        chart.update()

    async def refresh() -> None:
        days = int(days_sel.value)
        try:
            flows = await run.io_bound(sankey_flows, get_reader(), days)
            stages = await run.io_bound(funnel_counts, get_reader(), days)
            sev = await run.io_bound(incidents_by_severity, get_reader(), days)
            tokens = await run.io_bound(tokens_by_model, get_reader(), days)
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"analytics query failed: {exc}", color="negative")
            return
        _set(sankey_chart, sankey_option(flows["links"]))
        _set(funnel_chart, funnel_option(stages))
        _set(sev_chart, bar_option(sev, "severity", "n", "Incidents by severity"))
        _set(tokens_chart, bar_option(tokens, "model", "tokens", "Tokens by model"))

    days_sel.on_value_change(lambda _e: refresh())
    await refresh()
