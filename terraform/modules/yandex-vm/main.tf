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

resource "yandex_compute_disk" "data" {
  count = var.data_disk_gb == null ? 0 : 1

  name   = "${var.name}-data"
  zone   = var.zone
  size   = var.data_disk_gb
  labels = var.labels
}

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

  dynamic "secondary_disk" {
    for_each = yandex_compute_disk.data
    content {
      disk_id     = secondary_disk.value.id
      auto_delete = false
    }
  }

  network_interface {
    subnet_id          = var.subnet_id
    ip_address         = var.ipv4_address
    nat                = var.assign_nat
    security_group_ids = var.security_group_ids
  }

  metadata = {
    user-data = templatefile("${path.root}/../../templates/linux-base.yaml.tftpl", {
      hostname           = var.name
      timezone           = var.timezone
      admin_user         = var.admin_user
      ssh_public_keys    = var.ssh_public_keys
      packages           = ["chrony", "auditd"]
      install_qemu_agent = false
      install_docker     = var.install_docker
    })
  }
}
