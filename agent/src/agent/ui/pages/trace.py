"""Trace detail page: chronological waterfall + event table for one trace/session.

Built only from ClickHouse records (spec §5.2). Durations come from the
details payload where available (spend latency, guardrail duration, agent tool
latency); events without duration render as points. When the ID matches
nothing we say so explicitly instead of inventing links.
"""

from __future__ import annotations

import json
from typing import Any

from nicegui import run, ui

from agent.db import get_reader
from agent.ui.components import event_drawer, shell
from agent.ui.pages.common import require_auth
from agent.ui.queries import EventFilter, list_events


def _duration_ms(event: dict[str, Any]) -> float:
    try:
        details = json.loads(str(event.get("details_json", "{}") or "{}"))
    except json.JSONDecodeError:
        return 0.0
    for key in ("latency_ms", "duration_ms", "ttft_ms"):
        value = details.get(key)
        if value not in (None, ""):
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return 0.0


def _waterfall_option(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Stacked-bar waterfall: transparent offset + visible duration."""
    base = min(e["timestamp"] for e in events)
    labels = [
        f"{str(e['timestamp'])[11:23]} {e['source_table']} · {str(e['summary'])[:40]}"
        for e in events
    ]
    offsets, durations = [], []
    for e in reversed(events):
        offsets.append(int((e["timestamp"] - base).total_seconds() * 1000))
        durations.append(max(_duration_ms(e), 1))
    return {
        "tooltip": {
            "trigger": "axis",
            "formatter": "{b}",
        },
        "grid": {"containLabel": True, "left": 10},
        "xAxis": {"type": "value", "name": "ms"},
        "yAxis": {
            "type": "category",
            "data": list(reversed(labels)),
            "axisLabel": {"fontSize": 10},
        },
        "series": [
            {
                "type": "bar",
                "stack": "t",
                "data": offsets,
                "itemStyle": {"color": "transparent"},
                "emphasis": {"disabled": True},
                "tooltip": {"show": False},
            },
            {"type": "bar", "stack": "t", "data": durations, "itemStyle": {"color": "#5b8def"}},
        ],
    }


@ui.page("/trace")
@require_auth
async def trace_page(id: str = "") -> None:
    shell("/trace")

    with ui.row().classes("w-full max-w-[1400px] mx-auto gap-2 px-4 items-center"):
        id_input = ui.input("trace / session / request ID", value=id).classes("grow")
        load_btn = ui.button("Load", icon="search", color="primary").props("unelevated")

    container = ui.column().classes("w-full max-w-[1400px] mx-auto gap-3 px-4 pb-8")

    async def load() -> None:
        needle = (id_input.value or "").strip()
        container.clear()
        if not needle:
            return
        with container:
            ui.spinner(size="lg")
        flt = EventFilter(search=needle, limit=500)
        events = await run.io_bound(list_events, get_reader(), flt)
        events = sorted(events, key=lambda e: e["timestamp"])
        container.clear()
        with container:
            if not events:
                ui.label(f"No events for '{needle}' — nothing linked to this ID.").classes(
                    "text-orange"
                )
                return
            unlinked = all(not e.get("trace_id") and not e.get("session_id") for e in events)
            if unlinked:
                ui.label(
                    "unlinked: events share the ID but carry no trace/session correlation"
                ).classes("text-xs text-orange")
            ui.label(
                f"{len(events)} events · "
                f"{str(events[0]['timestamp'])[:19]} → "
                f"{str(events[-1]['timestamp'])[:19]} UTC"
            ).classes("text-sm")
            if len(events) > 1:
                ui.echart(_waterfall_option(events)).classes("w-full h-72")
            for e in events:
                with (
                    ui.card()
                    .classes("w-full p-2 cursor-pointer")
                    .on("click", lambda ev=e: event_drawer(ev)),
                    ui.row().classes("items-center gap-2 no-wrap"),
                ):
                    ui.label(str(e["timestamp"])[11:23]).classes("font-mono text-xs text-grey")
                    ui.badge(str(e["source_table"]), color="indigo").props("outline")
                    dur = _duration_ms(e)
                    if dur:
                        ui.badge(f"{dur:.0f} ms", color="secondary").props("outline")
                    ui.label(str(e["summary"])[:140]).classes("text-sm truncate")

    load_btn.on_click(load)
    id_input.on("keydown.enter", load)
    if id:
        await load()
