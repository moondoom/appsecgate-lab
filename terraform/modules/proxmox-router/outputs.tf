output "host" {
  description = "Provider-independent host contract for the inventory output."
  value = {
    role                   = var.role
    vm_id                  = proxmox_virtual_environment_vm.this.vm_id
    address                = split("/", var.networks[0].ipv4_address)[0]
    network                = var.networks[0].name
    zone                   = null
    vcpu                   = var.vcpu
    memory_mb              = var.memory_mb
    disk_gb                = var.disk_gb
    data_disk_gb           = null
    network_appliance_type = "linux-router"
    managed                = true
    networks               = [for n in var.networks : n.name]
  }
}
