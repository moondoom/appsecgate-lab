locals {
  inventory = {
    lab-detector  = module.lab_detector.host
    egress-proxy  = module.egress_proxy.host
    range-router  = module.range_router.host
    attacker-host = module.attacker_host.host
    target-a      = module.target_a.host
    target-b      = module.target_b.host
  }
}

output "inventory" {
  description = "Provider-independent range inventory keyed by pseudonym. Redirect the JSON variant to gitignored inventory.local.json."
  value       = local.inventory
}

output "inventory_json" {
  description = "Inventory as a JSON string: terraform output -raw inventory_json > inventory.local.json (gitignored)."
  value       = jsonencode(local.inventory)
}

output "network" {
  description = "VPC identifiers for experiment tooling."
  value = {
    network_id = yandex_vpc_network.range.id
    subnet_ids = { for k, s in yandex_vpc_subnet.segments : k => s.id }
    security_groups = {
      lab          = yandex_vpc_security_group.lab.id
      egress_proxy = yandex_vpc_security_group.egress_proxy.id
      attacker     = yandex_vpc_security_group.attacker.id
      targets      = yandex_vpc_security_group.targets.id
      router       = yandex_vpc_security_group.router.id
    }
  }
}
