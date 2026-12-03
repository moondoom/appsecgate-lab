# ADR-0006: Isolated Range Topology and Pseudonymous Publication

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 35–36, 38–39, 62

## Context

The experiment needs realistic routed attack traffic within a fixed RAM budget,
while keeping the detector and model service independent of target recreation.
A single hypervisor cannot provide traffic mirroring, and real infrastructure
mappings must not enter public artifacts.

## Decision

- Use pseudonymous roles: `range-controller`, `attacker-host`, `egress-proxy`,
  `model-host`, `lab-detector`, `range-router`, and separate target segments.
- Keep the range on a 16 GB hard budget, excluding the dedicated detector,
  model host, and controller. Use Ubuntu 24.04 for Terraform-managed hosts.
- Use a Linux router with four interfaces, nftables, Suricata, and flow export.
  All inter-segment traffic transits it, so packet mirroring is unnecessary.
  OPNsense is not introduced because it would require a separate configuration
  control plane.
- Put Bifrost on `egress-proxy` in `base-net`; remove the separate egress VLAN.
  Enforce east-west restrictions within `base-net` through host firewalls or
  security groups because that traffic does not cross the router.
- Run the detector on its own 8 GB VM. Keep the existing GPU host limited to
  Ollama and exporters so detector rebuilds do not recreate model serving.
- Allow external egress only from `egress-proxy` to approved LLM APIs. Targets
  and attackers have no direct provider path; denied traffic is logged.
- Keep real inventory, addresses, SSH users, credentials, provider state, and
  topology policy in gitignored operator files. Tracked examples and published
  results use pseudonyms, placeholders, aggregates, and sanitized IDs only.

## Consequences

The topology is reproducible without claiming provider-identical networking.
Compromised targets remain isolated from provider credentials and detector
writes. Intra-`base-net` controls must be verified separately from router
rules, and public documentation cannot double as a real deployment inventory.

## References

- `docs/lab-architecture.md` §1–2
- `docs/pentest-range-design.md`
- `docs/pentest-range-test-plan.md`
- `terraform/`
- `ansible/inventory/`
