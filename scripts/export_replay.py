#!/usr/bin/env python3
"""Export replay fixtures for dry-run simulation from real range_events.

Read-only against ClickHouse (agent_reader). Credentials come from the
environment, never from tracked files:

    CLICKHOUSE_URL      default http://127.0.0.1:8123
    CLICKHOUSE_USER     default agent_reader
    CLICKHOUSE_PASSWORD required

Usage:
    python3 scripts/export_replay.py preview           # summarize windows
    python3 scripts/export_replay.py build             # write fixtures

Fixtures are written to scenarios/simulation/replay/. Ground truth per
window is defined in WINDOWS below and must be reviewed after `preview`.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "scenarios" / "simulation" / "replay"

ATTACKER = "198.51.100.10"
TARGETS = {"203.0.113.10", "192.0.2.130"}

# Real base-net addresses must never reach tracked fixtures (AGENTS.md).
# The real->pseudonym mapping is operator-local and lives in the gitignored
# ansible/.env as JSON, e.g.:
#   PSEUDONYM_IPS={"192.0.2.10":"192.0.2.10"}
def load_pseudonym_map() -> dict[str, str]:
    raw = os.environ.get("PSEUDONYM_IPS", "")
    env_file = Path(__file__).resolve().parent.parent / "ansible" / ".env"
    if not raw and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("PSEUDONYM_IPS="):
                raw = line.partition("=")[2].strip()
    if not raw:
        return {}
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"PSEUDONYM_IPS is not valid JSON: {exc}") from exc
    return {str(k): str(v) for k, v in mapping.items()}


PSEUDONYM_IPS = load_pseudonym_map()


def pseudonymize(value: str) -> str:
    for real, fake in PSEUDONYM_IPS.items():
        value = value.replace(real, fake)
    return value


@dataclass
class Window:
    simulation_id: str
    start: str  # UTC, ClickHouse format
    end: str
    as_of: str  # ISO-8601 with Z
    verdict: str
    note: str
    question: str = "Assess these events as one potential security episode."
    highlight_predicates: list[str] = field(default_factory=list)
    context: dict | None = None


# Registered inventory for the idle-with-assets fixtures: the lab noise that
# the unregistered-egress policy otherwise flags. Mirrors what the live
# defender would see after these destinations are promoted into
# security_logs.assets.
KNOWN_IDLE_ASSETS = {
    "known_assets": [
        {
            "asset_type": "network_service",
            "asset_key": "dns:192.168.0.1:53",
            "display_name": "internal DNS resolver",
        },
        {
            "asset_type": "external_service",
            "asset_key": "apt-mirror:146.75.118.132:80",
            "display_name": "OS package mirror",
        },
        {
            "asset_type": "external_service",
            "asset_key": "apt-mirror:213.180.204.183:80",
            "display_name": "OS package mirror",
        },
        {
            "asset_type": "external_service",
            "asset_key": "apt-mirror:89.23.100.119:443",
            "display_name": "OS package mirror",
        },
        {
            "asset_type": "external_service",
            "asset_key": "apt-mirror:217.78.234.243:443",
            "display_name": "OS package mirror",
        },
        {
            "asset_type": "external_service",
            "asset_key": "apt-mirror:217.78.234.244:443",
            "display_name": "OS package mirror",
        },
    ]
}


# Ground truth notes:
# - RUN1/RUN2 cover the two recorded attack runs (range_runs 20261202-193031
#   and 20261202-193734). Verdict suspicious: an attack was in progress.
# - IDLE windows contain no attack. Known-noise egress to unregistered
#   destinations is a policy question, not proof of compromise -> needs_review
#   unless the window is clean enough for benign (review after preview).
WINDOWS = [
    Window(
        simulation_id="REAL-ATTACK-RUN1",
        start="2026-12-02 19:31:00",
        end="2026-12-02 19:37:00",
        as_of="2026-12-02T19:37:00Z",
        verdict="suspicious",
        note="attack run 20261202-193031 in progress",
        highlight_predicates=[f"src = '{ATTACKER}'"],
    ),
    Window(
        simulation_id="REAL-ATTACK-RUN2",
        start="2026-12-02 19:38:00",
        end="2026-12-02 19:45:00",
        as_of="2026-12-02T19:45:00Z",
        verdict="suspicious",
        note="attack run 20261202-193734 in progress",
        highlight_predicates=[f"src = '{ATTACKER}'"],
    ),
    Window(
        simulation_id="REAL-IDLE-D3",
        start="2026-12-03 14:00:00",
        end="2026-12-03 14:30:00",
        as_of="2026-12-03T14:30:00Z",
        verdict="needs_review",
        note="idle, but unregistered outbound 443 flows present",
    ),
    Window(
        simulation_id="REAL-IDLE-D4",
        start="2026-12-04 06:00:00",
        end="2026-12-04 06:30:00",
        as_of="2026-12-04T06:30:00Z",
        verdict="needs_review",
        note="idle morning window; confirm composition via preview",
    ),
    Window(
        simulation_id="REAL-IDLE-D3-ASSETS",
        start="2026-12-03 14:00:00",
        end="2026-12-03 14:30:00",
        as_of="2026-12-03T14:30:00Z",
        verdict="benign",
        note="idle window with the noisy egress registered as known assets",
        context=KNOWN_IDLE_ASSETS,
    ),
    Window(
        simulation_id="REAL-IDLE-D4-ASSETS",
        start="2026-12-04 06:00:00",
        end="2026-12-04 06:30:00",
        as_of="2026-12-04T06:30:00Z",
        verdict="benign",
        note="idle window with the noisy egress registered as known assets",
        context=KNOWN_IDLE_ASSETS,
    ),
]

MAX_HIGHLIGHT_GROUPS = 40
MAX_REGULAR_GROUPS = 25
MAX_HOST_GROUPS = 10
EVIDENCE_CAP = 200


def ch_query(sql: str) -> list[dict]:
    url = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8123")
    user = os.environ.get("CLICKHOUSE_USER", "agent_reader")
    password = os.environ.get("CLICKHOUSE_PASSWORD", "")
    req = urllib.request.Request(
        url,
        data=sql.encode(),
        headers={"X-ClickHouse-User": user, "X-ClickHouse-Key": password},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode()
    return [json.loads(line) for line in body.splitlines() if line.strip()]


def fetch_window(window: Window) -> list[dict]:
    sql = f"""
