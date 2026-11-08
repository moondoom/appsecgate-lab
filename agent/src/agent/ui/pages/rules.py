"""Rules page: proposals pipeline and active rules, all actions in a right drawer.

The drawer is the single place for details, statistics (hits day/week/all,
last hit, 14-day chart), editing (draft/validated proposals), and lifecycle
actions (validate, test, save, promote to work, reject). Promotion inserts
into ``alert_rules`` via the narrow ``agent_promoter`` account; the UI never
mutates active rules in place.
"""

from __future__ import annotations

import asyncio
from typing import Any

from nicegui import run, ui

from agent.db import get_promoter, get_reader, get_writer
from agent.ui import actions, queries
from agent.ui.components import confirm_dialog, detail_drawer, drawer_header, shell
from agent.ui.pages.common import require_auth
from agent.validator import extract_severity, validate_sql

_STATUSES = ("draft", "validated", "approved", "promoted", "rejected")
_SEV_COLORS = {"critical": "red-9", "high": "red", "medium": "orange", "low": "blue"}


def _list_proposals(status: str) -> list[dict[str, Any]]:
    query = (
        "SELECT proposal_id, status, rationale, proposed_query, hit_rate_sample, "
        "estimated_cost, validation_log, created_at, updated_at, reviewed_by "
        "FROM security_logs.rule_proposals FINAL"
    )
    params = {}
    if status and status != "all":
        query += " WHERE status = {st:String}"
        params["st"] = status
    query += " ORDER BY updated_at DESC LIMIT 200"
    return list(get_reader().query(query, parameters=params).named_results())


def _list_active() -> list[dict[str, Any]]:
    return list(
        get_reader()
        .query(
            "SELECT r.rule_id, r.rule_name, r.query, r.severity, r.check_interval, "
            "r.is_active, r.created_by, r.last_evaluated, r.last_hit, "
            "countIf(i.triggered_at >= now() - INTERVAL 1 DAY) AS hits_day, "
            "countIf(i.triggered_at >= now() - INTERVAL 7 DAY) AS hits_week, "
            "count(i.triggered_at) AS hits_total "
            "FROM security_logs.alert_rules AS r "
            "LEFT JOIN security_logs.alert_incidents AS i ON i.rule_id = r.rule_id "
            "GROUP BY r.rule_id, r.rule_name, r.query, r.severity, r.check_interval, "
            "r.is_active, r.created_by, r.last_evaluated, r.last_hit "
            "ORDER BY r.is_active DESC, hits_week DESC, r.rule_name"
        )
        .named_results()
    )


def _to_row(record: dict[str, Any]) -> dict[str, str]:
    return {k: ("" if v is None else str(v)) for k, v in record.items()}


def _hits_chart(series: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "grid": {"left": 40, "right": 10, "top": 20, "bottom": 24},
        "xAxis": {"type": "category", "data": [p["day"][5:] for p in series]},
        "yAxis": {"type": "value", "minInterval": 1},
        "tooltip": {"trigger": "axis"},
        "series": [
            {
                "type": "bar",
                "data": [p["n"] for p in series],
                "itemStyle": {"color": "#5b8def"},
            }
        ],
    }


