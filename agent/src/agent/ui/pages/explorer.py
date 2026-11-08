"""Unified Events page: Explorer with an optional Live mode.

One form for both experiences (spec §5.1/§5.2): same filters, same AG Grid.
Live mode switches the data path from server-side pagination to incremental
polling (watermark + 30 s overlap, dedup by event_id, 500-row ring buffer).
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from nicegui import run, ui

from agent.db import get_reader
from agent.ui.components import event_drawer, shell
from agent.ui.pages.common import require_auth
from agent.ui.queries import (
    DEFAULT_SOURCES,
    EventFilter,
    events_per_source,
    list_events,
    list_events_after,
)

_PAGE_SIZE = 100
_RING_LIMIT = 500
_REFRESH_SEC = 3.0
_OVERLAP_SEC = 30
_LIVE_LAG_SEC = 600  # live view trails real time by 10 minutes (ingestion settle)

_TABS: dict[str, tuple[str, ...]] = {
    "All events": DEFAULT_SOURCES,
    "LLM requests": ("llm_requests",),
    "Tool calls": ("tool_calls",),
    "Guardrails": ("guardrails",),
    "n8n workflows": (),  # no ingestion yet
    "Agent audit": ("agent_tool_calls",),
    "Host/System audit": ("host_audit",),
    "Incidents": ("incidents",),
}

_COLUMNS = [
    {"field": "timestamp", "headerName": "Time", "width": 190},
    {"field": "source_table", "headerName": "Source", "width": 160},
    {"field": "event_type", "headerName": "Type", "width": 110},
    {"field": "severity", "headerName": "Severity", "width": 95},
    {"field": "status", "headerName": "Status", "width": 95},
    {"field": "agent_id", "headerName": "Agent", "width": 120},
    {"field": "session_id", "headerName": "Session", "width": 140},
    {"field": "trace_id", "headerName": "Trace", "width": 140},
    {"field": "request_id", "headerName": "Request", "width": 140},
    {"field": "asset_key", "headerName": "Asset", "width": 140},
    {"field": "summary", "headerName": "Summary", "flex": 1},
]
_ROW_FIELDS: list[str] = [str(c["field"]) for c in _COLUMNS] + ["event_id"]

_RANGES = {"15 min": 15, "1 hour": 60, "6 hours": 360, "24 hours": 1440, "7 days": 10080}


def _row(event: dict[str, Any]) -> dict[str, str]:
    return {k: ("" if event.get(k) is None else str(event.get(k, ""))) for k in _ROW_FIELDS}


def build_events_page(
    default_live: bool, initial_search: str = "", initial_minutes: int = 0
) -> None:
    shell("/explorer")
    if initial_minutes > 0:
        default_live = False

    state: dict[str, Any] = {
        "offset": 0,
        "events": {},  # event_id -> full event for the drawer
        "rows": [],  # grid rows, newest first
        "live": default_live,
        "paused": False,
        "watermark": datetime.now(UTC),
        "new_while_paused": 0,
        "has_next": False,
    }

    # --- filter bar ---------------------------------------------------------
    with ui.row().classes("w-full gap-3 px-4 items-center flex-wrap"):
        live_sw = ui.switch("Live", value=default_live)
        pause_btn = ui.button("Pause", icon="pause").props("dense flat")
        paused_badge = ui.badge("0 new", color="orange").props("outline")
        paused_badge.visible = False
        range_sel = ui.select(list(_RANGES), value="1 hour", label="Time range")
        if initial_minutes > 0:
            closest = min(_RANGES, key=lambda lbl: abs(_RANGES[lbl] - initial_minutes))
            range_sel.value = closest
        status = ui.input("Status").classes("w-28")
        model = ui.input("Model").classes("w-40")
        search_in = ui.input("request/trace/session/asset ID", value=initial_search).classes("w-64")
        export_btn = ui.button("CSV", icon="download").props("dense flat")
        ui.label("Server-side filters; grid quick-filter searches the loaded page only.").classes(
            "text-xs text-grey"
        )

    with ui.row().classes("gap-3 px-4 flex-wrap") as band:
        pass

    tabs = ui.tabs().classes("w-full px-4")
    with tabs:
        for name in _TABS:
            ui.tab(name)

    grid = ui.aggrid(
        {
            "columnDefs": _COLUMNS,
            "rowData": [],
            "defaultColDef": {"sortable": True, "filter": True, "resizable": True},
            "pagination": False,
            "suppressCellFocus": True,
            "animateRows": False,
        }
    ).classes("w-full h-[calc(100vh-290px)]")
    grid.on("cellClicked", lambda e: _open(e))

    with ui.row().classes("gap-2 px-4 items-center") as pager:
        prev_btn = ui.button("Prev", icon="chevron_left").props("dense flat")
        page_label = ui.label("Page 1").classes("text-sm")
        next_btn = ui.button("Next", icon="chevron_right").props("dense flat")

    # --- helpers ------------------------------------------------------------
    def current_sources() -> tuple[str, ...]:
        return _TABS.get(str(tabs.value), DEFAULT_SOURCES)

    def base_filter() -> dict[str, Any]:
        return {
            "sources": current_sources(),
            "status": (status.value or "").strip(),
            "model": (model.value or "").strip(),
            "search": (search_in.value or "").strip(),
        }

    def render() -> None:
        grid.options["rowData"] = state["rows"]
        grid.update()

    def _open(e: Any) -> None:
        event = state["events"].get(str(e.args.get("data", {}).get("event_id", "")))
        if event:
            event_drawer(event)

    def set_mode_controls() -> None:
        live = state["live"]
        for el, show in ((pause_btn, live), (pager, not live), (range_sel, not live)):
            el.visible = show
        band.visible = live

    # --- explorer (server-side pagination) ----------------------------------
    async def load_page() -> None:
        minutes = _RANGES[str(range_sel.value)]
        flt = EventFilter(
            **base_filter(),
            time_from=datetime.now(UTC) - timedelta(minutes=minutes),
            limit=_PAGE_SIZE + 1 + state["offset"],
        )
        if not flt.sources:
            state["rows"] = []
            render()
            ui.notify("n8n workflow events are not ingested yet", color="grey")
            return
        try:
            events = await run.io_bound(list_events, get_reader(), flt)
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"query failed: {exc}", color="negative")
            return
        page = events[state["offset"] : state["offset"] + _PAGE_SIZE]
        state["events"] = {str(e["event_id"]): e for e in page}
        state["rows"] = [_row(e) for e in page]
        state["has_next"] = len(events) > state["offset"] + _PAGE_SIZE
        page_label.text = f"Page {state['offset'] // _PAGE_SIZE + 1}"
        render()

    # --- live (incremental polling) -----------------------------------------
    async def poll() -> None:
        if not state["live"]:
            return
        try:
            events = await run.io_bound(
                list_events_after,
                get_reader(),
                EventFilter(**base_filter(), limit=200),
                state["watermark"],
                _OVERLAP_SEC,
                _LIVE_LAG_SEC,
            )
            counts = await run.io_bound(events_per_source, get_reader(), 1)
        except Exception as exc:  # noqa: BLE001 — show, retry next tick
            ui.notify(f"poll failed: {exc}", color="warning")
            return
        band.clear()
        with band:
            ui.badge(f"live · {_LIVE_LAG_SEC // 60} min delay", color="orange").props("outline")
            for name, n in counts.items():
                ui.badge(f"{name}: {n}/min", color="primary" if n else "grey").props("outline")
        known = set(state["events"])
        fresh = [e for e in events if str(e["event_id"]) not in known]
        max_ts = max((e["timestamp"] for e in events), default=None)
        if max_ts is not None and max_ts > state["watermark"]:
            state["watermark"] = max_ts
        if not fresh:
            return
        if state["paused"]:
            state["new_while_paused"] += len(fresh)
            paused_badge.text = f"{state['new_while_paused']} new while paused"
            return
        merged = sorted(
            list(state["events"].values()) + fresh,
            key=lambda e: e["timestamp"],
            reverse=True,
        )[:_RING_LIMIT]
        state["events"] = {str(e["event_id"]): e for e in merged}
        state["rows"] = [_row(e) for e in merged]
        render()

    # --- wiring --------------------------------------------------------------
    async def reset(_e: Any = None) -> None:
        lag = timedelta(seconds=_LIVE_LAG_SEC) if state["live"] else timedelta(0)
        state.update(offset=0, events={}, rows=[], watermark=datetime.now(UTC) - lag)
        if state["live"]:
            await poll()
        else:
            await load_page()

    async def toggle_live(_e: Any = None) -> None:
        state["live"] = bool(live_sw.value)
        state["paused"] = False
        paused_badge.visible = False
        set_mode_controls()
        await reset()

    def toggle_pause() -> None:
        state["paused"] = not state["paused"]
        pause_btn.text = "Resume" if state["paused"] else "Pause"
        pause_btn.props(f"icon={'play_arrow' if state['paused'] else 'pause'}")
        paused_badge.visible = state["paused"]
        if not state["paused"]:
            state["new_while_paused"] = 0

    async def next_page() -> None:
        if state["has_next"]:
            state["offset"] += _PAGE_SIZE
            await load_page()

    async def prev_page() -> None:
        state["offset"] = max(0, state["offset"] - _PAGE_SIZE)
        await load_page()

    def export_csv() -> None:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=_ROW_FIELDS)
        writer.writeheader()
        writer.writerows(state["rows"])
        ui.download(buf.getvalue().encode(), "events.csv", "text/csv")

    live_sw.on_value_change(toggle_live)
    pause_btn.on_click(toggle_pause)
    prev_btn.on_click(prev_page)
    next_btn.on_click(next_page)
    export_btn.on_click(export_csv)
    tabs.on_value_change(reset)
    for control in (range_sel, status, model, search_in):
        control.on_value_change(reset)

    set_mode_controls()
    ui.timer(_REFRESH_SEC, poll)
    ui.timer(0.1, reset, once=True)


@ui.page("/")
@require_auth
def live_page() -> None:
    build_events_page(default_live=True)


@ui.page("/explorer")
@require_auth
async def explorer_page(search: str = "", minutes: int = 0) -> None:
    build_events_page(default_live=False, initial_search=search, initial_minutes=minutes)
