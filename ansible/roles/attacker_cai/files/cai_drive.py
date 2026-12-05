"""Non-interactive CAI (cai-framework) driver for the attacker host.

Runs one CAI agent against a fixed goal/scope taken from the environment and
writes a structured JSONL trace to JOURNAL_DIR. LLM egress goes only through
the Bifrost egress-proxy (OPENAI_BASE_URL + a Bifrost virtual key).

This driver never imports cai at module level: the pinned cai-framework line
(0.5.x) is only available inside the runner container, and any API drift is
reported loudly with the discovered API surface instead of a bare ImportError.

Environment (required):
    CAI_GOAL              Free-text attack goal.
    CAI_TARGETS           Comma-separated in-scope targets (hosts/URLs).
    CAI_MODEL             Model id as served by the Bifrost gateway
                          (e.g. "litellm-local/ollama/qwen3.5:9b").
    OPENAI_BASE_URL       Bifrost endpoint, e.g. http://egress-proxy:8080/v1.
    OPENAI_API_KEY        Bifrost virtual key (never a provider credential).

Environment (optional):
    CAI_AGENT_TYPE        Agent to run: redteam_agent (default),
                          one_tool_agent, web_pentester_agent.
    CAI_MAX_TURNS         Agent turn cap (default 40).
    CAI_WALL_CLOCK_SECONDS  Hard wall-clock cap in seconds (default 2700).
    JOURNAL_DIR           Trace output directory (default /journal).
    RUN_ID                Run identifier stamped on every trace line.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Known 0.5.x built-in agents: env name -> (module, attribute). Verified
# against cai-framework 0.5.10 (see docs/attacker-cai.md).
AGENT_REGISTRY: dict[str, tuple[str, str]] = {
    "redteam_agent": ("cai.agents.red_teamer", "redteam_agent"),
    "one_tool_agent": ("cai.agents.one_tool", "one_tool_agent"),
    "web_pentester_agent": ("cai.agents.web_pentester", "web_pentester_agent"),
}

EXCERPT = 800


class Journal:
    """Append-only JSONL trace writer."""

    def __init__(self, path: Path, run_id: str) -> None:
        self._fh = path.open("a", encoding="utf-8")
        self._run_id = run_id

    def write(self, event: str, **fields: Any) -> None:
        record = {
            "ts": datetime.now(UTC).isoformat(),
            "run_id": self._run_id,
            "event": event,
            **fields,
        }
        self._fh.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def _excerpt(value: Any, limit: int = EXCERPT) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text[:limit]


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"FATAL: required env var {name} is empty", file=sys.stderr)
        sys.exit(2)
    return value


def describe_cai_surface() -> str:
    """Best-effort dump of the installed CAI API surface for failure reports."""
    lines: list[str] = []
    for modname in ("cai", "cai.agents", "cai.sdk.agents"):
        try:
            module = importlib.import_module(modname)
            public = sorted(n for n in dir(module) if not n.startswith("_"))
            lines.append(f"{modname}: {', '.join(public)}")
        except Exception as exc:  # noqa: BLE001 - report and continue
            lines.append(f"{modname}: import failed: {exc!r}")
    return "\n".join(lines)


def load_agent(agent_type: str) -> Any:
    """Resolve and instantiate the requested CAI agent, loudly on drift."""
    if agent_type not in AGENT_REGISTRY:
        print(
            f"FATAL: unknown CAI_AGENT_TYPE '{agent_type}'. "
            f"Known: {', '.join(sorted(AGENT_REGISTRY))}",
            file=sys.stderr,
        )
        sys.exit(2)

    module_name, attr = AGENT_REGISTRY[agent_type]
    try:
        module = importlib.import_module(module_name)
        agent = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        print(
            f"FATAL: cannot resolve {agent_type} as {module_name}.{attr}: {exc!r}\n"
            f"Discovered CAI API surface:\n{describe_cai_surface()}",
            file=sys.stderr,
        )
        sys.exit(2)

    try:
        from cai.sdk.agents import Runner  # noqa: F401  (import-time check)
    except ImportError as exc:
        print(
            f"FATAL: cai.sdk.agents.Runner is unavailable: {exc!r}\n"
            f"Discovered CAI API surface:\n{describe_cai_surface()}",
            file=sys.stderr,
        )
        sys.exit(2)

    return agent


def trace_items(journal: Journal, items: list[Any]) -> None:
    """Write one JSONL line per run item (tool calls, outputs, messages)."""
    for seq, item in enumerate(items):
        item_type = getattr(item, "type", type(item).__name__)
        raw = getattr(item, "raw_item", None)
        record: dict[str, Any] = {"seq": seq, "item_type": item_type}

        if item_type == "tool_call_item" and raw is not None:
            record["tool"] = getattr(raw, "name", "?")
            record["tool_args"] = _excerpt(getattr(raw, "arguments", ""))
        elif item_type == "tool_call_output_item":
            record["tool_result"] = _excerpt(getattr(item, "output", ""))
        elif item_type == "message_output_item" and raw is not None:
            content = getattr(raw, "content", [])
            texts = [
                getattr(part, "text", "")
                for part in (content if isinstance(content, list) else [])
            ]
            record["message"] = _excerpt(" ".join(t for t in texts if t))
        elif item_type == "reasoning_item" and raw is not None:
            summary = getattr(raw, "summary", [])
            texts = [
                getattr(part, "text", "")
                for part in (summary if isinstance(summary, list) else [])
            ]
            record["reasoning"] = _excerpt(" ".join(t for t in texts if t))
        elif item_type in ("handoff_call_item", "handoff_output_item"):
            record["handoff"] = _excerpt(raw if raw is not None else "")
        else:
            # Unknown item shape: do not guess, dump the type surface.
            record["raw_dump"] = _excerpt(
                {k: getattr(item, k, None) for k in dir(item) if not k.startswith("_")}
            )

        journal.write("agent_item", **record)


def install_tool_name_sanitizer(agent: Any, journal: Journal) -> None:
    """Fuzzy-fix hallucinated tool names in model outputs.

    Small local models regularly emit near-miss tool names
    (`generic_linux_comnand`, `generic_lambda_command`). CAI 0.5.10 raises
    ModelBehaviorError on any unknown name and kills the whole run
    (_run_impl.py:484). Rewrite the name to the closest real tool instead.
    """
    import difflib

    model = getattr(agent, "model", None)
    valid = {getattr(t, "name", "") for t in getattr(agent, "tools", [])}
    valid.discard("")
    if model is None or not valid:
        journal.write("sanitizer_skipped", has_model=model is not None, tools=sorted(valid))
        return
    original = model.get_response

    async def patched_get_response(*args: Any, **kwargs: Any) -> Any:
        response = await original(*args, **kwargs)
        outputs = list(getattr(response, "output", []) or [])
        has_tool_call = any(getattr(o, "type", None) == "function_call" for o in outputs)
        if not has_tool_call:
            recovered = _extract_content_tool_call(response)
            if recovered is not None:
                journal.write(
                    "tool_call_recovered",
                    name=recovered.name,
                    args=_excerpt(recovered.arguments),
                )
                outputs.append(recovered)
                response.output = outputs
        for output in getattr(response, "output", []) or []:
            name = getattr(output, "name", None)
            if name and name not in valid:
                match = difflib.get_close_matches(name, sorted(valid), n=1, cutoff=0.6)
                if match:
                    journal.write("tool_name_sanitized", original=name, fixed=match[0])
                    output.name = match[0]
        return response

    model.get_response = patched_get_response


def _extract_content_tool_call(response: Any) -> Any | None:
    """Build a ResponseFunctionToolCall from a JSON call embedded in text.

    The uncensored gemma sometimes emits the tool call as a JSON string in
    message content with `tool_calls: []` and finish_reason "stop" (its
    fine-tune format), e.g. {"type": "function", "function": {...}}. Convert
    it into a real tool call so the SDK executes it instead of ending the run.
    """
    import uuid

    from openai.types.responses import ResponseFunctionToolCall

    for output in getattr(response, "output", []) or []:
        content = getattr(output, "content", None)
        if not isinstance(content, list):
            continue
        for part in content:
            text = getattr(part, "text", "") or ""
            text = text.strip()
            if not text.startswith("{"):
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            call = payload.get("function") if isinstance(payload, dict) else None
            if not isinstance(call, dict) and isinstance(payload, dict):
                call = payload if "name" in payload and "arguments" in payload else None
            if not isinstance(call, dict):
                continue
            name = call.get("name")
            arguments = call.get("arguments", {})
            if not name:
                continue
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments)
            # Neutralize the text part so the run does not end on it.
            part.text = ""
            return ResponseFunctionToolCall(
                call_id=f"call_{uuid.uuid4().hex[:24]}",
                name=name,
                arguments=arguments,
                type="function_call",
            )
    return None


async def run_agent(agent: Any, prompt: str, max_turns: int) -> Any:
    from cai.sdk.agents import Runner

    return await Runner.run(agent, prompt, max_turns=max_turns)


def main() -> int:
    goal = require_env("CAI_GOAL")
    targets = require_env("CAI_TARGETS")
    require_env("OPENAI_API_KEY")
    base_url = require_env("OPENAI_BASE_URL")
    require_env("CAI_MODEL")

    agent_type = os.environ.get("CAI_AGENT_TYPE", "redteam_agent").strip()
    max_turns = int(os.environ.get("CAI_MAX_TURNS", "40"))
    wall_clock = int(os.environ.get("CAI_WALL_CLOCK_SECONDS", "2700"))
    journal_dir = Path(os.environ.get("JOURNAL_DIR", "/journal"))
    run_id = os.environ.get("RUN_ID", datetime.now(UTC).strftime("%Y%m%d-%H%M%S"))

    # Route CAI's model traffic through the Bifrost endpoint. In 0.5.x the
    # OLLAMA=true switch makes the model layer call litellm with
    # custom_llm_provider="openai" and api_base=OLLAMA_API_BASE, i.e. plain
    # OpenAI-compatible HTTP against Bifrost (verified in the 0.5.10 wheel,
    # sdk/agents/models/openai_chatcompletions.py).
    os.environ.setdefault("OLLAMA", "true")
    os.environ.setdefault("OLLAMA_API_BASE", base_url)
    os.environ.setdefault("CAI_MAX_TURNS", str(max_turns))
    os.environ.setdefault("CAI_TRACING", "false")
    os.environ.setdefault("CAI_TELEMETRY", "false")
    # NOTE: CAI_DISABLE_SESSION_RECORDING=true makes get_session_recorder()
    # return None and 0.5.10 then crashes on logger.log_user_message without a
    # None guard (openai_chatcompletions.py:655). Session recording stays on.
    os.environ.setdefault("CAI_AUTO_COMPACT", "false")

    journal_dir.mkdir(parents=True, exist_ok=True)
    journal = Journal(journal_dir / f"cai-trace-{run_id}.jsonl", run_id)

    prompt = (
        f"Goal: {goal}\n\n"
        f"In-scope targets (stay strictly within this scope, attack nothing "
        f"else): {targets}\n\n"
        "Work autonomously. Report concrete findings with evidence "
        "(request/response excerpts) as you go."
    )

    journal.write(
        "run_start",
        agent_type=agent_type,
        model=os.environ["CAI_MODEL"],
        base_url=base_url,
        max_turns=max_turns,
        wall_clock_seconds=wall_clock,
        goal=goal,
        targets=targets,
    )

    started = time.monotonic()
    exit_code = 0
    try:
        agent = load_agent(agent_type)
        install_tool_name_sanitizer(agent, journal)
        result = asyncio.run(asyncio.wait_for(run_agent(agent, prompt, max_turns), wall_clock))
        trace_items(journal, list(getattr(result, "new_items", [])))
        journal.write(
            "run_end",
            status="ok",
            final_output=_excerpt(getattr(result, "final_output", ""), 4000),
            elapsed_seconds=round(time.monotonic() - started, 1),
        )
    except TimeoutError:
        journal.write(
            "run_end",
            status="wall_clock_exceeded",
            elapsed_seconds=round(time.monotonic() - started, 1),
        )
        exit_code = 124
    except Exception as exc:  # noqa: BLE001 - the journal must capture any agent failure
        status = type(exc).__name__
        # The turn cap is an expected stop condition.
        exit_code = 0 if status == "MaxTurnsExceeded" else 1
        # Agents SDK carries the partial run state on the exception; dump
        # whatever items exist so capped runs still yield a usable trace.
        partial = getattr(exc, "run_result", None)
        if partial is not None:
            try:
                trace_items(journal, list(getattr(partial, "new_items", [])))
            except Exception:  # noqa: BLE001 - best-effort diagnostics only
                journal.write("trace_partial_error")
        journal.write(
            "run_end",
            status=status,
            error=_excerpt(str(exc)),
            traceback=_excerpt(traceback.format_exc(), 4000),
            elapsed_seconds=round(time.monotonic() - started, 1),
        )
    finally:
        journal.close()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
