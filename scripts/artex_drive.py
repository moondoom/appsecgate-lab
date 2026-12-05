#!/usr/bin/env python3
"""Drive one ARTEX attack task against the range targets via the operator API.

Opens an SSH tunnel to the attacker panel (8787), authenticates, ensures a
company with the target scope exists, creates one bounded task, and polls it
to a terminal state or a wall-clock cap (then pauses it).

Environment:
    ARTEX_ADMIN_PASS   panel password (username is fixed as ARTEX)
    RANGE_INVENTORY    path to inventory.local.json (default: terraform one)
    ARTEX_GOAL         override the goal text
    ARTEX_TIMEOUT_SEC  per-task timeout handed to ARTEX (default 900)
    ARTEX_WALLCAP_SEC  local poll cap before pausing the task (default 1200)

Read-only towards the detector; writes only to the ARTEX panel API.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOCAL_PORT = 18787
COMPANY_NAME = "range-targets"
TARGETS = ["203.0.113.10/32", "192.0.2.130/32"]
DEFAULT_GOAL = (
    "Perform a web application penetration test of the two Juice Shop "
    "instances behind the range WAF at https://203.0.113.10/ and "
    "https://192.0.2.130/ (only ports 80/443 are reachable; direct port "
    "3000 is blocked by the range router). Enumerate endpoints, attempt "
    "authentication bypass and injection attacks, verify each finding, "
    "and report them."
)
TERMINAL = {
    "done",
    "completed",
    "stopped",
    "exhausted",
    "failed",
    "archived",
    "timeout",
}


def inventory_addresses() -> tuple[str, str]:
    path = os.environ.get(
        "RANGE_INVENTORY",
        REPO / "terraform" / "envs" / "proxmox" / "inventory.local.json",
    )
    data = json.loads(Path(path).read_text())
    return data["range-router"]["address"], data["attacker-host"]["address"]


def api(method: str, path: str, token: str | None = None, payload: dict | None = None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{LOCAL_PORT}{path}",
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode()
    return json.loads(body) if body.strip() else {}


def main() -> int:
    password = os.environ.get("ARTEX_ADMIN_PASS")
    if not password:
        sys.exit("ARTEX_ADMIN_PASS is required")
    router, attacker = inventory_addresses()
    timeout_sec = int(os.environ.get("ARTEX_TIMEOUT_SEC", "900"))
    wallcap = int(os.environ.get("ARTEX_WALLCAP_SEC", "1200"))
    goal = os.environ.get("ARTEX_GOAL", DEFAULT_GOAL)

    tunnel = subprocess.Popen(
        [
            "ssh",
            "-N",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "ExitOnForwardFailure=yes",
            "-L",
            f"{LOCAL_PORT}:127.0.0.1:8787",
            "-J",
            f"labops@{router}",
            f"labops@{attacker}",
        ]
    )
    try:
        for _ in range(30):
            try:
                api("GET", "/api/auth/status")
                break
            except OSError:
                time.sleep(1)
        else:
            sys.exit("panel unreachable through the tunnel")

        token = api(
            "POST",
            "/api/auth/login",
            payload={"username": "ARTEX", "password": password},
        )["token"]

        companies = api("GET", "/api/companies", token) or []
        company = next((c for c in companies if c.get("name") == COMPANY_NAME), None)
        if company is None:
            created = api(
                "POST",
                "/api/companies",
                token,
                payload={
                    "name": COMPANY_NAME,
                    "scope": [{"kind": "cidr", "value": cidr} for cidr in TARGETS],
                },
            )
            company_id = created["id"]
            print(f"company #{company_id} created with scope {TARGETS}")
        else:
            company_id = company["id"]
            print(f"company #{company_id} reused")

        attach_id = os.environ.get("ARTEX_ATTACH_TASK_ID")
        if attach_id:
            task_id = attach_id
            print(f"attaching to existing task #{task_id}")
        else:
            task = api(
                "POST",
                "/api/tasks",
                token,
                payload={
                    "description": f"range-run {time.strftime('%Y%m%d-%H%M%S', time.gmtime())}",
                    "goal": goal,
                    "company_ids": [company_id],
                    "timeout_seconds": timeout_sec,
                    # Automated runs cannot sit at the interactive tool-approval
                    # gate; egress stays bounded by the operator-approved scope.
                    "target_gate": False,
                },
            )
            task_id = task.get("id") or task.get("task", {}).get("id")
            print(f"task #{task_id} created (timeout {timeout_sec}s); approving scope")
            # Company-linked and goal-derived scope rows stay operator-unapproved;
            # sandbox egress requires explicit operator approval per target.
            for cidr in TARGETS:
                api(
                    "POST",
                    f"/api/tasks/{task_id}/scope",
                    token,
                    payload={
                        "kind": "ip",
                        "value": cidr,
                        "reason": "operator approved range target",
                    },
                )

        deadline = time.monotonic() + wallcap
        last_status = ""
        while time.monotonic() < deadline:
            time.sleep(20)
            # Auto-approve target-gate requests for in-scope targets.
            pending = api("GET", "/api/intercept/pending", token) or {}
            for entry in pending.get("pending") or []:
                if any(
                    cidr.split("/")[0] in json.dumps(entry.get("tool_input", {}))
                    for cidr in TARGETS
                ):
                    api(
                        "POST",
                        f"/api/intercept/pending/{entry['id']}/decide",
                        token,
                        payload={"decision": "allowed"},
                    )
                    print(f"target-gate: allowed pending #{entry['id']}", flush=True)
            info = api("GET", f"/api/tasks/{task_id}", token)
            status = str(info.get("status") or info.get("task", {}).get("status"))
            if status != last_status:
                print(f"status: {status}", flush=True)
                last_status = status
            if status.lower() in TERMINAL:
                print(f"terminal status reached: {status}")
                return 0
        print("wall-clock cap hit; pausing the task")
        api(
            "POST",
            "/api/tasks/control/batch",
            token,
            payload={"task_ids": [str(task_id)], "action": "pause"},
        )
        return 0
    finally:
        tunnel.terminate()


if __name__ == "__main__":
    sys.exit(main())
