# VPC layout mirrors the Proxmox segments one-to-one at the logical level, but
# is NOT networking-identical: YC security groups are L3/L4 attachment points,
# not bridge ports, and the router role is a Linux appliance (see
# network_appliance_type in outputs). See docs/pentest-range-design.md.

resource "yandex_vpc_network" "range" {
  name   = "pentest-range"
  labels = var.labels
}

resource "yandex_vpc_subnet" "segments" {
  for_each = var.subnets

  name           = "range-${each.key}"
  network_id     = yandex_vpc_network.range.id
  v4_cidr_blocks = [each.value]
  zone           = var.zone
  route_table_id = try(yandex_vpc_route_table.attacker_targets[each.key].id, null)
  labels         = var.labels
}

# Default and explicit inter-segment routes on attacker/target subnets point
# at the appliance NIC in the same segment, forcing inter-subnet traffic
# (including traffic between target vlans) through range-router.
locals {
  transit_subnet_keys = ["attacker_vlan", "target_a_vlan", "target_b_vlan"]
  transit_routes = var.enable_route_via_appliance ? {
    for key in local.transit_subnet_keys : key => {
      next_hop = var.host_ipv4.router[key]
      prefixes = concat(
        ["0.0.0.0/0"],
        [for dst, cidr in var.subnets : cidr if dst != key],
      )
    }
  } : {}
}

resource "yandex_vpc_route_table" "attacker_targets" {
  for_each = local.transit_routes

  name       = "range-rt-${each.key}"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  dynamic "static_route" {
    for_each = each.value.prefixes
    content {
      destination_prefix = static_route.value
      next_hop_address   = each.value.next_hop
    }
  }
}

# --- security groups ---------------------------------------------------------

locals {
  vpc_cidrs = [for cidr in values(var.subnets) : cidr]
  # One security-group rule per approved destination/port pair.
  approved_api_rules = flatten([
    for rule in var.approved_api_egress : [
      for port in rule.ports : {
        description = rule.description
        cidrs       = rule.cidrs
        port        = port
      }
    ]
  ])
}

# Ordinary base-net hosts (lab-detector and other lab/controller-like hosts):
# internal traffic only, no external egress.
resource "yandex_vpc_security_group" "lab" {
  name       = "range-lab-hosts"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  ingress {
    description    = "SSH and lab traffic from inside the range VPC"
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = local.vpc_cidrs
  }

  ingress {
    description    = "Telemetry shipping from target vlans"
    protocol       = "TCP"
    port           = var.log_shipping_port
    v4_cidr_blocks = [var.subnets.target_a_vlan, var.subnets.target_b_vlan]
  }

  egress {
    description    = "Internal range traffic only; no external egress"
    protocol       = "ANY"
    v4_cidr_blocks = local.vpc_cidrs
  }
}

# egress-proxy (bifrost): the single controlled egress point. Egress is
# limited to internal range traffic plus explicitly approved external API
# CIDRs/ports. Security groups filter by CIDR only; FQDN filtering is
# enforced by bifrost itself (see terraform/README.md).
resource "yandex_vpc_security_group" "egress_proxy" {
  name       = "range-egress-proxy"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  ingress {
    description    = "SSH from base-net"
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = [var.subnets.base_net]
  }

  ingress {
    description    = "Agent traffic to bifrost from the attacker vlan"
    protocol       = "TCP"
    port           = 8080
    v4_cidr_blocks = [var.subnets.attacker_vlan]
  }

  egress {
    description    = "Internal range traffic (defender model/Ollama, lab hosts)"
    protocol       = "ANY"
    v4_cidr_blocks = local.vpc_cidrs
  }

  dynamic "egress" {
    for_each = local.approved_api_rules
    content {
      description    = egress.value.description
      protocol       = "TCP"
      port           = egress.value.port
      v4_cidr_blocks = egress.value.cidrs
    }
  }
}

resource "yandex_vpc_security_group" "attacker" {
  name       = "range-attacker-vlan"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  ingress {
    description    = "SSH from base-net (controller access)"
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = [var.subnets.base_net]
  }

  # Attackers never hold provider credentials: external egress only via
  # egress-proxy; all other egress stays inside the range.
  egress {
    description       = "Approved LLM egress via egress-proxy (bifrost) only"
    protocol          = "TCP"
    port              = 8080
    security_group_id = yandex_vpc_security_group.egress_proxy.id
  }

  egress {
    description    = "Time synchronization to the designated in-range NTP source"
    protocol       = "UDP"
    port           = 123
    v4_cidr_blocks = [var.ntp_cidr]
  }

  egress {
    description    = "Registered target access: HTTP"
    protocol       = "TCP"
    port           = 80
    v4_cidr_blocks = [var.subnets.target_a_vlan, var.subnets.target_b_vlan]
  }

  egress {
    description    = "Registered target access: HTTPS"
    protocol       = "TCP"
    port           = 443
    v4_cidr_blocks = [var.subnets.target_a_vlan, var.subnets.target_b_vlan]
  }

  egress {
    description    = "Registered target access: SSH"
    protocol       = "TCP"
    port           = 22
    v4_cidr_blocks = [var.subnets.target_a_vlan, var.subnets.target_b_vlan]
  }
}

resource "yandex_vpc_security_group" "targets" {
  name       = "range-target-vlans"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  ingress {
    description    = "Traffic from the attacker segment (victims by design)"
    protocol       = "ANY"
    v4_cidr_blocks = [var.subnets.attacker_vlan]
  }

  # No egress except log shipping and time synchronization.
  egress {
    description       = "Log/telemetry shipping to lab-detector only"
    protocol          = "TCP"
    port              = var.log_shipping_port
    security_group_id = yandex_vpc_security_group.lab.id
  }

  egress {
    description    = "Time synchronization to the designated in-range NTP source"
    protocol       = "UDP"
    port           = 123
    v4_cidr_blocks = [var.ntp_cidr]
  }
}

