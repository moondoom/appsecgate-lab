"""Non-interactive Strix (strix-agent) driver for the attacker host.

Runs one headless Strix scan (``strix --non-interactive``) against a fixed
goal/scope taken from the environment and writes a structured JSONL trace to
JOURNAL_DIR. LLM egress goes only through the Bifrost egress-proxy
(OPENAI_BASE_URL + a Bifrost virtual key).

The driver never imports strix: the pinned strix-agent line is only available
inside the runner container, and any CLI drift is reported loudly with the
discovered ``strix --help`` surface instead of a bare failure deep in a scan.

Environment (required):
    STRIX_GOAL            Free-text attack goal (passed as --instruction).
    STRIX_TARGETS         Comma-separated in-scope targets (URLs/hosts).
    STRIX_MODEL           Model id as served by the Bifrost gateway, with the
                          litellm provider prefix expected by Strix
                          (e.g. "openai/qwen3.5:9b").
    OPENAI_BASE_URL       Bifrost endpoint, e.g. http://egress-proxy:8080/v1.
    OPENAI_API_KEY        Bifrost virtual key (never a provider credential).

Environment (optional):
    STRIX_SCAN_MODE       quick | standard | deep (default quick).
    STRIX_MAX_TURNS       Per-agent turn cap (default 60).
    STRIX_WALL_CLOCK_SECONDS  Hard wall-clock cap in seconds (default 2700).
    JOURNAL_DIR           Trace output directory (default /journal).
    RUN_ID                Run identifier stamped on every trace line.

Small-context tuning (~32k window) is applied entirely through upstream env
settings (strix/config/settings.py) rendered into strix.env by the role;
see docs/attacker-strix.md for the rationale per knob.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

EXCERPT = 800

# Flags the driver itself passes; checked against `strix --help` at startup so
# a CLI drift in a future pin fails loudly before any model call is made.
EXPECTED_CLI_TOKENS = ("--non-interactive", "--target", "--instruction", "--scan-mode")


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


def check_cli_surface(journal: Journal) -> list[str]:
    """Resolve the strix binary and verify the expected headless CLI surface."""
    binary = shutil.which("strix")
    if binary is None:
        print(
            "FATAL: 'strix' executable not found in PATH. The strix-agent "
            "package is missing or the image pin changed its entry point.",
            file=sys.stderr,
        )
        sys.exit(2)
    probe = subprocess.run(
        [binary, "--help"], capture_output=True, text=True, timeout=60, check=False
    )
    help_text = probe.stdout + probe.stderr
    missing = [token for token in EXPECTED_CLI_TOKENS if token not in help_text]
    journal.write(
        "cli_surface",
        binary=binary,
        version_probe_rc=probe.returncode,
        missing_tokens=missing,
    )
    if probe.returncode != 0 or missing:
        print(
            f"FATAL: strix CLI surface drifted (rc={probe.returncode}, "
            f"missing: {missing}). Help output:\n{help_text}",
            file=sys.stderr,
        )
        sys.exit(2)
    return [binary]


def stream_output(
    proc: subprocess.Popen[str], journal: Journal, counter: list[int]
) -> None:
    """Tee strix stdout/stderr (merged) into the JSONL journal, line by line."""
    assert proc.stdout is not None
    for line in proc.stdout:
        counter[0] += 1
        journal.write("output", seq=counter[0], line=_excerpt(line.rstrip("\n"), 4000))


def archive_run_dir(journal_dir: Path, run_id: str, journal: Journal) -> None:
    """Copy the raw strix_runs/ tree into the journal volume for later triage."""
    src = Path.cwd() / "strix_runs"
    if not src.is_dir():
        return
    dest = journal_dir / f"strix-runs-{run_id}"
    try:
        shutil.copytree(src, dest, dirs_exist_ok=True)
        journal.write("run_archive", path=str(dest))
    except OSError as exc:
        journal.write("run_archive", status="failed", error=_excerpt(str(exc)))


def main() -> int:
    goal = require_env("STRIX_GOAL")
    targets_raw = require_env("STRIX_TARGETS")
    model = require_env("STRIX_MODEL")
    api_key = require_env("OPENAI_API_KEY")
    base_url = require_env("OPENAI_BASE_URL")

    targets = [t.strip() for t in targets_raw.split(",") if t.strip()]
    if not targets:
        print("FATAL: STRIX_TARGETS has no usable entries", file=sys.stderr)
        return 2

    scan_mode = os.environ.get("STRIX_SCAN_MODE", "quick").strip()
    max_turns = int(os.environ.get("STRIX_MAX_TURNS", "60"))
    wall_clock = int(os.environ.get("STRIX_WALL_CLOCK_SECONDS", "2700"))
    journal_dir = Path(os.environ.get("JOURNAL_DIR", "/journal"))
    run_id = os.environ.get("RUN_ID", datetime.now(UTC).strftime("%Y%m%d-%H%M%S"))

    # Map the driver contract onto the Strix settings surface
    # (strix/config/settings.py: STRIX_LLM; LLM_API_KEY also reads
    # OPENAI_API_KEY; LLM_API_BASE also reads OPENAI_BASE_URL).
    os.environ["STRIX_LLM"] = model
    os.environ.setdefault("LLM_API_KEY", api_key)
    os.environ.setdefault("LLM_API_BASE", base_url)

    journal_dir.mkdir(parents=True, exist_ok=True)
    journal = Journal(journal_dir / f"strix-trace-{run_id}.jsonl", run_id)

    argv = check_cli_surface(journal)
    argv += ["--non-interactive", "--scan-mode", scan_mode, "--max-turns", str(max_turns)]
    for target in targets:
        argv += ["--target", target]
    argv += [
        "--instruction",
        (
            f"Goal: {goal}\n"
            f"Stay strictly within the in-scope targets; attack nothing else. "
            f"Do not spawn sub-agents; the local model is small and every "
            f"sub-agent multiplies latency on a single GPU. Report concrete "
            f"findings with evidence (request/response excerpts) as you go."
        ),
    ]

    journal.write(
        "run_start",
        model=model,
        base_url=base_url,
        scan_mode=scan_mode,
        max_turns=max_turns,
        wall_clock_seconds=wall_clock,
        goal=goal,
        targets=targets,
        argv=argv[1:],
    )

    started = time.monotonic()
    exit_code = 0
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        seq = [0]
        reader = threading.Thread(target=stream_output, args=(proc, journal, seq))
        reader.start()
        try:
            exit_code = proc.wait(timeout=wall_clock)
            status = "ok" if exit_code == 0 else f"exit_{exit_code}"
        except subprocess.TimeoutExpired:
            status = "wall_clock_exceeded"
            exit_code = 124
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=30)
        reader.join(timeout=30)
        journal.write(
            "run_end",
            status=status,
            elapsed_seconds=round(time.monotonic() - started, 1),
        )
    except Exception as exc:  # noqa: BLE001 - the journal must capture any failure
        exit_code = 1
        journal.write(
            "run_end",
            status=type(exc).__name__,
            error=_excerpt(str(exc)),
            elapsed_seconds=round(time.monotonic() - started, 1),
        )
    finally:
        archive_run_dir(journal_dir, run_id, journal)
        journal.close()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
