"""Agent chat v2: Ask / Analyze / Draft-rule modes with a multi-step agent loop.

The LLM answers from context and may chain read-only tools (up to
``_MAX_STEPS`` per turn); every step is streamed to the UI as it happens:

* ``{"query": "SELECT ..."}``   — Validator-checked read-only SELECT, hard row
  limit; the result feeds the next step.
* ``{"python": "...", "query": "SELECT ..."}`` — run the validated SELECT into a
  pandas DataFrame ``df`` and execute the snippet server-side with a restricted
  namespace (``pd``, ``df``, ``json``; no imports, no dunder access). The
  snippet may set ``result`` (text/markdown) and ``chart`` (ECharts option).
* ``{"chart": {...}}``          — render an ECharts option built by the model.
* ``{"draft_rule": {...}}``     — (Draft-rule mode only) validated SQL saved as
  a ``draft`` rule proposal; the chat never activates rules.
* ``{"answer": "..."}``         — final answer (markdown).

Chat audit is appended to ``security_logs.ui_audit`` with redacted content.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
from clickhouse_connect.driver import Client

from agent.config import settings
from agent.validator import validate_sql

logger = logging.getLogger(__name__)

MODES = ("ask", "analyze", "draft_rule")

_LLM_TIMEOUT_SEC = 180.0
_MAX_STEPS = 8
_MAX_TOOL_ROWS = 500
_MAX_TOOL_RESULT_CHARS = 8000
_MAX_MESSAGE_CHARS = 8000
_MAX_CODE_CHARS = 4000

_TABLES = """- security_logs.spend_logs_extended (timestamp, request_id, trace_id, model,
  user_id, status, cost, prompt_tokens, completion_tokens, total_tokens,
  ttft_ms, error_str, tool_calls_count, guardrails_count) — live LLM traffic,
  usually the most populated table
- security_logs.events_tool_calls (timestamp, request_id, model, tool_name,
  arguments, status)
- security_logs.events_guardrails (timestamp, request_id, model,
  guardrail_name, action, status, entity_types)
- security_logs.agent_tool_calls (timestamp, trace_id, session_id, agent_name,
  tool_name, status, latency_ms)
- security_logs.audit_events (timestamp, source_host, type, exe, success)
- security_logs.alert_incidents (rule_id, rule_name, severity, triggered_at,
  disposition) — may be empty if the correlator has not fired
- security_logs.alert_rules, security_logs.rule_proposals (status: draft /
  validated / approved / promoted / rejected)
- security_logs.assets, security_logs.asset_proposals (status: draft /
  approved / rejected / promoted)"""

_SYSTEM = f"""You are the AppSecGate operator assistant with read-only access to a \
ClickHouse SIEM.

Tables (name — key columns):
{_TABLES}

Work in steps: to use a tool reply with ONLY one JSON object, then you receive \
the tool result and continue. You may use up to {_MAX_STEPS} tool steps; after \
the last one you MUST give the final answer. The final answer is plain \
markdown, NOT a JSON object.

Tools:
{{"query": "SELECT ..."}} — read-only SELECT (single statement, fully qualified \
security_logs.*/system.* tables, no file/url/s3/remote functions)
{{"python": "<pandas code>", "query": "SELECT ..."}} — runs the SELECT into a \
pandas DataFrame `df`, then executes your code server-side. Available: pd, df, \
json. No imports. Set `result` (str, markdown) to describe findings and/or \
`chart` (dict with an Apache ECharts option) to visualize.
{{"chart": {{...}}}} — render an Apache ECharts option you built from a \
previous tool result
{{"draft_rule": {{"rationale": "...", "query": "SELECT ..."}}}} — propose a \
detection rule draft (only when asked to draft a rule; the SELECT must include \
'high'|'medium'|'low' AS severity, triggered_value and context)

References: when your final answer mentions a specific trace, rule, asset, \
incident or a time range worth inspecting, return the final answer as \
{{"answer": "<markdown>", "refs": [{{"type": "trace"|"rule"|"asset"|\
"incident", "id": "<id>", "label": "<short label>"}}]}}. For a time range use \
{{"type": "range", "minutes": 60, "label": "..."}} — it opens the Explorer \
filtered to that window. Only reference IDs you actually saw in tool results.

Never invent data: if you need numbers, run a query first. For "statistics" or \
overview questions, query spend_logs_extended and events_tool_calls first — \
they hold the live traffic; alert_incidents may legitimately be empty. Keep \
SQL simple: plain SELECT / GROUP BY / ORDER BY / LIMIT with a time filter like \
`timestamp >= now() - INTERVAL 1 HOUR`. Answer in the user's language."""