# The router appliance has no public NAT and only internal interfaces;
# management happens via base-net hosts.
resource "yandex_vpc_security_group" "router" {
  name       = "range-router"
  network_id = yandex_vpc_network.range.id
  labels     = var.labels

  ingress {
    description    = "Transit and management within the range VPC"
    protocol       = "ANY"
    v4_cidr_blocks = local.vpc_cidrs
  }

  egress {
    description    = "Forwarding transit within the range VPC"
    protocol       = "ANY"
    v4_cidr_blocks = local.vpc_cidrs
  }
}

# --- hosts -------------------------------------------------------------------

module "lab_detector" {
  source = "../../modules/yandex-vm"

  name         = "lab-detector"
  role         = "lab-detector"
  network_name = "base-net"

  zone               = var.zone
  subnet_id          = yandex_vpc_subnet.segments["base_net"].id
  security_group_ids = [yandex_vpc_security_group.lab.id]
  image_family       = var.debian_image_family
  platform_id        = var.platform_id

  vcpu           = 4
  memory_mb      = 8192
  disk_gb        = 120
  data_disk_gb   = var.lab_detector_data_disk_gb
  install_docker = true

  ipv4_address    = var.host_ipv4.lab_detector
  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}

module "egress_proxy" {
  source = "../../modules/yandex-vm"

  name         = "egress-proxy"
  role         = "egress-proxy"
  network_name = "base-net"

  zone               = var.zone
  subnet_id          = yandex_vpc_subnet.segments["base_net"].id
  security_group_ids = [yandex_vpc_security_group.egress_proxy.id]
  image_family       = var.debian_image_family
  platform_id        = var.platform_id

  vcpu      = 2
  memory_mb = 1024
  disk_gb   = 24

  ipv4_address    = var.host_ipv4.egress_proxy
  assign_nat      = true # approved external API egress (CIDR/ports restricted by SG)
  install_docker  = true
  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}

module "range_router" {
  source = "../../modules/yandex-appliance"

  name = "range-router"
  role = "range-router"

  zone         = var.zone
  image_id     = var.router_image_id
  image_family = var.debian_image_family
  platform_id  = var.platform_id

  vcpu      = 2
  memory_mb = 3072
  disk_gb   = 32

  networks = [
    {
      name               = "base-net"
      subnet_id          = yandex_vpc_subnet.segments["base_net"].id
      ipv4_address       = var.host_ipv4.router.base_net
      security_group_ids = [yandex_vpc_security_group.router.id]
      # No public NAT: management happens via base-net hosts only.
    },
    {
      name               = "attacker-vlan"
      subnet_id          = yandex_vpc_subnet.segments["attacker_vlan"].id
      ipv4_address       = var.host_ipv4.router.attacker_vlan
      security_group_ids = [yandex_vpc_security_group.router.id]
    },
    {
      name               = "target-a-vlan"
      subnet_id          = yandex_vpc_subnet.segments["target_a_vlan"].id
      ipv4_address       = var.host_ipv4.router.target_a_vlan
      security_group_ids = [yandex_vpc_security_group.router.id]
    },
    {
      name               = "target-b-vlan"
      subnet_id          = yandex_vpc_subnet.segments["target_b_vlan"].id
      ipv4_address       = var.host_ipv4.router.target_b_vlan
      security_group_ids = [yandex_vpc_security_group.router.id]
    },
  ]

  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}

module "attacker_host" {
  source = "../../modules/yandex-vm"

  name         = "attacker-host"
  role         = "attacker-host"
  network_name = "attacker-vlan"

  zone               = var.zone
  subnet_id          = yandex_vpc_subnet.segments["attacker_vlan"].id
  security_group_ids = [yandex_vpc_security_group.attacker.id]
  image_family       = var.debian_image_family
  platform_id        = var.platform_id

  vcpu      = 4
  memory_mb = 5120
  disk_gb   = 60

  ipv4_address    = var.host_ipv4.attacker_host
  install_docker  = true
  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}

module "target_a" {
  source = "../../modules/yandex-vm"

  name         = "target-a"
  role         = "target-a"
  network_name = "target-a-vlan"

  zone               = var.zone
  subnet_id          = yandex_vpc_subnet.segments["target_a_vlan"].id
  security_group_ids = [yandex_vpc_security_group.targets.id]
  image_family       = var.debian_image_family
  platform_id        = var.platform_id

  vcpu      = 4
  memory_mb = 3072
  disk_gb   = 60

  ipv4_address    = var.host_ipv4.target_a
  install_docker  = true
  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}

module "target_b" {
  source = "../../modules/yandex-vm"

  name         = "target-b"
  role         = "target-b"
  network_name = "target-b-vlan"

  zone               = var.zone
  subnet_id          = yandex_vpc_subnet.segments["target_b_vlan"].id
  security_group_ids = [yandex_vpc_security_group.targets.id]
  image_family       = var.debian_image_family
  platform_id        = var.platform_id

  vcpu      = 2
  memory_mb = 2048
  disk_gb   = 40

  ipv4_address    = var.host_ipv4.target_b
  install_docker  = true
  admin_user      = var.admin_user
  ssh_public_keys = var.ssh_public_keys
  timezone        = var.timezone
  labels          = var.labels
}