@ui.page("/rules")
@require_auth
def rules_page() -> None:
    shell("/rules")

    state: dict[str, Any] = {"proposals": {}, "active": {}}
    drawer = detail_drawer()

    async def refresh() -> None:
        try:
            proposals, active = await asyncio.gather(
                run.io_bound(_list_proposals, str(status_sel.value)),
                run.io_bound(_list_active),
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"query failed: {exc}", color="negative")
            return
        state["proposals"] = {str(r["proposal_id"]): r for r in proposals}
        state["active"] = {str(r["rule_id"]): r for r in active}
        prop_table.rows = [_to_row(r) for r in proposals]
        prop_table.update()
        active_table.rows = [_to_row(r) for r in active]
        active_table.update()

    async def _act(fn: Any, *args: Any, ok_msg: str) -> None:
        try:
            await run.io_bound(fn, *args)
            ui.notify(ok_msg, color="positive")
        except Exception as exc:  # noqa: BLE001
            ui.notify(str(exc), color="negative")
        await refresh()

    def _stat_chip(label: str, value: Any) -> None:
        with ui.column().classes("items-center gap-0"):
            ui.label(str(value)).classes("text-lg font-bold")
            ui.label(label).classes("text-[10px] text-grey-6 uppercase")

    # ---- proposal drawer -------------------------------------------------

    def open_proposal(pid: str) -> None:
        p = state["proposals"].get(pid)
        if not p:
            return
        editable = str(p["status"]) in ("draft", "validated")
        drawer.clear()
        drawer_header(drawer, "Rule proposal")
        with drawer:
            with ui.row().classes("gap-2 items-center"):
                ui.badge(str(p["status"])).props("outline")
                ui.label(str(pid)[:13] + "…").classes("text-xs text-grey-6 font-mono")
            if p.get("reviewed_by"):
                ui.label(f"reviewed by {p['reviewed_by']}").classes("text-xs text-grey-6")

            rationale = (
                ui.input("Rationale / rule name", value=str(p["rationale"]))
                .classes("w-full")
                .props("outlined dense dark")
            )
            sql_edit = ui.codemirror(
                str(p["proposed_query"]), language="SQL", theme="oneDark", line_wrapping=True
            ).classes("w-full border border-[#2c2c33] rounded")
            sql_edit.enabled = editable
            rationale.enabled = editable
            ui.label(f"severity from query: {extract_severity(str(p['proposed_query']))}").classes(
                "text-xs text-grey-6"
            )

            with ui.row().classes("gap-4 w-full"):
                _stat_chip("hit rate sample", f"{float(p['hit_rate_sample']):.3f}")
                _stat_chip("est. cost", f"{float(p['estimated_cost']):.1f}")
                _stat_chip("updated", str(p["updated_at"])[:16])
            if p.get("validation_log"):
                ui.label(str(p["validation_log"])).classes("text-xs text-grey-6")

            result_box = ui.column().classes("w-full")

            def validate() -> None:
                ok, reason = validate_sql(str(sql_edit.value))
                ui.notify(
                    "Validator: OK" if ok else f"Validator: {reason}",
                    color="positive" if ok else "negative",
                )

            async def test() -> None:
                try:
                    rows = await run.io_bound(
                        queries.run_validated_select, get_reader(), str(sql_edit.value), 100
                    )
                except Exception as exc:  # noqa: BLE001
                    ui.notify(f"test failed: {exc}", color="negative")
                    return
                result_box.clear()
                with result_box:
                    ui.label(f"{len(rows)} rows (limit 100)").classes("text-sm")
                    ui.json_editor({"rows": rows[:20]}).classes("w-full")

            with ui.row().classes("gap-2 flex-wrap"):
                ui.button("Validate", on_click=validate).props("dense outline")
                ui.button("Test (100 rows)", on_click=test).props("dense outline")
            if editable:
                with ui.row().classes("gap-2 flex-wrap"):
                    ui.button(
                        "Save edits",
                        icon="save",
                        on_click=lambda: asyncio.ensure_future(
                            _act(
                                actions.edit_rule,
                                get_reader(),
                                get_writer(),
                                pid,
                                str(sql_edit.value),
                                str(rationale.value),
                                ok_msg="Saved (back to draft)",
                            )
                        ),
                    ).props("dense")
                    ui.button(
                        "Promote to work",
                        icon="rocket_launch",
                        color="positive",
                        on_click=lambda: confirm_dialog(
                            "Promote this rule to work?",
                            "The query is validated and inserted into alert_rules "
                            "(active immediately).",
                            on_yes=lambda: asyncio.ensure_future(
                                _act(
                                    actions.promote_rule,
                                    get_reader(),
                                    get_writer(),
                                    get_promoter(),
                                    pid,
                                    ok_msg="Rule is live",
                                )
                            ),
                        ).open(),
                    ).props("dense unelevated")
            if str(p["status"]) in ("draft", "validated"):
                ui.button(
                    "Reject",
                    icon="block",
                    color="negative",
                    on_click=lambda: confirm_dialog(
                        "Reject rule proposal?",
                        "The proposal is versioned to 'rejected'.",
                        require_reason=True,
                        on_yes=lambda: asyncio.ensure_future(
                            _act(
                                actions.review_rule,
                                get_reader(),
                                get_writer(),
                                pid,
                                "rejected",
                                "rejected via ui",
                                ok_msg="Rejected",
                            )
                        ),
                    ).open(),
                ).props("dense flat")
        drawer.show()

    # ---- active rule drawer -----------------------------------------------

    async def open_active(rid: str) -> None:
        r = state["active"].get(rid)
        if not r:
            return
        try:
            stats, series, incidents = await asyncio.gather(
                run.io_bound(queries.rule_hit_stats, get_reader(), rid),
                run.io_bound(queries.rule_hit_series, get_reader(), rid, 14),
                run.io_bound(queries.rule_recent_incidents, get_reader(), rid, 10),
            )
        except Exception as exc:  # noqa: BLE001
            ui.notify(f"stats query failed: {exc}", color="negative")
            return
        drawer.clear()
        sev = str(r["severity"])
        drawer_header(drawer, str(r["rule_name"])[:80])
        with drawer:
            with ui.row().classes("gap-2 items-center"):
                ui.badge(sev or "n/a", color=_SEV_COLORS.get(sev, "grey"))
                ui.badge("active" if r["is_active"] else "inactive").props("outline")
                ui.label(f"every {r['check_interval']}s · by {r['created_by']}").classes(
                    "text-xs text-grey-6"
                )

            with ui.row().classes("gap-4 w-full"):
                _stat_chip("hits 24h", stats["day"])
                _stat_chip("hits 7d", stats["week"])
                _stat_chip("hits all", stats["total"])
                _stat_chip("last hit", str(stats["last_hit"] or "never")[:16])
            ui.echart(_hits_chart(series)).classes("w-full h-40")

            ui.label("Query").classes("text-xs text-grey-6")
            ui.code(str(r["query"]), language="sql").classes("w-full")
            ui.label(f"last evaluated: {r['last_evaluated'] or 'never'}").classes(
                "text-xs text-grey-6"
            )

            ui.label("Recent incidents").classes("text-xs text-grey-6")
            if incidents:
                for inc in incidents:
                    with ui.row().classes("gap-2 items-center w-full no-wrap"):
                        ui.label(str(inc["triggered_at"])[:19]).classes(
                            "text-xs text-grey font-mono"
                        )
                        inc_sev = str(inc["severity"])
                        ui.badge(inc_sev, color=_SEV_COLORS.get(inc_sev, "grey")).props("outline")
                        ui.label(f"value={inc['triggered_value']}").classes("text-xs")
                        ui.label(str(inc["disposition"])).classes("text-xs text-grey-6")
            else:
                ui.label("no incidents yet").classes("text-xs text-grey-6 italic")

            ui.separator()
            ui.label(
                "Active rules are immutable here (agent_promoter is INSERT-only). "
                "To change this rule, send an edited copy back to the proposal pipeline."
            ).classes("text-[11px] text-grey-6")
            ui.button(
                "Edit as new draft",
                icon="edit_note",
                on_click=lambda: asyncio.ensure_future(_copy_to_draft(r)),
            ).props("dense outline")
        drawer.show()

    async def _copy_to_draft(rule: dict[str, Any]) -> None:
        await _act(
            actions.copy_rule_to_draft,
            get_writer(),
            str(rule["rule_id"]),
            str(rule["rule_name"]),
            str(rule["query"]),
            ok_msg="Draft created — switch the filter to 'draft'",
        )

    # ---- main layout -------------------------------------------------------

    ui.label("Active rules").classes("text-h6 px-4 pt-2")
    active_table = ui.table(
        columns=[
            {"name": "rule_name", "label": "Rule", "field": "rule_name", "align": "left"},
            {"name": "severity", "label": "Sev", "field": "severity", "align": "left"},
            {"name": "hits_day", "label": "24h", "field": "hits_day", "align": "right"},
            {"name": "hits_week", "label": "7d", "field": "hits_week", "align": "right"},
            {"name": "hits_total", "label": "All", "field": "hits_total", "align": "right"},
            {"name": "last_hit", "label": "Last hit", "field": "last_hit", "align": "left"},
            {"name": "is_active", "label": "On", "field": "is_active", "align": "left"},
        ],
        rows=[],
        row_key="rule_id",
    ).classes("w-full px-4")
    active_table.on("rowClick", lambda e: open_active(str(e.args[1]["rule_id"])))

    with ui.row().classes("gap-3 px-4 pt-4 items-center"):
        ui.label("Proposals").classes("text-h6")
        status_sel = ui.select(["all", *_STATUSES], value="draft").props("dense outlined dark")

    prop_table = ui.table(
        columns=[
            {"name": "updated_at", "label": "Updated", "field": "updated_at", "align": "left"},
            {"name": "status", "label": "Status", "field": "status", "align": "left"},
            {
                "name": "rationale",
                "label": "Rationale",
                "field": "rationale",
                "align": "left",
                "style": "max-width: 40rem; overflow: hidden; "
                "text-overflow: ellipsis; white-space: nowrap",
            },
            {"name": "reviewed_by", "label": "By", "field": "reviewed_by", "align": "left"},
        ],
        rows=[],
        row_key="proposal_id",
    ).classes("w-full px-4")
    prop_table.on("rowClick", lambda e: open_proposal(str(e.args[1]["proposal_id"])))

    status_sel.on_value_change(lambda _e: refresh())
    ui.timer(0.1, refresh, once=True)
