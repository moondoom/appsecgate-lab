locals {
  # Existing hosts that are part of base-net but are NOT managed by this
  # configuration. They appear in the inventory so the experiment tooling has
  # a single manifest, with managed = false so automation never touches them.
  unmanaged_inventory = {
    range-controller = {
      role                   = "range-controller"
      vm_id                  = null
      address                = var.range_controller_address
      network                = "base-net"
      zone                   = null
      vcpu                   = null
      memory_mb              = 8192
      disk_gb                = null
      data_disk_gb           = null
      network_appliance_type = null
      managed                = false
    }
    model-host = {
      role                   = "model-host"
      vm_id                  = null
      address                = var.model_host_address
      network                = "base-net"
      zone                   = null
      vcpu                   = null
      memory_mb              = 24576
      disk_gb                = null
      data_disk_gb           = null
      network_appliance_type = null
      managed                = false
    }
  }

  inventory = merge(
    {
      lab-detector  = module.lab_detector.host
      egress-proxy  = module.egress_proxy.host
      range-router  = module.range_router.host
      attacker-host = module.attacker_host.host
      target-a      = module.target_a.host
      target-b      = module.target_b.host
    },
    local.unmanaged_inventory,
  )
}

output "inventory" {
  description = "Provider-independent range inventory keyed by pseudonym. Redirect the JSON variant to gitignored inventory.local.json."
  value       = local.inventory
}

output "inventory_json" {
  description = "Inventory as a JSON string: terraform output -raw inventory_json > inventory.local.json (gitignored)."
  value       = jsonencode(local.inventory)
}

output "hosts" {
  description = "Individual host contracts for scripting convenience."
  value = {
    lab_detector  = module.lab_detector.host
    egress_proxy  = module.egress_proxy.host
    range_router  = module.range_router.host
    attacker_host = module.attacker_host.host
    target_a      = module.target_a.host
    target_b      = module.target_b.host
  }
}
