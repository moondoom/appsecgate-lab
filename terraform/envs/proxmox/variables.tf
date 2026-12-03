variable "proxmox_endpoint" {
  description = "Proxmox PVE API endpoint, e.g. \"https://pve.example.com:8006/\"."
  type        = string
}

variable "proxmox_api_token" {
  description = "API token in \"USER@REALM!TOKENID=UUID\" form. Marked sensitive; supply via tfvars/env."
  type        = string
  sensitive   = true
}

variable "proxmox_ssh_username" {
  description = "SSH user on the PVE node, used by bpg/proxmox for snippet uploads. Authentication uses the forwarded SSH agent."
  type        = string
  default     = "root"
}

variable "proxmox_insecure" {
  description = "Skip TLS verification for the PVE endpoint (self-signed lab certificate)."
  type        = bool
  default     = false
}

variable "node_name" {
  description = "Proxmox PVE node that hosts the range."
  type        = string
}

variable "datastore_id" {
  description = "Datastore for VM disks."
  type        = string
}

variable "snippets_datastore_id" {
  description = "Datastore that accepts snippets (cloud-init uploads)."
  type        = string
  default     = "local"
}

variable "debian_template_id" {
  description = "VMID of the Debian 12 cloud template used for Linux range hosts."
  type        = number
}

variable "ubuntu_template_id" {
  description = "VMID of the Ubuntu 24.04 cloud template used for range-router (cloud-init required)."
  type        = number
}

variable "bridges" {
  description = "Proxmox bridge per logical segment."
  type = object({
    base_net      = string
    attacker_vlan = string
    target_a_vlan = string
    target_b_vlan = string
  })
}

variable "vlan_ids" {
  description = "802.1Q VLAN tag per logical segment. Null entries leave NICs untagged."
  type = object({
    base_net      = optional(number)
    attacker_vlan = optional(number)
    target_a_vlan = optional(number)
    target_b_vlan = optional(number)
  })
  default = {}
}

variable "host_ipv4" {
  description = <<-EOT
    Static IPv4 (CIDR form) per range host. Null host entries fall back to
    DHCP. The `router` block is mandatory: range-router needs a deterministic
    static address on every segment it transits.
  EOT
  type = object({
    lab_detector  = optional(string)
    egress_proxy  = optional(string)
    attacker_host = optional(string)
    target_a      = optional(string)
    target_b      = optional(string)
    router = optional(object({
      base_net      = string
      attacker_vlan = string
      target_a_vlan = string
      target_b_vlan = string
    }))
  })
  default = {}

  validation {
    condition     = var.host_ipv4.router != null
    error_message = "host_ipv4.router with all four segment addresses (CIDR form) is required; range-router does not use DHCP."
  }
}

variable "router_default_gateway" {
  description = <<-EOT
    Default gateway for range-router on base-net (the lab upstream, e.g. for
    package installation and NTP). Null leaves the appliance without a
    default route — management happens within base-net only.
  EOT
  type        = string
  default     = null
}

variable "segment_gateways" {
  description = "Default gateway per logical segment, used for hosts with static IPv4. Null entries leave the host gateway-less (local segment only)."
  type = object({
    base_net      = optional(string)
    attacker_vlan = optional(string)
    target_a_vlan = optional(string)
    target_b_vlan = optional(string)
  })
  default = {}
}

variable "lab_detector_data_disk_gb" {
  description = <<-EOT
    Optional lab data disk for lab-detector. Note: bpg/proxmox manages disks
    inside the VM resource, so a full destroy of the VM deletes the disk too.
    Use backup/detach/state-rm procedures (terraform/README.md) for
    non-destructive recreation. Null (default) disables the disk.
  EOT
  type        = number
  default     = null
}

variable "admin_user" {
  description = "Cloud-init administrative user name on Linux range hosts."
  type        = string
  default     = "labops"
}

variable "ssh_public_keys" {
  description = "SSH public keys authorized on Linux range hosts. At least one key is required, otherwise the VMs are unreachable after provisioning."
  type        = list(string)
  default     = []

  validation {
    condition     = length(var.ssh_public_keys) > 0
    error_message = "At least one SSH public key is required; cloud-init hosts are otherwise unusable."
  }
}

variable "timezone" {
  description = "Timezone on Linux range hosts."
  type        = string
  default     = "UTC"
}

variable "range_controller_address" {
  description = "Address of the existing, unmanaged range-controller (inventory output only)."
  type        = string
  default     = null
}

variable "model_host_address" {
  description = <<-EOT
    Address of the existing, unmanaged model-host (Ollama). No default on
    purpose: the real address must never live in tracked files; supply it via
    gitignored tfvars only when generating a local inventory.
  EOT
  type        = string
  default     = null
}
