# --- base-net ----------------------------------------------------------------

module "lab_detector" {
  source = "../../modules/proxmox-vm"

  name         = "lab-detector"
  role         = "lab-detector"
  network_name = "base-net"
  description  = "Defender telemetry and analytics: LiteLLM, ClickHouse, observer agent, Grafana."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.debian_template_id

  vcpu         = 4
  memory_mb    = 8192
  disk_gb      = 120
  data_disk_gb = var.lab_detector_data_disk_gb

  bridge       = var.bridges.base_net
  vlan_id      = try(var.vlan_ids.base_net, null)
  ipv4_address = try(var.host_ipv4.lab_detector, null)
  ipv4_gateway = try(var.host_ipv4.lab_detector, null) == null ? null : try(var.segment_gateways.base_net, null)

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  tags            = ["range", "base-net"]
  install_docker  = true
}

module "egress_proxy" {
  source = "../../modules/proxmox-vm"

  name         = "egress-proxy"
  role         = "egress-proxy"
  network_name = "base-net"
  description  = "Bifrost egress chokepoint: the only approved path to external LLM APIs."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.debian_template_id

  vcpu      = 2
  memory_mb = 1024
  disk_gb   = 24

  bridge       = var.bridges.base_net
  vlan_id      = try(var.vlan_ids.base_net, null)
  ipv4_address = try(var.host_ipv4.egress_proxy, null)
  ipv4_gateway = try(var.host_ipv4.egress_proxy, null) == null ? null : try(var.segment_gateways.base_net, null)

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  tags            = ["range", "base-net"]
  install_docker  = true
}

# --- range-router ------------------------------------------------------------

module "range_router" {
  source = "../../modules/proxmox-router"

  name        = "range-router"
  role        = "range-router"
  description = "Linux router/sensor (Ubuntu 24.04): inter-VLAN routing, Suricata IDS, NetFlow export."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.ubuntu_template_id

  vcpu      = 2
  memory_mb = 3072
  disk_gb   = 32

  # NIC order is the deterministic guest interface order. Only base-net
  # carries a gateway: management egress and package installation use the
  # lab upstream; no other segment gets a default route.
  networks = [
    {
      name         = "base-net"
      bridge       = var.bridges.base_net
      vlan_id      = try(var.vlan_ids.base_net, null)
      ipv4_address = var.host_ipv4.router.base_net
      ipv4_gateway = var.router_default_gateway
    },
    {
      name         = "attacker-vlan"
      bridge       = var.bridges.attacker_vlan
      vlan_id      = try(var.vlan_ids.attacker_vlan, null)
      ipv4_address = var.host_ipv4.router.attacker_vlan
    },
    {
      name         = "target-a-vlan"
      bridge       = var.bridges.target_a_vlan
      vlan_id      = try(var.vlan_ids.target_a_vlan, null)
      ipv4_address = var.host_ipv4.router.target_a_vlan
    },
    {
      name         = "target-b-vlan"
      bridge       = var.bridges.target_b_vlan
      vlan_id      = try(var.vlan_ids.target_b_vlan, null)
      ipv4_address = var.host_ipv4.router.target_b_vlan
    },
  ]

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone

  tags = ["range", "appliance"]
}

# --- attacker-vlan -----------------------------------------------------------

module "attacker_host" {
  source = "../../modules/proxmox-vm"

  name         = "attacker-host"
  role         = "attacker-host"
  network_name = "attacker-vlan"
  description  = "ARTEX agent pool and ClickHouse ground-truth journal."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.debian_template_id

  vcpu      = 4
  memory_mb = 5120
  disk_gb   = 60

  bridge       = var.bridges.attacker_vlan
  vlan_id      = try(var.vlan_ids.attacker_vlan, null)
  ipv4_address = try(var.host_ipv4.attacker_host, null)
  ipv4_gateway = try(var.host_ipv4.attacker_host, null) == null ? null : try(var.segment_gateways.attacker_vlan, null)

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  install_docker  = true
  tags            = ["range", "attacker-vlan"]
}

# --- target vlans ------------------------------------------------------------

module "target_a" {
  source = "../../modules/proxmox-vm"

  name         = "target-a"
  role         = "target-a"
  network_name = "target-a-vlan"
  description  = "Vulnerable target pool A: Docker, auditd, Vector ship-only."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.debian_template_id

  vcpu      = 4
  memory_mb = 3072
  disk_gb   = 60

  bridge       = var.bridges.target_a_vlan
  vlan_id      = try(var.vlan_ids.target_a_vlan, null)
  ipv4_address = try(var.host_ipv4.target_a, null)
  ipv4_gateway = try(var.host_ipv4.target_a, null) == null ? null : try(var.segment_gateways.target_a_vlan, null)

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  install_docker  = true
  tags            = ["range", "target-a-vlan"]
}

module "target_b" {
  source = "../../modules/proxmox-vm"

  name         = "target-b"
  role         = "target-b"
  network_name = "target-b-vlan"
  description  = "Vulnerable target pool B: Docker, auditd, Vector ship-only."

  node_name             = var.node_name
  datastore_id          = var.datastore_id
  snippets_datastore_id = var.snippets_datastore_id
  template_id           = var.debian_template_id

  vcpu      = 2
  memory_mb = 2048
  disk_gb   = 40

  bridge       = var.bridges.target_b_vlan
  vlan_id      = try(var.vlan_ids.target_b_vlan, null)
  ipv4_address = try(var.host_ipv4.target_b, null)
  ipv4_gateway = try(var.host_ipv4.target_b, null) == null ? null : try(var.segment_gateways.target_b_vlan, null)

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  install_docker  = true
  tags            = ["range", "target-b-vlan"]
}
