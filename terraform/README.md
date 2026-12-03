# Terraform — pentest range

Reusable IaC for the pentest range described in
`docs/pentest-range-design.md`. All hosts are referred to by pseudonyms; real
addresses, tokens and IDs live only in gitignored `terraform.tfvars` /
`inventory.local.json`.

Two environment implementations share one provider-independent inventory
contract; they deliberately do NOT pretend networking is identical:

- `envs/proxmox` — Proxmox PVE (`bpg/proxmox`). `range-router` is a Linux
  router/sensor appliance (`network_appliance_type = "linux-router"`) cloned
  from the Ubuntu 24.04 cloud template, bridges/VLAN tags, cloud-init via
  snippets.
- `envs/yandex` — Yandex Cloud (`yandex-cloud/yandex`). VPC subnets, security
  groups, route tables; `range-router` is the same Linux router/sensor
  appliance (`network_appliance_type = "linux-router"`). Subnet route tables
  make it the single transit point, matching the intent of the Proxmox
  layout without claiming identical semantics.

## Layout

```
terraform/
├── templates/            # cloud-init (linux-base, linux-router)
├── modules/
│   ├── proxmox-vm/       # Ubuntu cloud VM, optional data disk
│   ├── proxmox-router/   # Linux router/sensor appliance, 4 NICs
│   ├── yandex-vm/        # YC instance, optional data disk
│   └── yandex-appliance/ # Linux network appliance, N NICs
└── envs/
    ├── proxmox/
    └── yandex/
```

## Hosts

| Role | Segment | vCPU | RAM (MiB) | Disk (GiB) | Notes |
|---|---|---:|---:|---:|---|
| lab-detector | base-net | 4 | 8192 | 120 | optional data disk |
| egress-proxy | base-net | 2 | 1024 | 24 | bifrost; only approved external egress |
| range-router | 4 segments | 2 | 3072 | 32 | linux-router (Ubuntu 24.04, cloud-init) |
| attacker-host | attacker-vlan | 4 | 5120 | 60 | Docker |
| target-a | target-a-vlan | 4 | 3072 | 60 | Docker + Vector (ship-only) |
| target-b | target-b-vlan | 2 | 2048 | 40 | Docker + Vector (ship-only) |

`range-controller` (8 GB) and `model-host` (24 GB, Ollama) exist on base-net
but are unmanaged: they appear in the Proxmox inventory output with
`managed = false` and are never created, changed or destroyed by Terraform.

## Usage

Run Terraform through the pinned Docker image from the repository root. No
local Terraform installation is required.

```bash
cp terraform/envs/proxmox/terraform.tfvars.example \
  terraform/envs/proxmox/terraform.tfvars   # fill in real values (gitignored)
make tf-init TF_ENV=proxmox
make tf-validate TF_ENV=proxmox
make tf-plan TF_ENV=proxmox
make tf-apply TF_ENV=proxmox APPROVE=terraform-apply
make tf-output TF_ENV=proxmox > terraform/envs/proxmox/inventory.local.json
```

Application bootstrap (stage H0) is a separate Ansible layer in `ansible/`,
also driven through a pinned Docker image: `make ansible-image` once, then
`make ansible-inventory` / `ansible-check` / `ansible-plan` /
`ansible-run APPROVE=ansible-run`. See `ansible/README.md`.

For Proxmox, `bpg/proxmox` also needs SSH access to the PVE node to upload
cloud-init snippets. The provider does not read `~/.ssh/config`. Load an
authorized key into the host agent before `tf-plan` or `tf-apply`; Make forwards
the agent socket into the container without copying the private key:

```bash
ssh-add -L                         # must list the authorized key
ssh-add ~/.ssh/id_ed25519          # if no suitable key is loaded
ssh <pve-ssh-user>@<pve-host> true # optional connectivity check
```

Set `proxmox_ssh_username` in gitignored `terraform.tfvars` (default: `root`).
API credentials alone are insufficient for snippet uploads.

Use `TF_ENV=yandex` for Yandex Cloud. You can set the default once as an
unquoted `TF_ENV=proxmox` line in `.env.lab`; an explicit command-line value
still takes precedence. `tf-apply` and `tf-destroy` refuse to run without their
explicit approval tokens. Obtain operator approval immediately
before either command, review the plan first, and never treat the token alone
as permission to mutate infrastructure. `tf-destroy` additionally requires
`APPROVE=terraform-destroy`; read the data-disk retention section first.

The image defaults to `hashicorp/terraform:1.11.4` and can be overridden with
`TERRAFORM_IMAGE`. The repository is mounted into the container, so state,
provider plugins and inventory files remain in their normal gitignored paths.

`make tf-init` first runs `make tf-mirror`, which downloads the pinned provider
releases from GitHub into the gitignored `.terraform/providers/` directory.
Terraform reads them through `terraform/provider-mirror.tfrc` and does not use
`registry.terraform.io`; this keeps initialization usable where that registry
is geo-blocked. The mirror is shared by the Proxmox and Yandex environments.
Host prerequisites for this one-time download are `curl`, `python3` and access
to GitHub Releases.

Proxmox operations run with `TF_PARALLELISM=6` by default, so all six range VMs
can be created concurrently. Override it with `make tf-apply TF_PARALLELISM=3`
when the PVE host needs a lower concurrency limit. VM resources wait at most
two minutes for QEMU Guest Agent; build it into the cloud template for a fast
and reliable first boot. `stop_on_destroy` is enabled because these are
rebuildable lab VMs and a broken guest may not respond to ACPI shutdown.