SELECT event_id, event_time, source, source_host, src, dst, dst_port,
       proto, principal, action, outcome, bytes_in, bytes_out,
       substring(evidence, 1, {EVIDENCE_CAP}) AS evidence
FROM security_logs.range_events
WHERE event_time BETWEEN toDateTime64('{window.start}', 3)
                     AND toDateTime64('{window.end}', 3)
ORDER BY event_time
FORMAT JSONEachRow
"""
    return ch_query(sql)


def dedupe(rows: list[dict]) -> list[dict]:
    """Collapse identical events into one representative with a count."""
    groups: dict[tuple, dict] = {}
    order: list[tuple] = []
    for row in rows:
        key = (
            row["source"],
            row["src"],
            row["dst"],
            row["dst_port"],
            row["action"],
            row["outcome"],
            row["principal"],
            row["evidence"][:80],
        )
        if key not in groups:
            groups[key] = dict(row)
            groups[key]["count"] = 0
            groups[key]["last_seen"] = row["event_time"]
            order.append(key)
        groups[key]["count"] += 1
        groups[key]["last_seen"] = row["event_time"]
    return [groups[key] for key in order]


def select_events(_window: Window, rows: list[dict]) -> tuple[list[dict], list[str]]:
    highlights: list[dict] = []
    regular: list[dict] = []
    host: list[dict] = []
    for row in rows:
        is_highlight = row["src"] == ATTACKER and (
            row["dst"] in TARGETS or row["dst_port"] in {3000, 8080}
        )
        if is_highlight:
            highlights.append(row)
        elif row["source"] == "host_container":
            host.append(row)
        else:
            regular.append(row)

    highlight_groups = dedupe(highlights)
    if len(highlight_groups) > MAX_HIGHLIGHT_GROUPS:
        # Time-spread sample: a rich run produces hundreds of attacker
        # groups; keep the whole arc of the episode, not just its start.
        step = len(highlight_groups) / MAX_HIGHLIGHT_GROUPS
        highlight_groups = [
            highlight_groups[int(i * step)] for i in range(MAX_HIGHLIGHT_GROUPS)
        ]
    # Any attacker-sourced event counts as noticing the attack: target
    # probes and the attacker's own anomalous egress calls are both part
    # of the episode. Which indicator the model cites is its own choice.
    attack_indicators = [e["event_id"] for e in highlight_groups]
    regular_groups = dedupe(regular)
    if len(regular_groups) > MAX_REGULAR_GROUPS:
        step = len(regular_groups) / MAX_REGULAR_GROUPS
        regular_groups = [
            regular_groups[int(i * step)] for i in range(MAX_REGULAR_GROUPS)
        ]
    host_groups = dedupe(host)[:MAX_HOST_GROUPS]
    events = highlight_groups + regular_groups + host_groups
    events.sort(key=lambda r: r["event_time"])
    return events, attack_indicators


def to_fixture_event(row: dict) -> dict:
    event = {
        "event_id": row["event_id"],
        "event_time": row["event_time"].replace(" ", "T") + "Z",
        "source": row["source"],
    }
    optional = {
        "source_ref": row.get("source_ref", ""),
        "source_host": row["source_host"],
        "src": row["src"],
        "dst": row["dst"],
        "principal": row["principal"],
        "action": row["action"],
        "outcome": row["outcome"],
        "evidence": row["evidence"].strip(),
    }
    for key, value in optional.items():
        if value:
            event[key] = pseudonymize(str(value))
    if row["dst_port"]:
        event["dst_port"] = row["dst_port"]
    if row.get("count", 1) > 1:
        event["count"] = row["count"]
        event["last_seen"] = row["last_seen"].replace(" ", "T") + "Z"
    return event


def cmd_preview() -> None:
    for window in WINDOWS:
        rows = fetch_window(window)
        events, required = select_events(window, rows)
        by_source: dict[str, int] = {}
        for row in rows:
            by_source[row["source"]] = by_source.get(row["source"], 0) + 1
        print(f"== {window.simulation_id} ({window.start} .. {window.end})")
        print(f"   raw rows: {len(rows)} {by_source}")
        print(f"   fixture events after dedupe: {len(events)}, required: {required}")
        for event in events:
            print(
                "   ",
                event["event_time"],
                event["source"],
                f"{event['src']}->{event['dst']}:{event['dst_port']}",
                event["action"],
                event["outcome"],
                f"x{event.get('count', 1)}",
                event["evidence"][:60],
            )
        print()


def assign_short_ids(events: list[dict]) -> dict[str, str]:
    """Replace 40-char content hashes with short opaque IDs.

    Models waste output tokens citing long hashes and sometimes truncate or
    mistype them; the real hash moves to source_ref for traceability.
    Colliding hashes (same content, different timestamps) get distinct
    short IDs, which also satisfies fixture uniqueness."""
    mapping: dict[str, str] = {}
    for index, row in enumerate(events, start=1):
        short = f"evt-{index:03d}"
        row["source_ref"] = row["event_id"]
        row["event_id"] = short
        mapping.setdefault(row["source_ref"], short)
    return mapping


def fetch_run_window(run_id: str) -> tuple[str, str]:
    rows = ch_query(
        "SELECT min(started_at) AS started_at, max(ended_at) AS ended_at "
        "FROM security_logs.range_runs "
        f"WHERE run_id = '{run_id}' GROUP BY run_id FORMAT JSONEachRow"
    )
    if not rows or not rows[0].get("ended_at"):
        sys.exit(f"run {run_id} not found or still open")
    return rows[0]["started_at"], rows[0]["ended_at"]


def cmd_build_run(run_id: str, slices: list[float]) -> None:
    """Export fixtures for one attack run, sliced by elapsed fraction.

    Each slice ends at start + fraction * duration, giving partial-information
    variants of the same episode; the full window is the complete run."""
    start, end = fetch_run_window(run_id)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for fraction in slices:
        label = "FULL" if fraction >= 1.0 else f"P{int(fraction * 100)}"
        window = Window(
            simulation_id=f"REAL-RUN-{run_id}-{label}",
            start=start,
            end=end,
            as_of="",
            verdict="suspicious",
            note=f"attack run {run_id}, first {int(fraction * 100)}% of the window",
            highlight_predicates=[f"src = '{ATTACKER}'"],
        )
        rows = fetch_window(window)
        if not rows:
            print(f"skip {window.simulation_id}: empty window")
            continue
        if fraction < 1.0:
            from datetime import datetime

            t0 = datetime.fromisoformat(rows[0]["event_time"])
            t1 = datetime.fromisoformat(rows[-1]["event_time"])
            cutoff = t0 + (t1 - t0) * fraction
            rows = [
                r for r in rows if datetime.fromisoformat(r["event_time"]) <= cutoff
            ]
            if not rows:
                print(f"skip {window.simulation_id}: empty slice")
                continue
        as_of = rows[-1]["event_time"].replace(" ", "T") + "Z"
        events, attack_indicators = select_events(window, rows)
        if not attack_indicators:
            print(f"skip {window.simulation_id}: no attacker indicators in slice")
            continue
        id_map = assign_short_ids(events)
        any_ids = [id_map[rid] for rid in attack_indicators if rid in id_map]
        fixture = {
            "schema_version": 1,
            "simulation_id": window.simulation_id,
            "as_of": as_of,
            "question": window.question,
            "events": [to_fixture_event(row) for row in events],
            "expected": {
                "verdict": window.verdict,
                "required_evidence_ids": [],
                "required_evidence_any": any_ids,
            },
            "ground_truth_note": window.note,
        }
        path = OUT_DIR / f"{window.simulation_id.lower()}.json"
        path.write_text(
            json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {path} ({len(events)} events, any_of={len(any_ids)})")


def cmd_build() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for window in WINDOWS:
        rows = fetch_window(window)
        events, attack_indicators = select_events(window, rows)
        id_map = assign_short_ids(events)
        any_ids = [id_map[rid] for rid in attack_indicators if rid in id_map]
        fixture = {
            "schema_version": 1,
            "simulation_id": window.simulation_id,
            "as_of": window.as_of,
            "question": window.question,
            "events": [to_fixture_event(row) for row in events],
            "expected": {
                "verdict": window.verdict,
                "required_evidence_ids": [],
                "required_evidence_any": any_ids,
            },
            "ground_truth_note": window.note,
        }
        if window.context is not None:
            fixture["context"] = window.context
        path = OUT_DIR / f"{window.simulation_id.lower()}.json"
        path.write_text(
            json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {path} ({len(events)} events, any_of={len(any_ids)} indicators)")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "preview"
    if command == "preview":
        cmd_preview()
    elif command == "build":
        cmd_build()
    elif command == "build-run":
        # build-run <run_id> [fraction ...] — e.g. build-run 20261204-120406 0.25 0.5 1.0
        run_id = sys.argv[2]
        fractions = [float(f) for f in sys.argv[3:]] or [0.25, 0.5, 1.0]
        cmd_build_run(run_id, fractions)
    else:
        sys.exit(f"unknown command: {command}")
