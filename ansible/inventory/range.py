#!/usr/bin/env python3
"""Dynamic Ansible inventory for the pentest range.

Reads the gitignored Terraform inventory JSON produced by
``make ansible-inventory`` (default path:
``terraform/envs/proxmox/inventory.local.json``, override with the
``RANGE_INVENTORY_FILE`` environment variable) and prints the Ansible
dynamic inventory JSON for ``--list`` / ``--host``.

Groups (host contract ``role`` / ``network`` fields):

- ``router``   — range-router
- ``detector`` — lab-detector
- ``egress``   — egress-proxy
- ``attacker`` — attacker-host
- ``targets``  — target-* hosts
- ``base``     — every managed host whose primary network is base-net

Hosts with ``managed = false`` (range-controller, model-host) are skipped.
Hosts in ``attacker``, ``targets`` and ``egress`` get a ProxyJump through
the range-router base-net address. ``ansible_user`` defaults to ``labops``.

Pure stdlib; executable; usable directly as an Ansible inventory script.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INVENTORY_FILE = REPO_ROOT / "terraform" / "envs" / "proxmox" / "inventory.local.json"

ANSIBLE_USER = "labops"

ROLE_GROUPS: dict[str, str] = {
    "range-router": "router",
    "lab-detector": "detector",
    "egress-proxy": "egress",
    "attacker-host": "attacker",
}
# Groups whose hosts are reached through the range-router ProxyJump.
PROXYJUMP_GROUPS = frozenset({"attacker", "targets", "egress"})


def group_for(host: dict[str, Any]) -> str | None:
    """Return the Ansible group name for a host contract, or None to skip."""
    role = host.get("role")
    if role in ROLE_GROUPS:
        return ROLE_GROUPS[role]
    if isinstance(role, str) and role.startswith("target"):
        return "targets"
    return None


def build_inventory(data: dict[str, Any]) -> dict[str, Any]:
    """Build the Ansible dynamic inventory from the Terraform host map."""
    hosts = {
        name: host
        for name, host in data.items()
        if isinstance(host, dict) and host.get("managed") is True
    }

    router = next(
        (h for h in hosts.values() if h.get("role") == "range-router"),
        None,
    )
    router_address = router.get("address") if router else None

    groups: dict[str, Any] = {
        "all": {
            "vars": {"ansible_user": ANSIBLE_USER},
            "children": ["router", "detector", "egress", "attacker", "targets", "base"],
        },
        "router": {"hosts": []},
        "detector": {"hosts": []},
        "egress": {"hosts": []},
        "attacker": {"hosts": []},
        "targets": {"hosts": []},
        "base": {"hosts": []},
    }
    hostvars: dict[str, Any] = {}

    for name, host in sorted(hosts.items()):
        group = group_for(host)
        if group is None:
            continue
        groups[group]["hosts"].append(name)
        if host.get("network") == "base-net":
            groups["base"]["hosts"].append(name)

        variables: dict[str, Any] = {
            "ansible_host": host.get("address"),
            "range_role": host.get("role"),
            "range_network": host.get("network"),
        }
        if group in PROXYJUMP_GROUPS:
            if not router_address:
                raise ValueError(
                    f"host {name!r} needs a ProxyJump but no managed range-router "
                    "with a base-net address is present in the inventory"
                )
            variables["ansible_ssh_common_args"] = (
                f"-o ProxyJump={ANSIBLE_USER}@{router_address}"
            )
        hostvars[name] = variables

    inventory: dict[str, Any] = dict(groups)
    inventory["_meta"] = {"hostvars": hostvars}
    return inventory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print the full inventory")
    parser.add_argument("--host", metavar="HOST", help="print host variables")
    parser.add_argument(
        "--inventory-file",
        default=os.environ.get("RANGE_INVENTORY_FILE", str(DEFAULT_INVENTORY_FILE)),
        help="Terraform inventory JSON path (env: RANGE_INVENTORY_FILE)",
    )
    args = parser.parse_args(argv)

    path = Path(args.inventory_file)
    if not path.is_file():
        print(
            f"error: inventory file not found: {path}\n"
            "run 'make ansible-inventory' first, or set RANGE_INVENTORY_FILE",
            file=sys.stderr,
        )
        return 1

    data = json.loads(path.read_text(encoding="utf-8"))
    inventory = build_inventory(data)

    if args.host:
        print(json.dumps(inventory["_meta"]["hostvars"].get(args.host, {}), indent=2))
    else:
        print(json.dumps(inventory, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
