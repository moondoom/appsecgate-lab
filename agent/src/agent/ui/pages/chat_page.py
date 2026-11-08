"""Agent Chat page: streaming agent loop, markdown answers, inline charts.

Layout follows the reference console UX: scrollable message column, input box
pinned to the bottom with mode/model/session controls in its toolbar.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from nicegui import app, ui

from agent.db import get_reader, get_writer
from agent.ui.chat import MODES, build_image_part, run_chat
from agent.ui.components import (
    detail_drawer,
    drawer_header,
    open_object_drawer,
    open_trace_drawer,
    shell,
)
from agent.ui.pages.common import require_auth

_EXAMPLES = (
    "Why did errors grow in the last hour?",
    "Top models by tokens today — show a chart",
    "Which tools are called most? Plot a bar chart with pandas",
    "Draft a rule for repeated tool-call bursts",
)

_MODEL_LABELS = {
    "ask": "Ask",
    "analyze": "Analyze",
    "draft_rule": "Draft rule",
}


@ui.page("/chat")
@require_auth
async def chat_page(session: str = "") -> None:
    shell("/chat")

    if session:
        app.storage.user["chat_session"] = session
    if "chat_session" not in app.storage.user:
        app.storage.user["chat_session"] = str(uuid.uuid4())

    sessions_drawer = detail_drawer(value=False)

    # Full-height flex column: history grows and scrolls, input stays visible.
    layout = ui.column().classes("w-full h-[calc(100vh-60px)] flex flex-col flex-nowrap gap-0")
    layout.__enter__()
    messages_col = ui.column().classes(
        "w-full max-w-[780px] mx-auto gap-4 px-4 pt-4 pb-2 grow overflow-y-auto"
    )

    with ui.row().classes("w-full max-w-[780px] mx-auto px-4 items-center gap-2") as status_row:
        ui.spinner(size="sm").props("color=primary")
        status_label = ui.label("").classes("text-xs text-grey-5 italic")
    status_row.visible = False

    with ui.row().classes("w-full max-w-[780px] mx-auto px-4 pb-1 flex-wrap gap-1"):
        example_row = ui.row().classes("gap-1 flex-wrap")

    with (
        ui.column().classes("w-full max-w-[780px] mx-auto px-4 pb-3"),
        ui.column().classes(
            "w-full rounded-xl border border-[#2c2c33] bg-[#141418] px-3 pt-2 pb-1 gap-0"
        ),
    ):
        prompt = (
            ui.textarea(placeholder="Type a message…")
            .classes("w-full")
            .props("borderless dense dark autogrow rows=1 input-style='max-height: 160px'")
        )
        attach_row = ui.row().classes("w-full gap-2 flex-wrap")
        with ui.row().classes("w-full items-center gap-1"):
            mode = (
                ui.select({m: _MODEL_LABELS[m] for m in MODES}, value="ask")
                .props("borderless dense dark options-dense")
                .classes("w-28 text-xs")
            )
            initial_model = str(app.storage.user.get("chat_model", ""))
            model = (
                ui.select([initial_model] if initial_model else [], value=initial_model or None)
                .props(
                    "borderless dense dark options-dense use-input hide-selected "
                    "fill-input input-debounce=0"
                )
                .classes("max-w-56 text-xs")
            )

            (
                ui.upload(
                    on_upload=lambda e: _attach(e),
                    auto_upload=True,
                    max_file_size=5 * 1024 * 1024,
                )
                .props("accept='image/*' flat dense")
                .classes("hidden")
            )
            ui.button(
                icon="attach_file",
                on_click=lambda: ui.run_javascript(
                    "document.querySelector('.hidden input[type=file]').click()"
                ),
            ).props("flat dense round color=grey-6").tooltip("Attach image")

            def new_chat() -> None:
                app.storage.user["chat_session"] = str(uuid.uuid4())
                ui.navigate.to("/chat")

            ui.space()
            ui.button(icon="history", on_click=lambda: _open_sessions()).props(
                "flat dense round color=grey-6"
            ).tooltip("Past sessions")
            ui.chip(
                f"session {str(app.storage.user['chat_session'])[:8]}",
                icon="tag",
            ).props("outline dense text-color=grey-6")
            ui.button(icon="add", on_click=new_chat).props("flat dense round color=grey-6")
            send_btn = ui.button(icon="arrow_upward", color="primary").props(
                "round dense unelevated"
            )

    async def fill_models() -> None:
        from nicegui import run

        from agent.config import settings as _s
        from agent.ui.queries import list_models

        try:
            models = await run.io_bound(list_models, _s.litellm_base_url, _s.litellm_api_key)
            ids = [m["id"] for m in models]
            current = str(model.value or "")
            if current and current not in ids:
                ids.insert(0, current)
            model.options = ids
            if not model.value:
                model.value = _s.agent_model
            model.update()
        except Exception:  # noqa: BLE001 — leave free-text input
            pass

    with example_row:
        for example in _EXAMPLES:
            ui.button(example, on_click=lambda t=example: prompt.set_value(t)).props(
                "outline dense no-caps size=sm color=grey-6"
            )

    history: list[dict[str, str]] = []
    attachment: dict[str, Any] = {}

    async def restore_session() -> None:
        """Load a server-side session (ui_audit) into the visible history."""
        sid = str(app.storage.user["chat_session"])
        from nicegui import run

        from agent.ui.queries import chat_history

        try:
            rows = await run.io_bound(chat_history, get_reader(), sid)
        except Exception:  # noqa: BLE001 — an empty chat is fine
            return
        for row in rows:
            role, content = str(row["role"]), str(row["content"])
            if role == "user":
                add_user(content)
            elif role == "assistant":
                add_assistant_md(content)
            history.append({"role": role, "content": content})
        if rows:
            scroll_down()

    def _attach(e: Any) -> None:
        data = e.content.read()
        mime = str(getattr(e, "type", "") or "image/png")
        try:
            attachment["part"] = build_image_part(data, mime)
        except ValueError as exc:
            ui.notify(str(exc), color="negative")
            return
        attachment["data"] = data
        attach_row.clear()
        with attach_row, ui.row().classes("items-center gap-1"):
            ui.image(data).classes("h-12 rounded border border-[#2c2c33]")
            ui.button(icon="close", on_click=_clear_attachment).props(
                "flat dense round size=sm color=grey-6"
            )

    def _clear_attachment() -> None:
        attachment.clear()
        attach_row.clear()

    def add_user(text: str, image: bytes | None = None) -> None:
        with (
            messages_col,
            ui.row().classes("w-full justify-end"),
            ui.column().classes("items-end gap-1 max-w-[80%]"),
        ):
            if image is not None:
                ui.image(image).classes("max-h-48 rounded-lg")
            if text:
                ui.label(text).classes(
                    "bg-[#26262e] text-white rounded-lg px-3 py-2 whitespace-pre-wrap"
                )

    def add_assistant_md(text: str, meta: str = "") -> None:
        with messages_col, ui.column().classes("w-full gap-1 px-1"):
            ui.markdown(text).classes("w-full")
            if meta:
                ui.label(meta).classes("text-[11px] text-grey-6")

    class _StreamBubble:
        """Live-updating markdown bubble for streamed tokens."""

        def __init__(self) -> None:
            self.text = ""
            self.card: ui.element | None = None
            self.md: ui.markdown | None = None

        def open(self) -> None:
            with messages_col:
                card = ui.column().classes("w-full px-1")
                self.card = card
                with card:
                    self.md = ui.markdown("")

        def set(self, text: str) -> None:
            self.text = text
            if self.md is not None:
                self.md.content = text
                self.md.update()

        def discard(self) -> None:
            if self.card is not None:
                self.card.delete()
                self.card = None

    def add_step(event: dict[str, Any]) -> None:
        tool = str(event.get("tool", ""))
        label = f"⚙ {tool}"
        if event.get("rows") is not None:
            label += f" · {event['rows']} rows"
        if event.get("code"):
            first_line = str(event["code"]).strip().splitlines()[0][:60]
            label += f" · {first_line}"
        with (
            messages_col,
            ui.expansion(label, icon="terminal").classes("w-full text-xs text-grey-5"),
        ):
            if event.get("code"):
                ui.code(str(event["code"]), language="python").classes("w-full")
            if event.get("sql"):
                ui.code(str(event["sql"]), language="sql").classes("w-full")
            if event.get("stdout"):
                ui.code(str(event["stdout"]), language="text").classes("w-full")
            if event.get("result"):
                ui.markdown(str(event["result"]))
            if event.get("preview"):
                ui.code(
                    json.dumps(event["preview"], ensure_ascii=False, default=str, indent=2),
                    language="json",
                ).classes("w-full")
            if event.get("error"):
                ui.label(str(event["error"])).classes("text-red")

    def add_chart(options: dict[str, Any]) -> None:
        with messages_col:
            ui.echart(options).classes("w-full h-80")

    ref_icons = {
        "trace": "account_tree",
        "rule": "gavel",
        "asset": "inventory_2",
        "incident": "report",
        "range": "schedule",
    }

    def add_refs(refs: list[dict[str, Any]]) -> None:
        """Clickable object references attached to the agent's answer."""

        def _click(ref: dict[str, Any]) -> None:
            kind = ref["type"]
            if kind == "trace":
                open_trace_drawer(str(ref["id"]))
            elif kind == "range":
                ui.navigate.to(f"/explorer?minutes={int(ref['minutes'])}")
            else:
                open_object_drawer(kind, str(ref["id"]))

        with messages_col, ui.row().classes("gap-1 flex-wrap px-1"):
            for ref in refs:
                label = str(ref.get("label") or ref.get("id") or f"{ref['minutes']} min")
                ui.button(
                    label,
                    icon=ref_icons.get(ref["type"], "link"),
                    on_click=lambda r=ref: _click(r),
                ).props("outline dense no-caps size=sm color=primary")

    def _open_sessions() -> None:
        """Right drawer with server-side chat sessions (from ui_audit)."""
        import asyncio

        sessions_drawer.clear()
        drawer_header(sessions_drawer, "Chat sessions")
        with sessions_drawer:
            spinner = ui.spinner(size="sm")
        sessions_drawer.show()

        async def load() -> None:
            from nicegui import run

            from agent.ui.queries import chat_sessions

            try:
                rows = await run.io_bound(chat_sessions, get_reader())
            except Exception as exc:  # noqa: BLE001
                spinner.delete()
                with sessions_drawer:
                    ui.label(f"failed to load sessions: {exc}").classes("text-red text-sm")
                return
            spinner.delete()
            with sessions_drawer:
                if not rows:
                    ui.label("no past sessions").classes("text-xs text-grey-6 px-1 italic")
                for r in rows:
                    sid = str(r["session_id"])
                    first = str(r["first_msg"] or "")[:60]
                    with (
                        ui.card()
                        .classes("w-full p-2 cursor-pointer")
                        .on("click", lambda s=sid: ui.navigate.to(f"/chat?session={s}"))
                    ):
                        ui.label(first or "(empty)").classes("text-sm truncate")
                        ui.label(f"{r['msgs']} msgs · {str(r['last'])[:16]}").classes(
                            "text-xs text-grey-6"
                        )

        asyncio.ensure_future(load())

    def scroll_down() -> None:
        ui.run_javascript(
            "const el = document.querySelector('.overflow-y-auto');"
            "if (el) el.scrollTop = el.scrollHeight;"
        )

    async def send() -> None:
        text = (prompt.value or "").strip()
        if not text and not attachment:
            return
        prompt.set_value("")
        image = attachment.get("data")
        if attachment:
            content: str | list[dict[str, Any]] = [
                {"type": "text", "text": text or "Describe this image."},
                attachment["part"],
            ]
            _clear_attachment()
        else:
            content = text
        add_user(text, image)
        history.append({"role": "user", "content": text or "[image]"})
        send_btn.disable()
        status_label.text = "thinking…"
        status_row.visible = True
        answer, meta = "", ""
        bubble = _StreamBubble()
        try:
            stream = run_chat(
                get_reader(),
                get_writer(),
                str(app.storage.user["chat_session"]),
                content,
                str(mode.value),
                (model.value or "").strip(),
                history[:-1],
            )
            async for event in stream:
                kind = event.get("type")
                if kind == "status":
                    status_label.text = str(event["text"])
                    scroll_down()
                    continue
                if kind == "token":
                    status_label.text = "answering…"
                    if bubble.card is None:
                        bubble.open()
                    bubble.set(str(event["text"]))
                    scroll_down()
                    continue
                if kind == "tokens_discard":
                    bubble.discard()
                    continue
                if bubble.card is not None:
                    bubble.card.delete()
                    bubble.card = None
                if kind == "step":
                    add_step(event)
                elif kind == "chart":
                    add_chart(event["options"])
                elif kind == "refs":
                    add_refs(event["refs"])
                elif kind == "draft":
                    add_assistant_md(str(event["text"]))
                    if event.get("saved"):
                        ui.notify(
                            "Draft rule saved — review on the Rules page",
                            color="positive",
                        )
                elif kind == "answer":
                    answer = str(event["text"])
                    meta = (
                        f"model={event['model']} · steps={event['steps']} · {event['duration_s']}s"
                    )
                elif kind == "error":
                    answer = f"⚠ {event['text']}"
        except Exception as exc:  # noqa: BLE001
            answer = f"⚠ chat failed: {exc}"
        finally:
            send_btn.enable()
            status_row.visible = False
        if answer:
            if bubble.text.strip() and bubble.text.strip() == answer.strip():
                add_assistant_md(bubble.text, meta)
            else:
                add_assistant_md(answer, meta)
            history.append({"role": "assistant", "content": answer})
        scroll_down()

    send_btn.on_click(send)

    async def _enter(_: Any) -> None:
        await send()

    prompt.on(
        "keydown.enter",
        _enter,
        js_handler="(e) => { if (!e.shiftKey) { e.preventDefault(); emit(); } }",
    )
    ui.timer(0.1, fill_models, once=True)
    if session:
        ui.timer(0.2, restore_session, once=True)
    layout.__exit__(None, None)
