"""Tests for the range dynamic Ansible inventory (ansible/inventory/range.py)."""

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RANGE_PY = REPO_ROOT / "ansible" / "inventory" / "range.py"
FIXTURE = Path(__file__).parent / "fixtures" / "range_inventory.json"


def _load_range_module():
    spec = importlib.util.spec_from_file_location("range_inventory", RANGE_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


range_inventory = _load_range_module()


def _build() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return range_inventory.build_inventory(data)


class TestGrouping:
    def test_groups_have_expected_hosts(self) -> None:
        inv = _build()
        assert inv["router"]["hosts"] == ["range-router"]
        assert inv["detector"]["hosts"] == ["lab-detector"]
        assert inv["egress"]["hosts"] == ["egress-proxy"]
        assert inv["attacker"]["hosts"] == ["attacker-host"]
        assert inv["targets"]["hosts"] == ["target-a", "target-b"]

    def test_unmanaged_hosts_are_skipped(self) -> None:
        inv = _build()
        assert "range-controller" not in inv["_meta"]["hostvars"]
        assert "model-host" not in inv["_meta"]["hostvars"]
        all_members = [h for g in inv["all"]["children"] for h in inv[g]["hosts"]]
        assert "range-controller" not in all_members
        assert "model-host" not in all_members

    def test_base_group_holds_managed_base_net_hosts(self) -> None:
        inv = _build()
        assert inv["base"]["hosts"] == ["egress-proxy", "lab-detector", "range-router"]

    def test_all_group_children_and_user(self) -> None:
        inv = _build()
        assert set(inv["all"]["children"]) == {
            "router",
            "detector",
            "egress",
            "attacker",
            "targets",
            "base",
        }
        assert inv["all"]["vars"]["ansible_user"] == "labops"


class TestHostvars:
    def test_ansible_host_from_address(self) -> None:
        hostvars = _build()["_meta"]["hostvars"]
        assert hostvars["target-a"]["ansible_host"] == "203.0.113.10"
        assert hostvars["range-router"]["ansible_host"] == "192.0.2.1"

    def test_proxyjump_through_router_for_remote_segments(self) -> None:
        hostvars = _build()["_meta"]["hostvars"]
        expected = "-o ProxyJump=labops@192.0.2.1"
        for name in ("attacker-host", "target-a", "target-b", "egress-proxy"):
            assert hostvars[name]["ansible_ssh_common_args"] == expected

    def test_no_proxyjump_for_router_and_detector(self) -> None:
        hostvars = _build()["_meta"]["hostvars"]
        assert "ansible_ssh_common_args" not in hostvars["range-router"]
        assert "ansible_ssh_common_args" not in hostvars["lab-detector"]

    def test_missing_router_raises_for_proxyjump_hosts(self) -> None:
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        del data["range-router"]
        import pytest

        with pytest.raises(ValueError, match="range-router"):
            range_inventory.build_inventory(data)


class TestFixtureSafety:
    def test_fixture_uses_documentation_addresses_only(self) -> None:
        import ipaddress

        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        doc_nets = (
            ipaddress.ip_network("192.0.2.0/24"),
            ipaddress.ip_network("198.51.100.0/24"),
            ipaddress.ip_network("203.0.113.0/24"),
        )
        for name, host in data.items():
            address = ipaddress.ip_address(host["address"])
            assert any(address in net for net in doc_nets), name
