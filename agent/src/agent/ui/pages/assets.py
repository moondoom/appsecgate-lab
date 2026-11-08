"""Assets page: inventory overview cards, proposals with confidence, history."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from nicegui import run, ui

from agent.db import get_reader, get_writer
from agent.ui import actions
from agent.ui.components import confirm_dialog, detail_drawer, drawer_header, shell
from agent.ui.pages.common import require_auth

_TYPE_COLORS = {
    "host": "blue",
    "model": "purple",
    "tool": "teal",
    "guardrail": "orange",
    "mcp_server": "cyan",
    "repo": "brown",
    "account": "pink",
}


def _query(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return list(get_reader().query(sql, parameters=params or {}).named_results())


def _pretty_json(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except (json.JSONDecodeError, TypeError):
        return raw


@ui.page("/assets")
@require_auth
def assets_page() -> None:
    shell("/assets")

    cards_row = ui.row().classes("w-full gap-4 px-4 flex-wrap")

    tabs = ui.tabs().classes("w-full px-4")
    with tabs:
        t_inv = ui.tab("Inventory")
        t_prop = ui.tab("Proposals")
        t_hist = ui.tab("Review history")
    panels = ui.tab_panels(tabs, value=t_prop).classes("w-full")
    tabs.value = t_prop  # initial load must land on Proposals, not a None value

    # --- Inventory: grouped by type, searchable ------------------------------
    with panels:
        with ui.tab_panel(t_inv):
            with ui.row().classes("w-full px-2 pb-2 items-center gap-3"):
                inv_search = ui.input("Search assets").classes("w-72")
                ui.label("Click a card for details").classes("text-xs text-grey")
            inv_grid = ui.element("div").classes(
                "w-full grid gap-3 px-2 grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
            )

        # --- Proposals: decision cards ---------------------------------------
        with ui.tab_panel(t_prop):
            prop_grid = ui.element("div").classes(
                "w-full grid gap-3 px-2 grid-cols-1 lg:grid-cols-2"
            )

        # --- Review history ---------------------------------------------------
        with ui.tab_panel(t_hist):
            hist_cols = [
                {"name": n, "label": lbl, "field": n, "align": "left"}
                for n, lbl in (
                    ("reviewed_at", "Reviewed"),
                    ("asset_key", "Asset"),
                    ("action", "Action"),
                    ("status", "Status"),
                    ("confidence", "Conf."),
                )
            ]
            hist_table = ui.table(columns=hist_cols, rows=[], row_key="asset_key").classes("w-full")

    state: dict[str, Any] = {"inventory": [], "proposals": {}}

    # --- summary cards --------------------------------------------------------
    async def load_summary() -> None:
        try:
            by_type = await run.io_bound(
                _query,
                "SELECT asset_type, count() AS n FROM security_logs.assets FINAL "
                "WHERE is_active = 1 GROUP BY asset_type ORDER BY n DESC",
            )
            pending = await run.io_bound(
                _query,
                "SELECT count() AS n, countIf(confidence >= 0.9) AS auto "
                "FROM security_logs.asset_proposals FINAL WHERE status = 'draft'",
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"assets summary failed: {exc}", color="negative")
            return
        cards_row.clear()
        with cards_row:
            total = sum(int(r["n"]) for r in by_type)
            with ui.card().classes("p-3 min-w-36"):
                ui.label(str(total)).classes("text-h5")
                ui.label("active assets").classes("text-xs text-grey")
            for r in by_type:
                color = _TYPE_COLORS.get(str(r["asset_type"]), "grey")
                with ui.card().classes("p-3 min-w-36"):
                    ui.label(str(r["n"])).classes(f"text-h5 text-{color}")
                    ui.label(str(r["asset_type"])).classes("text-xs text-grey")
            row = pending[0] if pending else {"n": 0, "auto": 0}
            with ui.card().classes("p-3 min-w-36"):
                ui.label(str(row["n"])).classes("text-h5 text-orange")
                ui.label(f"pending review ({row['auto']} auto-eligible)").classes(
                    "text-xs text-grey"
                )

    # --- inventory ------------------------------------------------------------
    def _asset_card(a: dict[str, Any]) -> None:
        color = _TYPE_COLORS.get(str(a["asset_type"]), "grey")
        with (
            ui.card()
            .classes("p-3 cursor-pointer hover:border")
            .on("click", lambda a=a: open_asset(a))
        ):
            with ui.row().classes("items-center gap-2 w-full no-wrap"):
                ui.badge(str(a["asset_type"]), color=color).props("outline")
                ui.label(str(a["display_name"])[:40]).classes("font-bold truncate")
            ui.label(str(a["asset_key"])).classes("text-xs text-grey font-mono truncate")
            with ui.row().classes("gap-3 text-xs mt-1"):
                ui.label(f"seen ×{a['observation_count']}")
                ui.label(str(a["last_seen"])[:16])
            with ui.row().classes("gap-1 mt-1"):
                crit = str(a["criticality"])
                if crit:
                    ui.badge(
                        crit,
                        color="red" if crit in ("high", "critical") else "grey",
                    ).props("outline dense")
                if str(a["owner"]):
                    ui.badge(str(a["owner"]), color="secondary").props("outline dense")

    def render_inventory() -> None:
        needle = (inv_search.value or "").lower()
        inv_grid.clear()
        with inv_grid:
            for a in state["inventory"]:
                if needle and needle not in (str(a["asset_key"]) + str(a["display_name"])).lower():
                    continue
                _asset_card(a)

    async def load_inventory() -> None:
        try:
            state["inventory"] = await run.io_bound(
                _query,
                "SELECT asset_key, asset_type, display_name, owner, criticality, "
                "attributes, observation_count, first_seen, last_seen "
                "FROM security_logs.assets FINAL WHERE is_active = 1 "
                "ORDER BY observation_count DESC LIMIT 500",
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"inventory query failed: {exc}", color="negative")
            return
        render_inventory()

    drawer = detail_drawer()

    def open_asset(a: dict[str, Any]) -> None:
        """Asset details in the right drawer, with owner/criticality editing."""
        drawer.clear()
        drawer_header(drawer, str(a["display_name"])[:60])
        with drawer:
            ui.label(str(a["asset_key"])).classes("text-xs text-grey font-mono break-all")
            with ui.row().classes("gap-2 flex-wrap"):
                ui.badge(str(a["asset_type"]), color=_TYPE_COLORS.get(str(a["asset_type"]), "grey"))
                ui.badge(f"×{a['observation_count']} observations", color="secondary").props(
                    "outline"
                )
                crit = str(a["criticality"])
                ui.badge(
                    f"criticality: {crit or 'n/a'}",
                    color="red" if crit in ("high", "critical") else "grey",
                ).props("outline")
            ui.label(
                f"first seen {str(a['first_seen'])[:19]} · last seen {str(a['last_seen'])[:19]}"
            ).classes("text-xs")

            ui.label("attributes").classes("text-grey text-sm mt-2")
            ui.code(_pretty_json(str(a["attributes"])), language="json").classes("w-full")

            ui.label("edit (goes to the proposal pipeline)").classes("text-grey text-sm mt-2")
            owner_in = ui.input("Owner", value=str(a["owner"] or "")).props("dense outlined dark")
            crit_options = ["", "low", "medium", "high", "critical"]
            if crit and crit not in crit_options:
                crit_options.append(crit)  # e.g. 'unknown' already stored on the asset
            crit_sel = ui.select(
                crit_options,
                value=crit or "",
                label="Criticality",
            ).props("dense outlined dark options-dense")

            async def save_edit(field: str, value: str) -> None:
                try:
                    await run.io_bound(
                        actions.propose_asset_change,
                        get_writer(),
                        str(a["asset_key"]),
                        field,
                        value,
                        str(a["attributes"] or ""),
                    )
                    ui.notify(f"{field} change proposed (draft)", color="positive")
                except Exception as exc:  # noqa: BLE001
                    ui.notify(str(exc), color="negative")

            with ui.row().classes("gap-2"):
                ui.button(
                    "Propose owner",
                    icon="person",
                    on_click=lambda: asyncio.ensure_future(
                        save_edit("owner", str(owner_in.value or ""))
                    ),
                ).props("dense outline")
                ui.button(
                    "Propose criticality",
                    icon="priority_high",
                    on_click=lambda: asyncio.ensure_future(
                        save_edit("criticality", str(crit_sel.value or ""))
                    ),
                ).props("dense outline")
            ui.separator()
            ui.button(
                "Open in Events",
                icon="search",
                on_click=lambda: ui.navigate.to(f"/explorer?search={a['asset_key']}"),
            ).props("dense")
        drawer.show()

    # --- proposals --------------------------------------------------------------
    def _proposal_card(p: dict[str, Any]) -> None:
        conf = float(p["confidence"])
        with (
            ui.card()
            .classes("p-3 w-full cursor-pointer hover:border")
            .on("click", lambda p=p: open_proposal(p))
        ):
            with ui.row().classes("items-center gap-2 w-full"):
                ui.badge(str(p["action"]), color="primary")
                ui.label(str(p["asset_key"])).classes("font-bold truncate")
                ui.space()
                ui.label(str(p["created_at"])[:16]).classes("text-xs text-grey")
            with ui.row().classes("items-center gap-2 w-full"):
                ui.linear_progress(value=conf, show_value=False).classes("w-40")
                ui.label(f"confidence {conf:.2f}").classes("text-xs")
                if conf >= 0.9:
                    ui.badge("auto-promote eligible", color="orange").props("dense")
            ui.label(str(p["rationale"])[:160]).classes("text-sm")

    def open_proposal(p: dict[str, Any]) -> None:
        """Proposal review in the right drawer: details + approve/reject."""
        pid = str(p["proposal_id"])
        conf = float(p["confidence"])
        drawer.clear()
        drawer_header(drawer, f"{p['action']} · {str(p['asset_key'])[:40]}")
        with drawer:
            with ui.row().classes("items-center gap-2"):
                ui.linear_progress(value=conf, show_value=False).classes("w-40")
                ui.label(f"confidence {conf:.2f}").classes("text-xs")
                if conf >= 0.9:
                    ui.badge("auto-promote eligible", color="orange").props("dense")
            ui.label(str(p["rationale"])).classes("text-sm")
            ui.label("proposed data").classes("text-grey text-sm mt-2")
            ui.code(_pretty_json(str(p["proposed_data"])), language="json").classes("w-full")

            with ui.row().classes("gap-2 mt-2"):
                ui.button(
                    "Approve",
                    color="positive",
                    icon="check",
                    on_click=lambda: confirm_dialog(
                        f"Approve {p['asset_key']}?",
                        "New 'approved' version; the Asset Promoter performs "
                        "the actual inventory write.",
                        on_yes=lambda: asyncio.ensure_future(decide(pid, "approved", "")),
                    ).open(),
                ).props("dense unelevated")
                ui.button(
                    "Reject",
                    color="negative",
                    icon="close",
                    on_click=lambda: confirm_dialog(
                        f"Reject {p['asset_key']}?",
                        "The proposal is versioned to 'rejected'.",
                        require_reason=True,
                        on_yes=lambda: asyncio.ensure_future(
                            decide(pid, "rejected", "rejected via ui")
                        ),
                    ).open(),
                ).props("dense flat")
            ui.separator()
            ui.button(
                "Open in Events",
                icon="search",
                on_click=lambda: ui.navigate.to(f"/explorer?search={p['asset_key']}"),
            ).props("dense outline")
        drawer.show()

    async def load_proposals() -> None:
        try:
            rows = await run.io_bound(
                _query,
                "SELECT proposal_id, asset_key, action, confidence, status, "
                "created_at, proposed_data, rationale "
                "FROM security_logs.asset_proposals FINAL "
                "WHERE status = 'draft' ORDER BY confidence DESC, created_at DESC "
                "LIMIT 200",
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"proposals query failed: {exc}", color="negative")
            return
        state["proposals"] = {str(r["proposal_id"]): r for r in rows}
        prop_grid.clear()
        with prop_grid:
            if not rows:
                ui.label("No pending proposals — inventory is up to date.").classes(
                    "text-grey px-2"
                )
            for r in rows:
                _proposal_card(r)

    async def load_history() -> None:
        try:
            rows = await run.io_bound(
                _query,
                "SELECT asset_key, action, status, confidence, reviewed_at "
                "FROM security_logs.asset_proposals FINAL "
                "WHERE status != 'draft' AND reviewed_at IS NOT NULL "
                "ORDER BY reviewed_at DESC LIMIT 500",
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"history query failed: {exc}", color="negative")
            return
        hist_table.rows = [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in rows]
        hist_table.update()

    async def decide(pid: str, decision: str, reason: str) -> None:
        try:
            await run.io_bound(
                actions.review_asset, get_reader(), get_writer(), pid, decision, reason
            )
            ui.notify(f"{decision}: {pid[:8]}…", color="positive")
        except Exception as exc:  # noqa: BLE001
            ui.notify(str(exc), color="negative")
        await load_proposals()
        await load_history()
        await load_summary()

    inv_search.on_value_change(lambda _e: render_inventory())
    tabs.on_value_change(lambda _e: asyncio.ensure_future(_reload()))

    async def _reload() -> None:
        await load_summary()
        # tabs.value is a Tab element initially, but a plain name string after
        # the user clicks — compare by name either way.
        v = tabs.value
        name = str(v.props["name"]) if hasattr(v, "props") else str(v or "")
        if name == "Inventory":
            await load_inventory()
        elif name == "Proposals":
            await load_proposals()
        else:
            await load_history()

    ui.timer(0.1, _reload, once=True)
