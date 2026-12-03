variable "name" {
  description = "Hostname / instance name (pseudonymous)."
  type        = string
}

variable "role" {
  description = "Range role of the host, reported in the inventory output."
  type        = string
}

variable "network_name" {
  description = "Logical segment name, reported in the inventory output."
  type        = string
}

variable "zone" {
  description = "Yandex Cloud availability zone for the instance."
  type        = string
}

variable "subnet_id" {
  description = "VPC subnet ID to attach the instance to."
  type        = string
}

variable "security_group_ids" {
  description = "Security group IDs applied to the instance interface."
  type        = list(string)
  default     = []
}

variable "image_family" {
  description = "Standard image family to resolve (e.g. \"debian-12\"). Ignored when image_id is set."
  type        = string
  default     = "debian-12"
}

variable "image_id" {
  description = "Explicit image ID. Null resolves the latest image of image_family."
  type        = string
  default     = null
}

variable "platform_id" {
  description = "Yandex Cloud platform ID (e.g. \"standard-v3\")."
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

variable "data_disk_gb" {
  description = "Optional lab data disk size in GiB. Null disables the extra disk."
  type        = number
  default     = null
}

variable "ipv4_address" {
  description = "Static private IPv4 inside the subnet. Null lets the cloud allocate one."
  type        = string
  default     = null
}

variable "assign_nat" {
  description = "Assign an ephemeral public IP (NAT). Required for approved external egress."
  type        = bool
  default     = false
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

variable "install_docker" {
  description = "Install Docker (docker.io) via cloud-init."
  type        = bool
  default     = false
}


variable "labels" {
  description = "Resource labels."
  type        = map(string)
  default     = {}
}
