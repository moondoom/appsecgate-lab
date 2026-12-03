terraform {
  required_providers {
    yandex = {
      source = "yandex-cloud/yandex"
    }
  }
}

data "yandex_compute_image" "this" {
  count  = var.image_id == null ? 1 : 0
  family = var.image_family
}

# Linux network appliance: L3 forwarding between the range segments is
# enabled by cloud-init (templates/linux-router.yaml.tftpl), matching the
# Proxmox range-router; the concrete type is exposed via
# network_appliance_type instead of claiming identical networking semantics.
resource "yandex_compute_instance" "this" {
  name        = var.name
  zone        = var.zone
  platform_id = var.platform_id
  labels      = var.labels

  resources {
    cores  = var.vcpu
    memory = var.memory_mb / 1024
  }

  boot_disk {
    initialize_params {
      image_id = var.image_id == null ? data.yandex_compute_image.this[0].id : var.image_id
      size     = var.disk_gb
    }
  }

  dynamic "network_interface" {
    for_each = var.networks
    content {
      subnet_id          = network_interface.value.subnet_id
      ip_address         = network_interface.value.ipv4_address
      nat                = try(network_interface.value.assign_nat, false)
      security_group_ids = network_interface.value.security_group_ids
    }
  }

  metadata = {
    user-data = templatefile("${path.root}/../../templates/linux-router.yaml.tftpl", {
      hostname           = var.name
      timezone           = var.timezone
      admin_user         = var.admin_user
      ssh_public_keys    = var.ssh_public_keys
      install_qemu_agent = false
      install_ids        = true
    })
  }
}
