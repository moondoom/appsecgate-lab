"""Safety checks for tracked Terraform examples."""

import ipaddress
import re
from pathlib import Path

TERRAFORM_DIR = Path(__file__).resolve().parents[2] / "terraform"
DOCUMENTATION_NETWORKS = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
)
IP_PATTERN = re.compile(r"(?<![\w])(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?")


def test_example_addresses_are_documentation_only() -> None:
    for path in TERRAFORM_DIR.glob("envs/*/terraform.tfvars.example"):
        addresses = IP_PATTERN.findall(path.read_text(encoding="utf-8"))
        assert addresses, path
        for raw in addresses:
            address = ipaddress.ip_interface(raw).ip
            assert any(address in network for network in DOCUMENTATION_NETWORKS), (path, raw)


def test_examples_do_not_allocate_disposable_detector_data_disks() -> None:
    for path in TERRAFORM_DIR.glob("envs/*/terraform.tfvars.example"):
        assert "lab_detector_data_disk_gb = null" in path.read_text(encoding="utf-8")


def test_proxmox_router_uses_linux_cloud_template_with_static_addresses() -> None:
    text = (TERRAFORM_DIR / "envs/proxmox/terraform.tfvars.example").read_text(encoding="utf-8")
    assert "opnsense" not in text.lower()
    assert "ubuntu_template_id" in text
    router = re.search(r"router = \{([^}]*)\}", text)
    assert router, "host_ipv4.router block is required in the example"
    for segment in ("base_net", "attacker_vlan", "target_a_vlan", "target_b_vlan"):
        assert re.search(rf'{segment}\s*=\s*"\d', router.group(1)), segment


def test_proxmox_cloud_init_disks_use_the_selected_datastore() -> None:
    for module_name in ("proxmox-vm", "proxmox-router"):
        path = TERRAFORM_DIR / "modules" / module_name / "main.tf"
        text = path.read_text(encoding="utf-8")
        assert re.search(
            r'initialization\s*\{\s*datastore_id\s*=\s*var\.datastore_id',
            text,
        ), path
