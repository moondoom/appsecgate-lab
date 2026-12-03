# ADR-0007: Reproducible Infrastructure and Idempotent Deployment

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 37, 40, 51, 55–57, 59, deployment parts of 71

## Context

Compute provisioning and application bootstrap have different lifecycles. The
range also operates with its egress window closed, so a rerun must not depend
on registry or package-mirror availability. Several deployment failures came
from non-idempotent validation, ambiguous image references, and unnecessary
cache refreshes.

## Decision

- Terraform provides a common compute and inventory contract with Proxmox and
  Yandex Cloud adapters. It manages VMs, disks, interfaces, and baseline
  cloud-init only. Provider-specific networking is explicit in the manifest.
- Ansible performs idempotent application bootstrap from `ansible/`. Run it in
  the pinned controller container through Make, using dynamic inventory from
  gitignored local state and tags for targeted changes.
- Keep Ansible out of the agent's Python dependencies. Keep secrets in
  gitignored `ansible/secrets.yml`; fail fast on missing required image digests
  and checksums.
- Pin images and binaries. Use digest-only image references when deploying by
  digest so existing local images resolve correctly with egress closed.
- Build ARTEX images only when absent or explicitly forced. Refresh apt caches
  only while the approved bootstrap egress window is open; do not use
  `cache_valid_time` to trigger an implicit refresh on closed-egress reruns.
- Reuse installed Vector and uv binaries. Leave audit rule loading to the
  idempotent `augenrules --load` handler; do not use a rule-loading `auditctl`
  command as a validation hook.
- Preserve detector evidence disks during ordinary target and attacker
  recreation. Real state, tfvars, plugins, and inventory remain gitignored.

## Consequences

A normal rerun is deterministic and does not silently open network access.
Recovery depends on operator-managed state and secrets, which are intentionally
not reproducible from public files. Terraform adapters share a contract but do
not imply identical network behavior.

## References

- `terraform/README.md`
- `ansible/README.md`
- `ansible/playbooks/site.yml`
- `ansible/roles/`
- `Makefile`