No `local-exec` or SSH provisioners are used anywhere: host provisioning is
cloud-init only, and appliance configuration (Suricata ruleset, NetFlow
export, filtering policy) is owned by bootstrap/experiment tooling.

## Proxmox troubleshooting

- Use the actual PVE datastore for both the root disk and `initialization`;
  leaving the provider default (`local-lvm`) fails on ZFS-only nodes. Keep the
  optional detector data disk at `null` unless persistent storage is explicitly
  required: an unexpected second disk can change boot-device discovery, and PVE
  deletes attached disks with the VM.
- Build `qemu-guest-agent` into the cloud template. Terraform's two-minute agent
  timeout prevents a broken or unbooted clone from hanging `apply` indefinitely.
- `iothread` is disabled with the `virtio-scsi-pci` controller; enabling it makes
  PVE warn and ignore the setting. Use `virtio-scsi-single` before enabling it.
- Supply every static router address in `host_ipv4.router`; the router does not
  use DHCP. Verify the generated snippet, not only `qm cloudinit dump`: a custom
  `cicustom` user-data file takes precedence over the generic Cloud-Init panel.
- If a recreated host rejects SSH, remove only its stale host-key entry or use
  the Ansible-managed `accept-new` known-hosts file. Never disable host-key
  checking globally.
- `TF_ENV=proxmox` selects the environment and `tf-console EXPR='var.datastore_id'`
  is useful for checking the value Terraform actually receives. Plan output must
  still be reviewed for nested defaults such as `initialization.datastore_id`.

`range-router` first boot: cloud-init installs packages (nftables, chrony,
auditd, qemu-guest-agent, Suricata, softflowd) over the base-net default
route BEFORE the default-deny nftables policy is enabled at the end of
`runcmd`, so provisioning never starves itself. Suricata and softflowd are
installed but disabled until bootstrap deploys their configs. IPv4
forwarding is on; the forward chain is policy-drop with no broad egress
opening — inter-segment paths are opened only by the experiment policy.

## Inventory contract

Every host object has: `role`, `vm_id`, `address` (null when unknown),
`network`, `zone` (null on Proxmox), `vcpu`, `memory_mb`, `disk_gb`,
`data_disk_gb`, `network_appliance_type` (null for plain hosts),
`managed`. Redirect `inventory_json` to the gitignored
`inventory.local.json` for experiment tooling.

## Secrets

- API tokens (`proxmox_api_token`, `yc_token`) are `sensitive` variables;
  supply them via gitignored tfvars or environment variables
  (`TF_VAR_proxmox_api_token`, `YC_TOKEN`).
- Cloud-init templates embed no credentials; Vector/agent credentials are
  delivered by bootstrap out-of-band.

## Provisioning-time network access

cloud-init installs packages (`chrony`, `auditd`, and Docker) from distro
repositories at first boot, which requires outbound network access at
provisioning time. Vector and its pinned ship-only configuration are installed
by the separate bootstrap step, not through an unpinned remote install script. The final target-vlan policy denies all egress except
log shipping, so one of the following must hold:

- packages are installed before the deny-egress policy is applied (policy is
  activated by bootstrap, not by IaC), or
- the cloud template/image already contains the packages (preinstall in the
  Proxmox Ubuntu template / a custom YC image), or
- an internal package mirror is reachable from the range.

Otherwise the first-boot provisioning on targets will fail.

## Egress filtering boundary (Yandex)

Security groups are CIDR/port based. `egress-proxy` is limited to internal
range traffic plus the explicitly approved external API CIDRs/ports from
`approved_api_egress` (default: no external egress). FQDN-level filtering
("approved API endpoints" from the design doc) cannot be expressed in
security groups and is enforced by bifrost on the egress-proxy itself.
Ordinary base-net hosts (`lab` security group) have internal-only egress, and
the router appliance has no public NAT. Attacker and target security groups
permit UDP/123 only to the required `ntp_cidr` variable (the designated
in-range time source). Target Vector shipping uses TCP/8123, matching
`log_shipping_port` by default.

## Single transit point (Yandex)

Route tables on attacker/target subnets carry both a default route and
explicit routes to every other range subnet via the appliance NIC in the
source subnet, so inter-subnet traffic (including target↔target) transits
`range-router`. Disable with `enable_route_via_appliance = false` for a
bootstrap bring-up scenario; the claim "single transit point" only holds when
the route tables are enabled.

## Data-disk retention

- **Yandex**: the lab-detector data disk is a separate `yandex_compute_disk`
  attached with `auto_delete = false`; recreating the instance retains the
  disk, and it is deleted only by destroying it explicitly.
- **Proxmox**: bpg/proxmox 0.125 has no standalone VM-disk resource, so the
  data disk lives and dies with the VM. A full `terraform destroy` of
  lab-detector deletes its data. To recreate the VM non-destructively:
  snapshot/back up the disk in PVE first, or detach the disk via the PVE
  API/UI before destroy and re-attach it afterwards, or remove the VM from
  Terraform state (`terraform state rm`) and re-import instead of destroying.
  The disk is disabled by default (`lab_detector_data_disk_gb = null`).
