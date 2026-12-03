terraform {
  required_providers {
    proxmox = {
      source = "bpg/proxmox"
    }
  }
}

resource "proxmox_virtual_environment_file" "user_data" {
  content_type = "snippets"
  datastore_id = var.snippets_datastore_id
  node_name    = var.node_name

  source_raw {
    data = templatefile("${path.root}/../../templates/linux-router.yaml.tftpl", {
      hostname           = var.name
      timezone           = var.timezone
      admin_user         = var.admin_user
      ssh_public_keys    = var.ssh_public_keys
      install_qemu_agent = true
      install_ids        = true
    })
    file_name = "ci-${var.name}-user-data.yaml"
  }
}

# Linux network appliance (router / network sensor) cloned from the Ubuntu
# 24.04 cloud template. L3 forwarding and the default-deny base policy are
# enabled by cloud-init (templates/linux-router.yaml.tftpl); the concrete
# filtering policy is owned by bootstrap/experiment tooling.
resource "proxmox_virtual_environment_vm" "this" {
  name          = var.name
  description   = var.description
  node_name     = var.node_name
  vm_id         = var.vm_id
  tags          = var.tags
  scsi_hardware = "virtio-scsi-pci"

  clone {
    vm_id = var.template_id
    full  = true
  }

  agent {
    enabled = true
    timeout = "2m"
  }

  cpu {
    cores = var.vcpu
    type  = "host"
  }

  memory {
    dedicated = var.memory_mb
  }

  disk {
    datastore_id = var.datastore_id
    interface    = "scsi0"
    size         = var.disk_gb
    iothread     = false
    discard      = "on"
  }

  # NIC order is deterministic: network_device and ip_config blocks are
  # indexed identically, so var.networks[i] always lands on the same guest
  # interface.
  dynamic "network_device" {
    for_each = var.networks
    content {
      bridge  = network_device.value.bridge
      vlan_id = try(network_device.value.vlan_id, null)
    }
  }

  initialization {
    datastore_id = var.datastore_id

    dynamic "ip_config" {
      for_each = var.networks
      content {
        ipv4 {
          address = ip_config.value.ipv4_address
          gateway = try(ip_config.value.ipv4_gateway, null)
        }
      }
    }
    user_data_file_id = proxmox_virtual_environment_file.user_data.id
  }

  on_boot         = true
  stop_on_destroy = true
}
