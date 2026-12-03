# ADR-0009: Pinned ARTEX Fork as the Attacker Implementation

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: second occurrence of 42, 43

## Context

The original ARTEX upstream and one community successor disappeared, while the
range needs a maintained attacker with fail-closed egress and a custom
OpenAI-compatible provider profile. An internal frozen backup is useful as a
reference but lacks those hardening changes.

## Decision

- Use the BaaRai ARTEX fork, baseline tag `v0.7.1` at commit
  `6479ed70f339057118e32b93df238850eed658b7`, deployed by
  `ansible/roles/attacker` from an operator-staged checkout.
- Verify the checkout commit before deployment. Pin the exact code and derived
  image inputs again in every experiment manifest; the baseline tag does not
  replace per-run provenance.
- Disable self-update. Require ARTEX LLM egress through Bifrost and fail fast
  if that route is absent.
- Keep ARTEX source code out of this repository. The earlier internal backup
  remains only a frozen reference, not the deployable source of truth.
- Respect the fork's AGPLv3 license and retain its provenance in deployment
  records without publishing private mirror locations.

## Consequences

The attacker has a reproducible, hardened baseline compatible with the egress
chokepoint. Availability depends on the operator-staged source and pinned
images rather than a live upstream. Changing fork or commit creates a new
experiment input and requires renewed verification.

## References

- `ansible/roles/attacker/`
- `ansible/playbooks/range-run.yml`
- `docs/pentest-range-test-plan.md` §2.2
- [ADR-0008](0008-attacker-egress-governance.md)
- [ADR-0012](0012-https-waf-and-tls-fingerprints.md)
