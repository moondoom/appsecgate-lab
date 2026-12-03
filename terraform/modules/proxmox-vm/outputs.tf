output "host" {
  description = "Provider-independent host contract for the inventory output."
  value = {
    role                   = var.role
    vm_id                  = proxmox_virtual_environment_vm.this.vm_id
    address                = var.ipv4_address == null ? null : split("/", var.ipv4_address)[0]
    network                = var.network_name
    zone                   = null
    vcpu                   = var.vcpu
    memory_mb              = var.memory_mb
    disk_gb                = var.disk_gb
    data_disk_gb           = var.data_disk_gb
    network_appliance_type = null
    managed                = true
  }
}
