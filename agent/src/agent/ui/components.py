"""Shared UI components: navigation, detail drawer, confirm dialog."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import run, ui

from agent.ui.queries import mask_details

NAV_ITEMS = (
    ("/explorer", "Explorer", "table_view"),
    ("/chat", "Chat", "chat"),
    ("/funnel", "Funnel", "filter_alt"),
    ("/models", "Models", "memory"),
    ("/jobs", "Jobs", "playlist_play"),
    ("/rules", "Rules", "gavel"),
    ("/assets", "Assets", "inventory_2"),
)

_SEVERITY_COLORS = {
    "critical": "red-9",
    "high": "red",
    "medium": "orange",
    "low": "blue",
    "": "grey",
}

_STATUS_COLORS = {
    "success": "green",
    "fail": "red",
    "failure": "red",
    "error": "red",
    "blocked": "red",
    "masked": "orange",
    "new": "orange",
}


TITLES = {path: label for path, label, _ in NAV_ITEMS}

# Drag the left edge (8px zone) of any right-side drawer to resize it; the
# width is persisted in localStorage and re-applied whenever a drawer opens.
# Quasar puts NiceGUI classes/styles on the inner .q-drawer__content, so all
# sizing targets the <aside> itself. Drawers are "overlay" drawers, so width
# changes never fight the page layout, and edge detection (not a child grip
# element) survives drawer.clear() calls that rebuild the content.
_DRAWER_RESIZE_JS = """<script>
(function () {
  const KEY = 'ui.drawerWidth';
  let dragging = false;
  const drawers = () => [...document.querySelectorAll('aside.q-drawer--right')];
  const applyWidth = (d) => {
    const w = localStorage.getItem(KEY) || Math.round(window.innerWidth / 3) + 'px';
    if (d.style.width !== w) d.style.width = w;
  };
  const isOpen = (d) => !(d.style.transform || '').includes('100%');
  new MutationObserver(() => {
    if (dragging) return;
    for (const d of drawers()) if (isOpen(d)) applyWidth(d);
  }).observe(document.body, {subtree: true, attributes: true, attributeFilter: ['style', 'class']});
  document.addEventListener('mousedown', (e) => {
    const d = e.target.closest('aside.q-drawer--right');
    if (!d || e.clientX - d.getBoundingClientRect().left > 8) return;
    e.preventDefault();
    dragging = true;
    const move = (ev) => {
      const w = Math.min(window.innerWidth * 0.9, Math.max(360, window.innerWidth - ev.clientX));
      d.style.width = w + 'px';
    };
    const up = () => {
      dragging = false;
      localStorage.setItem(KEY, d.style.width);
      document.removeEventListener('mousemove', move);
      document.removeEventListener('mouseup', up);
    };
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', up);
  });
})();
</script>"""


def detail_drawer(value: bool = False) -> ui.right_drawer:
    """Overlay right drawer, 1/3 of the viewport by default, resizable by its left edge.

    Width is managed by ``_DRAWER_RESIZE_JS`` on the <aside> itself; classes
    here land on the inner content wrapper (padding/gap only).
    """
    return ui.right_drawer(value=value).props("overlay bordered").classes("p-4 gap-3")


def drawer_header(drawer: ui.right_drawer, title: str) -> None:
    """Sticky header row with a visible close button (ESC alone is poor UX)."""
    with drawer, ui.row().classes("w-full items-center justify-between sticky top-0 z-10"):
        ui.label(title).classes("text-h6")
        ui.button(icon="close", on_click=drawer.hide).props("flat dense round color=grey-6")


def page_drawer(value: bool = True) -> ui.right_drawer:
    """Detail drawer that can be created from inside any event handler.

    NiceGUI requires drawers to be direct children of the page content, but
    click handlers run inside the slot of the clicked element — so the drawer
    is explicitly parented to the page content here.
    """
    from nicegui import context

    with context.client.content:
        return detail_drawer(value=value)


def shell(active: str) -> None:
    """Page chrome: theme, left sidebar navigation, slim header."""
    ui.add_head_html("""<style>
      body { background: #0d0d10; }
      .q-card { border-radius: 8px; background: #141418; border: 1px solid #232329; }
      .q-table { font-size: 13px; background: #0d0d10; }
      .q-drawer { background: #101014; border-right: 1px solid #232329; }
      .q-header { background: #0d0d10; border-bottom: 1px solid #232329; }
      code, .font-mono { font-family: 'JetBrains Mono', 'Fira Code', monospace; }
      .q-field--outlined .q-field__control:before { border-color: #2c2c33; }
      .q-drawer__content { overflow-y: auto !important; scrollbar-width: thin;
        scrollbar-color: #3a3a44 transparent; }
      .q-drawer__content::-webkit-scrollbar { width: 8px; }
      .q-drawer__content::-webkit-scrollbar-thumb { background: #3a3a44;
        border-radius: 4px; }
      .q-drawer__content::-webkit-scrollbar-track { background: transparent; }
    </style>""")
    ui.add_body_html(_DRAWER_RESIZE_JS)
    ui.colors(
        primary="#5b8def",
        secondary="#1a1a20",
        accent="#9c6dff",
        positive="#3fb950",
        negative="#f85149",
        warning="#d29922",
        info="#58a6ff",
    )

    with ui.left_drawer(value=True).classes("px-3 py-4 gap-1") as _drawer:
        with ui.row().classes("items-center gap-2 px-2 pb-4"):
            ui.label("🛡").classes("text-lg")
            ui.label("AppSecGate").classes("font-bold")
        ui.label("CONSOLE").classes("text-[10px] text-grey px-2 pb-1")
        for path, label, icon in NAV_ITEMS:
            btn = (
                ui.button(label, icon=icon, on_click=lambda p=path: ui.navigate.to(p))
                .props("flat dense no-caps align=left")
                .classes("w-full text-[13px] rounded-md px-2")
            )
            if path == active:
                btn.classes("bg-[#1d1d26] text-white")
            else:
                btn.classes("text-grey-5")
        ui.space()
        ui.button("Sign out", icon="logout", on_click=_logout).props(
            "flat dense no-caps align=left"
        ).classes("w-full text-grey-6 text-[13px]")

    with ui.header().classes("items-center px-6 py-2"):
        ui.label(TITLES.get(active, "")).classes("text-sm text-grey-5")


def _logout() -> None:
    from nicegui import app

    app.storage.user.clear()
    ui.navigate.to("/login")


def event_card(event: dict[str, Any], on_open: Callable[[dict[str, Any]], None]) -> None:
    """One Live Monitor event card."""
    ts = str(event.get("timestamp", ""))[:23]
    with (
        ui.card().classes("w-full p-2 cursor-pointer").on("click", lambda: on_open(event)),
        ui.row().classes("items-center gap-2 w-full no-wrap"),
    ):
        ui.label(ts).classes("text-xs text-grey font-mono")
        ui.badge(str(event.get("source_table", "")), color="indigo").props("outline")
        ui.badge(
            str(event.get("status", "")),
            color=_STATUS_COLORS.get(str(event.get("status", "")), "grey"),
        ).props("outline")
        severity = str(event.get("severity", ""))
        if severity:
            ui.badge(severity, color=_SEVERITY_COLORS.get(severity, "grey"))
        ui.label(str(event.get("summary", ""))[:160]).classes("text-sm truncate")


_TOOL_SPAN_SOURCES = {"events_tool_calls", "agent_tool_calls"}


def _span_duration_ms(event: dict[str, Any]) -> float:
    import json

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


def render_trace_timeline(events: list[dict[str, Any]]) -> None:
    """Chat-like scrollable span history; tool-call spans are highlighted."""
    tool_calls = sum(1 for e in events if e["source_table"] in _TOOL_SPAN_SOURCES)
    with ui.row().classes("gap-2 items-center w-full"):
        ui.label(f"{len(events)} spans").classes("text-xs text-grey-6")
        if tool_calls:
            ui.badge(f"{tool_calls} tool calls", color="deep-purple").props("outline dense")
    with ui.column().classes("w-full gap-1 max-h-96 overflow-y-auto pr-1"):
        for e in events:
            is_tool = e["source_table"] in _TOOL_SPAN_SOURCES
            style = (
                "border: 1px solid #9c6dff; background: #191524;"
                if is_tool
                else "border: 1px solid #232329; background: #141418;"
            )
            with ui.element("div").classes("w-full rounded-md px-2 py-1").style(style):
                with ui.row().classes("items-center gap-2 no-wrap"):
                    if is_tool:
                        ui.icon("build", size="xs").classes("text-deep-purple-4")
                    ui.label(str(e["timestamp"])[11:23]).classes("font-mono text-xs text-grey")
                    ui.badge(str(e["source_table"]), color="indigo").props("outline dense")
                    dur = _span_duration_ms(e)
                    if dur:
                        ui.badge(f"{dur:.0f} ms", color="secondary").props("outline dense")
                ui.label(str(e["summary"])[:200]).classes("text-xs break-all")


def open_trace_drawer(trace_id: str) -> None:
    """Right drawer with the full trace timeline (async-loaded)."""
    import asyncio

    drawer = page_drawer(value=True)
    drawer_header(drawer, f"Trace {trace_id[:16]}")
    with drawer:
        spinner = ui.spinner(size="lg")
        container = ui.column().classes("w-full gap-2")

    async def load() -> None:
        from agent.db import get_reader
        from agent.ui.queries import get_trace

        try:
            events = await run.io_bound(get_trace, get_reader(), trace_id)
        except Exception as exc:  # noqa: BLE001
            spinner.delete()
            with container:
                ui.label(f"trace query failed: {exc}").classes("text-red text-sm")
            return
        spinner.delete()
        with container:
            if not events:
                ui.label(f"No events for trace {trace_id}").classes("text-orange text-sm")
                return
            ui.label(
                f"{str(events[0]['timestamp'])[:19]} → {str(events[-1]['timestamp'])[:19]} UTC"
            ).classes("text-xs text-grey-6")
            render_trace_timeline(events)
            ui.button(
                "Open full trace page",
                icon="open_in_new",
                on_click=lambda: ui.navigate.to(f"/trace?id={trace_id}"),
            ).props("dense outline")

    asyncio.ensure_future(load())


def event_drawer(event: dict[str, Any]) -> None:
    """Right-side drawer: masked details + inline trace history + links."""
    details = mask_details(str(event.get("details_json", "{}") or "{}"))
    drawer = page_drawer(value=True)
    drawer_header(drawer, "Event details")
    with drawer:
        for key in (
            "event_id",
            "timestamp",
            "source_table",
            "source_host",
            "event_type",
            "status",
            "severity",
            "agent_id",
            "session_id",
            "trace_id",
            "request_id",
            "asset_key",
        ):
            value = str(event.get(key, "") or "n/a")
            with ui.row().classes("gap-2 items-baseline"):
                ui.label(key).classes("text-grey text-sm w-28")
                ui.label(value).classes("font-mono text-sm break-all")
        ui.label("details").classes("text-grey text-sm mt-2")
        ui.code(details, language="json").classes("w-full")

        trace_id = str(event.get("trace_id", "") or "")
        session_id = str(event.get("session_id", "") or "")
        if trace_id:
            with ui.expansion("Trace history", icon="account_tree", value=True).classes(
                "w-full mt-2"
            ):
                trace_box = ui.column().classes("w-full gap-2")
            _load_trace_inline(trace_box, trace_id)
        with ui.row().classes("gap-2 mt-2"):
            if trace_id:
                ui.button(
                    "Full trace page",
                    icon="open_in_new",
                    on_click=lambda t=trace_id: ui.navigate.to(f"/trace?id={t}"),
                ).props("dense outline")
            if session_id:
                ui.button(
                    "Open session",
                    on_click=lambda s=session_id: ui.navigate.to(f"/trace?id={s}"),
                ).props("dense outline")


def open_object_drawer(kind: str, object_id: str) -> None:
    """Right drawer with details of a referenced rule / asset / incident."""
    import asyncio

    drawer = page_drawer(value=True)
    drawer_header(drawer, f"{kind} · {object_id[:24]}")
    with drawer:
        spinner = ui.spinner(size="lg")
        container = ui.column().classes("w-full gap-2")

    async def load() -> None:
        from agent.db import get_reader
        from agent.ui.queries import get_object_details

        try:
            obj = await run.io_bound(get_object_details, get_reader(), kind, object_id)
        except Exception as exc:  # noqa: BLE001
            spinner.delete()
            with container:
                ui.label(f"query failed: {exc}").classes("text-red text-sm")
            return
        spinner.delete()
        with container:
            if obj is None:
                ui.label(f"{kind} {object_id} not found").classes("text-orange text-sm")
                return
            for key, value in obj.items():
                if key in ("query", "attributes", "context") or value is None:
                    continue
                with ui.row().classes("gap-2 items-baseline"):
                    ui.label(key).classes("text-grey text-sm w-32")
                    ui.label(str(value)).classes("text-sm break-all")
            for key, lang in (("query", "sql"), ("attributes", "json"), ("context", "json")):
                if obj.get(key):
                    ui.label(key).classes("text-grey text-sm mt-2")
                    ui.code(str(obj[key]), language=lang).classes("w-full")
            page = {"rule": "/rules", "asset": "/assets"}.get(kind)
            if page:
                ui.button(
                    "Open full page",
                    icon="open_in_new",
                    on_click=lambda p=page: ui.navigate.to(p),
                ).props("dense outline")

    asyncio.ensure_future(load())


def _load_trace_inline(container: ui.column, trace_id: str) -> None:
    """Fill a container with the trace timeline (async, for the event drawer)."""
    import asyncio

    with container:
        spinner = ui.spinner(size="sm")

    async def load() -> None:
        from agent.db import get_reader
        from agent.ui.queries import get_trace

        try:
            events = await run.io_bound(get_trace, get_reader(), trace_id)
        except Exception:  # noqa: BLE001
            events = []
        spinner.delete()
        if events:
            with container:
                render_trace_timeline(events)

    asyncio.ensure_future(load())


def confirm_dialog(
    title: str,
    text: str,
    on_yes: Callable[[], Any],
    require_reason: bool = False,
) -> ui.dialog:
    """Confirmation dialog with optional mandatory reason field."""
    with ui.dialog() as dialog, ui.card().classes("w-96"):
        ui.label(title).classes("text-h6")
        ui.label(text).classes("text-sm")
        reason = ui.input("Reason (required)" if require_reason else "Reason").classes("w-full")
        error = ui.label("").classes("text-red text-xs")

        def _yes() -> None:
            if require_reason and not (reason.value or "").strip():
                error.text = "Reason is required"
                return
            dialog.close()
            on_yes()

        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dialog.close).props("flat")
            ui.button("Confirm", color="negative", on_click=_yes).props("unelevated")
    return dialog
