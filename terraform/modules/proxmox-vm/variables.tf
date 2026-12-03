variable "name" {
  description = "Hostname / VM name (pseudonymous, e.g. \"target-a\")."
  type        = string
}

variable "role" {
  description = "Range role of the host, reported in the inventory output."
  type        = string
}

variable "network_name" {
  description = "Logical segment name (e.g. \"base-net\"), reported in the inventory output."
  type        = string
}

variable "node_name" {
  description = "Proxmox PVE node on which the VM is created."
  type        = string
}

variable "datastore_id" {
  description = "Datastore for VM disks."
  type        = string
}

variable "snippets_datastore_id" {
  description = "Datastore that accepts snippets (cloud-init user-data upload)."
  type        = string
}

variable "template_id" {
  description = "VMID of the cloud template to clone."
  type        = number
}

variable "vm_id" {
  description = "Explicit VMID for the new VM. Null lets Proxmox allocate one."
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
  description = "Boot disk size in GiB."
  type        = number
}

variable "data_disk_gb" {
  description = "Optional lab data disk size in GiB. Null disables the extra disk."
  type        = number
  default     = null
}

variable "bridge" {
  description = "Proxmox bridge to attach the VM NIC to."
  type        = string
}

variable "vlan_id" {
  description = "802.1Q VLAN tag for the NIC. Null leaves the NIC untagged."
  type        = number
  default     = null
}

variable "ipv4_address" {
  description = "Static IPv4 in CIDR form for cloud-init. Null configures DHCP."
  type        = string
  default     = null
}

variable "ipv4_gateway" {
  description = "Default gateway for the static IPv4. Required when ipv4_address is set."
  type        = string
  default     = null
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


variable "tags" {
  description = "Proxmox tags applied to the VM."
  type        = list(string)
  default     = []
}

variable "description" {
  description = "VM description/notes."
  type        = string
  default     = ""
}