_SAFE_BUILTINS = (
    "abs",
    "all",
    "any",
    "bool",
    "dict",
    "enumerate",
    "filter",
    "float",
    "int",
    "len",
    "list",
    "map",
    "max",
    "min",
    "print",
    "range",
    "repr",
    "round",
    "set",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
)


def _redact(text: str) -> str:
    """Cheap redaction for chat audit: truncate, drop lines with obvious secrets."""
    lines = [
        ln
        for ln in text.splitlines()
        if "bearer " not in ln.lower() and "sk-" not in ln and "password" not in ln.lower()
    ]
    return "\n".join(lines)[:_MAX_TOOL_RESULT_CHARS]


async def _stream_llm(
    messages: list[dict[str, Any]],
    model: str,
    meta: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Stream LiteLLM chat completion deltas (SSE).

    Only ``delta.content`` is yielded; ``reasoning_content`` (deepseek-style
    chain-of-thought) is skipped so it never leaks into the visible answer.
    ``meta["finish_reason"]`` is filled with the terminal finish reason.
    """
    url = f"{settings.litellm_base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 8192,
        "stream": True,
    }
    headers = {"Authorization": f"Bearer {settings.litellm_api_key}"}
    finish_reason = ""
    async with (
        httpx.AsyncClient(timeout=_LLM_TIMEOUT_SEC) as client,
        client.stream("POST", url, json=payload, headers=headers) as resp,
    ):
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(chunk.get("error"), dict | str):
                raise RuntimeError(f"LLM stream error: {chunk['error']}")
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])
            delta = choice.get("delta") or {}
            text = delta.get("content") or ""
            if text:
                yield str(text)
    if meta is not None:
        meta["finish_reason"] = finish_reason


# Ollama reasoning models (gemma/qwen GGUF) inline their chain-of-thought into
# content between "<|channel>thought" and "<channel|>" markers. The "$" branch
# also hides a still-streaming, not-yet-closed thought block.
_THOUGHT_RE = re.compile(r"<\|channel>.*?(?:<channel\|>|$)", re.DOTALL)


def _strip_thought(text: str) -> str:
    """Remove inline reasoning channels from streamed/model text."""
    return _THOUGHT_RE.sub("", text).lstrip()


def _parse_directive(text: str) -> dict[str, Any] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


_REF_TYPES = ("trace", "rule", "asset", "incident", "range")


def _parse_refs(raw: Any) -> list[dict[str, Any]]:
    """Validate refs attached to a final-answer directive (max 6, sane types)."""
    if not isinstance(raw, list):
        return []
    refs = []
    for item in raw[:6]:
        if not isinstance(item, dict) or item.get("type") not in _REF_TYPES:
            continue
        ref: dict[str, Any] = {"type": item["type"], "label": str(item.get("label", ""))[:80]}
        if item["type"] == "range":
            try:
                ref["minutes"] = max(1, min(int(item.get("minutes", 60)), 10080))
            except (TypeError, ValueError):
                continue
        else:
            ref_id = str(item.get("id", "")).strip()
            if not ref_id:
                continue
            ref["id"] = ref_id
        refs.append(ref)
    return refs


def _audit(writer: Client, session_id: str, role: str, content: str, model: str) -> None:
    try:
        writer.insert(
            "security_logs.ui_audit",
            [(uuid.uuid4(), session_id, "chat", role, _redact(content), model, datetime.now(UTC))],
            column_names=[
                "event_id",
                "session_id",
                "kind",
                "role",
                "content",
                "model",
                "created_at",
            ],
        )
    except Exception:  # noqa: BLE001 — audit failure must not break the chat
        logger.exception("chat: audit write failed")


def run_python(code: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute a pandas snippet server-side against the query result ``df``.

    Restricted namespace (no imports, no dunder access); lab tool, not a
    sandbox boundary. Returns stdout, ``result`` and optional ``chart``.
    """
    import pandas as pd

    if len(code) > _MAX_CODE_CHARS:
        return {"error": "code too long"}
    lowered = code.lower()
    if "import" in lowered or "__" in code or "open(" in lowered or "exec(" in lowered:
        return {"error": "imports, dunder access and open/exec are not allowed"}

    import builtins

    safe = {name: getattr(builtins, name) for name in _SAFE_BUILTINS}
    df = pd.DataFrame(rows)
    namespace: dict[str, Any] = {
        "__builtins__": safe,
        "pd": pd,
        "df": df,
        "json": json,
        "result": None,
        "chart": None,
    }
    stdout = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout):
            exec(compile(code, "<chat-python>", "exec"), namespace)  # noqa: S102
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}", "stdout": stdout.getvalue()[:2000]}
    out: dict[str, Any] = {
        "stdout": stdout.getvalue()[:2000],
        "rows_in_df": len(df),
    }
    if namespace.get("result") is not None:
        out["result"] = str(namespace["result"])[:_MAX_TOOL_RESULT_CHARS]
    chart = namespace.get("chart")
    if isinstance(chart, dict) and chart.get("series"):
        try:
            out["chart"] = json.loads(json.dumps(chart, default=_json_native))
        except (TypeError, ValueError) as exc:
            out["error"] = f"chart is not JSON-serializable: {exc}"
    return out


