variable "name" {
  description = "Hostname / VM name of the appliance (e.g. \"range-router\")."
  type        = string
}

variable "role" {
  description = "Range role, reported in the inventory output."
  type        = string
}

variable "node_name" {
  description = "Proxmox PVE node on which the appliance is created."
  type        = string
}

variable "datastore_id" {
  description = "Datastore for the appliance disk."
  type        = string
}

variable "snippets_datastore_id" {
  description = "Datastore that accepts snippets (cloud-init uploads)."
  type        = string
}

variable "template_id" {
  description = "VMID of the Ubuntu 24.04 cloud template to clone."
  type        = number
}

variable "vm_id" {
  description = "Explicit VMID for the appliance. Null lets Proxmox allocate one."
  type        = number
  default     = null
}

variable "vcpu" {
  description = "Number of vCPU cores."
  type        = number
}

variable "memory_mb" {
  description = "Dedicated memory in MiB."
  type        = number
}

variable "disk_gb" {
  description = "Disk size in GiB."
  type        = number
}

variable "networks" {
  description = <<-EOT
    Ordered list of NICs attached to the appliance. The first entry is the
    primary (management) segment; its name is reported as `network` in the
    inventory contract and it is the only interface that may carry a default
    gateway. Every NIC gets a static per-segment IPv4 in CIDR form; interface
    mapping is deterministic (list order = guest interface order).
  EOT
  type = list(object({
    name         = string
    bridge       = string
    vlan_id      = optional(number)
    ipv4_address = string
    ipv4_gateway = optional(string)
  }))
}

variable "admin_user" {
  description = "Cloud-init administrative user name."
  type        = string
  default     = "labops"
}

variable "ssh_public_keys" {
  description = "SSH public keys authorized for the administrative user."
  type        = list(string)
  default     = []
}

variable "timezone" {
  description = "Host timezone."
  type        = string
  default     = "UTC"
}

variable "tags" {
  description = "Proxmox tags applied to the appliance."
  type        = list(string)
  default     = []
}

variable "description" {
  description = "Appliance description/notes."
  type        = string
  default     = ""
}
