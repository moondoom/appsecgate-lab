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
    data = templatefile("${path.root}/../../templates/linux-base.yaml.tftpl", {
      hostname           = var.name
      timezone           = var.timezone
      admin_user         = var.admin_user
      ssh_public_keys    = var.ssh_public_keys
      packages           = ["qemu-guest-agent", "chrony", "auditd"]
      install_qemu_agent = true
      install_docker     = var.install_docker
    })
    file_name = "ci-${var.name}-user-data.yaml"
  }
}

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

  dynamic "disk" {
    for_each = var.data_disk_gb == null ? [] : [var.data_disk_gb]
    content {
      datastore_id = var.datastore_id
      interface    = "scsi1"
      size         = disk.value
      iothread     = false
      discard      = "on"
    }
  }

  network_device {
    bridge  = var.bridge
    vlan_id = var.vlan_id
  }

  initialization {
    datastore_id = var.datastore_id

    ip_config {
      ipv4 {
        address = var.ipv4_address == null ? "dhcp" : var.ipv4_address
        gateway = var.ipv4_address == null ? null : var.ipv4_gateway
      }
    }
    user_data_file_id = proxmox_virtual_environment_file.user_data.id
  }

  on_boot         = true
  stop_on_destroy = true
}
