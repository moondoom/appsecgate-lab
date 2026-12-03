variable "yc_token" {
  description = "IAM/OAuth token for Yandex Cloud. Marked sensitive; supply via tfvars/env (YC_TOKEN)."
  type        = string
  sensitive   = true
}

variable "cloud_id" {
  description = "Yandex Cloud cloud ID."
  type        = string
}

variable "folder_id" {
  description = "Yandex Cloud folder ID."
  type        = string
}

variable "zone" {
  description = "Availability zone for all range resources."
  type        = string
  default     = "ru-central1-a"
}

variable "subnets" {
  description = "IPv4 CIDR per logical segment. Use lab-private ranges; never commit real infrastructure values."
  type = object({
    base_net      = string
    attacker_vlan = string
    target_a_vlan = string
    target_b_vlan = string
  })
}

variable "host_ipv4" {
  description = "Static private IPv4 per range host, inside the corresponding subnet."
  type = object({
    lab_detector  = string
    egress_proxy  = string
    attacker_host = string
    target_a      = string
    target_b      = string
    router = object({
      base_net      = string
      attacker_vlan = string
      target_a_vlan = string
      target_b_vlan = string
    })
  })
}

variable "enable_route_via_appliance" {
  description = "Add default routes on attacker/target subnets via the range-router appliance (transit routing)."
  type        = bool
  default     = true
}

variable "log_shipping_port" {
  description = "TCP port on lab-detector that receives target telemetry (Vector shipping)."
  type        = number
  default     = 8123
}

variable "ntp_cidr" {
  description = "Designated in-range NTP source CIDR reachable from attacker and target segments."
  type        = string
}

variable "debian_image_family" {
  description = "Standard image family for Linux range hosts."
  type        = string
  default     = "debian-12"
}

variable "router_image_id" {
  description = "Optional custom image ID for the range-router appliance. Null uses debian_image_family with the linux-router cloud-init."
  type        = string
  default     = null
}

variable "platform_id" {
  description = "Yandex Cloud platform ID for range instances."
  type        = string
  default     = "standard-v3"
}

variable "lab_detector_data_disk_gb" {
  description = "Optional lab data disk for lab-detector. Separate yandex_compute_disk, so it survives targeted recreation of the instance unless destroyed explicitly. Null disables the disk."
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

variable "approved_api_egress" {
  description = <<-EOT
    Approved external API destinations for egress-proxy (bifrost). Security
    groups are CIDR-based; FQDN filtering is out of scope here and is enforced
    by bifrost itself. Empty list = no external egress at all.
  EOT
  type = list(object({
    description = optional(string, "Approved external API egress")
    cidrs       = list(string)
    ports       = list(number)
  }))
  default = []
}

variable "labels" {
  description = "Labels applied to all range resources."
  type        = map(string)
  default     = { project = "pentest-range" }
}
