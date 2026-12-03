output "host" {
  description = "Provider-independent host contract for the inventory output."
  value = {
    role                   = var.role
    vm_id                  = yandex_compute_instance.this.id
    address                = yandex_compute_instance.this.network_interface[0].ip_address
    network                = var.networks[0].name
    zone                   = var.zone
    vcpu                   = var.vcpu
    memory_mb              = var.memory_mb
    disk_gb                = var.disk_gb
    data_disk_gb           = null
    network_appliance_type = var.appliance_type
    managed                = true
    networks               = [for n in var.networks : n.name]
  }
}
