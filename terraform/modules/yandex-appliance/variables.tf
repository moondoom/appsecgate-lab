variable "name" {
  description = "Hostname / instance name of the appliance (e.g. \"range-router\")."
  type        = string
}

variable "role" {
  description = "Range role, reported in the inventory output."
  type        = string
}

variable "zone" {
  description = "Yandex Cloud availability zone for the instance."
  type        = string
}

variable "appliance_type" {
  description = <<-EOT
    Reported appliance type. The default is a Linux router/sensor, matching
    the Proxmox range-router; override only if a custom image provides a
    different appliance.
  EOT
  type        = string
  default     = "linux-router"
}

variable "image_family" {
  description = "Standard image family to resolve (e.g. \"debian-12\"). Ignored when image_id is set."
  type        = string
  default     = "debian-12"
}

variable "image_id" {
  description = "Explicit image ID (e.g. a custom appliance image). Null resolves image_family."
  type        = string
  default     = null
}

variable "platform_id" {
  description = "Yandex Cloud platform ID."
  type        = string
  default     = "standard-v3"
}

variable "vcpu" {
  description = "Number of vCPU cores."
  type        = number
}

variable "memory_mb" {
  description = "Memory in MiB (must be a whole GiB multiple)."
  type        = number
}

variable "disk_gb" {
  description = "Boot disk size in GiB."
  type        = number
}

variable "networks" {
  description = <<-EOT
    Ordered list of NICs. The first entry is the primary (management) segment;
    its name is reported as `network` in the inventory contract. Only the
    first interface may carry NAT (management access).
  EOT
  type = list(object({
    name               = string
    subnet_id          = string
    ipv4_address       = string
    security_group_ids = list(string)
    assign_nat         = optional(bool, false)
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

variable "labels" {
  description = "Resource labels."
  type        = map(string)
  default     = {}
}