def _json_native(obj: Any) -> Any:
    """Convert numpy/pandas scalars and arrays for json.dumps(default=...)."""
    import numpy as np

    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    isoformat = getattr(obj, "isoformat", None)
    if callable(isoformat):
        return str(isoformat())
    raise TypeError(f"not JSON-serializable: {type(obj).__name__}")


def _run_query(reader: Client, sql: str) -> list[dict[str, Any]]:
    from agent.ui.queries import run_validated_select

    return run_validated_select(reader, sql, max_rows=_MAX_TOOL_ROWS)


def build_image_part(data: bytes, mime: str, max_bytes: int = 5 * 1024 * 1024) -> dict[str, Any]:
    """OpenAI-style image_url part for vision-capable models."""
    import base64

    if len(data) > max_bytes:
        raise ValueError("image too large (max 5 MB)")
    b64 = base64.b64encode(data).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def _message_text(message: str | list[dict[str, Any]]) -> str:
    """Text part of a (possibly multimodal) message for history/audit."""
    if isinstance(message, str):
        return message
    return " ".join(str(p.get("text", "")) for p in message if p.get("type") == "text").strip()


async def run_chat(
    reader: Client,
    writer: Client,
    session_id: str,
    message: str | list[dict[str, Any]],
    mode: str = "ask",
    model: str = "",
    history: list[dict[str, str]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """One agentic chat turn; yields UI events as steps complete.

    Event types: ``step`` (tool used), ``chart``, ``draft``, ``answer``,
    ``error``. The last event is always ``answer`` or ``error``.
    """
    if mode not in MODES:
        yield {"type": "error", "text": f"unknown chat mode: {mode}"}
        return
    model = model or settings.agent_model
    if isinstance(message, str):
        message = message[:_MAX_MESSAGE_CHARS]
    started = datetime.now(UTC)

    messages: list[dict[str, Any]] = [{"role": "system", "content": _SYSTEM}]
    messages.extend((history or [])[-30:])
    messages.append({"role": "user", "content": message})
    _audit(writer, session_id, "user", _message_text(message) or "[image]", model)

    for step_no in range(_MAX_STEPS):
        yield {
            "type": "status",
            "text": "thinking…" if step_no == 0 else f"thinking… (step {step_no + 1})",
        }
        try:
            parts: list[str] = []
            meta: dict[str, Any] = {}
            async for delta in _stream_llm(messages, model, meta):
                parts.append(delta)
                yield {"type": "token", "text": _strip_thought("".join(parts))}
            reply = _strip_thought("".join(parts))
        except Exception as exc:  # noqa: BLE001 — LLM down is an answer
            yield {"type": "error", "text": f"LLM call failed: {exc}"}
            return

        if not reply.strip():
            reason = meta.get("finish_reason") or "stream closed"
            if reason == "length":
                yield {
                    "type": "error",
                    "text": "Model spent the whole token budget on reasoning and "
                    "returned no answer (finish_reason=length). "
                    "Try a smaller question.",
                }
            else:
                yield {
                    "type": "error",
                    "text": f"Model returned an empty reply ({reason}).",
                }
            return

        directive = _parse_directive(reply)
        if directive is None and reply.lstrip().startswith("{"):
            # Truncated/garbled directive: let the model resend it compactly.
            yield {"type": "tokens_discard"}
            messages.append({"role": "assistant", "content": reply})
            messages.append(
                {
                    "role": "user",
                    "content": "Your last reply was a truncated JSON directive. "
                    "Resend it as compact single-line JSON only, or answer in "
                    "plain markdown without any JSON.",
                }
            )
            continue
        if directive is not None:
            # streamed text was a tool directive, not user-facing prose
            yield {"type": "tokens_discard"}
        if directive is None:
            yield _final(writer, session_id, reply, model, started, step_no)
            return

        messages.append({"role": "assistant", "content": reply})

        if isinstance(directive.get("answer"), str):
            refs = _parse_refs(directive.get("refs"))
            if refs:
                yield {"type": "refs", "refs": refs}
            yield _final(writer, session_id, directive["answer"], model, started, step_no)
            return

        if mode == "draft_rule" and isinstance(directive.get("draft_rule"), dict):
            draft_event = _save_draft(writer, directive["draft_rule"])
            yield draft_event
            yield _final(writer, session_id, draft_event["text"], model, started, step_no)
            return

        if isinstance(directive.get("chart"), dict):
            yield {"type": "chart", "options": directive["chart"], "step": step_no}
            messages.append({"role": "user", "content": "Chart rendered."})
            continue

        sql = ""
        python_code = ""
        if isinstance(directive.get("query"), str):
            sql = directive["query"]
        if isinstance(directive.get("python"), str):
            python_code = directive["python"]
        if not sql and not python_code:
            messages.append(
                {
                    "role": "user",
                    "content": "Unknown directive; use query/python/chart/answer JSON.",
                }
            )
            continue

        if not sql:
            messages.append(
                {
                    "role": "user",
                    "content": "The python tool requires a 'query' to load data into df.",
                }
            )
            continue

        ok, reason = validate_sql(sql)
        if not ok:
            messages.append({"role": "user", "content": f"SQL rejected by the Validator: {reason}"})
            yield {
                "type": "step",
                "step": step_no,
                "tool": "run_query",
                "sql": sql,
                "error": reason,
            }
            continue

        yield {"type": "status", "text": "running query…"}
        try:
            rows = _run_query(reader, sql)
        except Exception as exc:  # noqa: BLE001
            yield {
                "type": "step",
                "step": step_no,
                "tool": "run_query",
                "sql": sql,
                "error": str(exc),
            }
            messages.append({"role": "user", "content": f"query failed: {exc}"})
            continue

        yield {
            "type": "step",
            "step": step_no,
            "tool": "run_query",
            "sql": sql,
            "rows": len(rows),
            "preview": rows[:5],
        }

        if python_code:
            yield {"type": "status", "text": "crunching data with pandas…"}
            py = run_python(python_code, rows)
            py_event: dict[str, Any] = {
                "type": "step",
                "step": step_no,
                "tool": "run_python",
                "code": python_code,
                "rows": len(rows),
            }
            py_event.update({k: v for k, v in py.items() if k != "chart"})
            yield py_event
            if "chart" in py:
                yield {"type": "chart", "options": py["chart"], "step": step_no}
            tool_result = json.dumps(py.get("result") or py, default=str, ensure_ascii=False)[
                :_MAX_TOOL_RESULT_CHARS
            ]
            messages.append({"role": "user", "content": f"Tool result:\n{tool_result}"})
        else:
            tool_result = json.dumps(rows, default=str)[:_MAX_TOOL_RESULT_CHARS]
            messages.append({"role": "user", "content": f"Tool result:\n{tool_result}"})

    # Steps exhausted: force a final summarization instead of giving up.
    yield {"type": "status", "text": "summarizing findings…"}
    messages.append(
        {
            "role": "user",
            "content": "Tool step limit reached. Summarize what you found so far "
            "as the final markdown answer (no JSON).",
        }
    )
    try:
        parts = []
        async for delta in _stream_llm(messages, model):
            parts.append(delta)
            yield {"type": "token", "text": _strip_thought("".join(parts))}
        summary = _strip_thought("".join(parts))
        directive = _parse_directive(summary)
        if directive is not None:
            yield {"type": "tokens_discard"}
            summary = (
                str(directive["answer"])
                if isinstance(directive.get("answer"), str)
                else "Stopped after the tool step limit without a final answer."
            )
    except Exception as exc:  # noqa: BLE001
        summary = f"Stopped after {_MAX_STEPS} tool steps; summary failed: {exc}"
    yield _final(writer, session_id, summary, model, started, _MAX_STEPS)


def _final(
    writer: Client,
    session_id: str,
    answer: str,
    model: str,
    started: datetime,
    steps: int,
) -> dict[str, Any]:
    duration = (datetime.now(UTC) - started).total_seconds()
    _audit(writer, session_id, "assistant", answer, model)
    return {
        "type": "answer",
        "text": answer,
        "model": model,
        "steps": steps,
        "duration_s": round(duration, 1),
    }


def _save_draft(writer: Client, draft: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist a draft rule proposal. Activation stays manual."""
    sql = str(draft.get("query", ""))
    rationale = str(draft.get("rationale", ""))
    ok, reason = validate_sql(sql)
    if not ok:
        return {
            "type": "draft",
            "saved": False,
            "text": f"Draft rejected by the Validator: `{reason}`.",
        }
    writer.insert(
        "security_logs.rule_proposals",
        [
            (
                uuid.uuid4(),
                sql,
                rationale,
                0.0,
                0.0,
                "draft",
                "ui chat draft",
                datetime.now(UTC),
                datetime.now(UTC),
            )
        ],
        column_names=[
            "proposal_id",
            "proposed_query",
            "rationale",
            "hit_rate_sample",
            "estimated_cost",
            "status",
            "validation_log",
            "created_at",
            "updated_at",
        ],
    )
    return {
        "type": "draft",
        "saved": True,
        "text": "Draft rule saved (status `draft`). Review it on the Rules page; "
        "activation is manual only.\n\n```sql\n" + sql + "\n```",
    }
