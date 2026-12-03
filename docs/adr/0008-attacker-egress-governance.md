# ADR-0008: Bifrost as the Authenticated Attacker Egress Chokepoint

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: first occurrence of 42, 49, 60

## Context

External attacker inference must be affordable, observable, and hard-capped
without distributing provider credentials to agents. Bifrost also needs
persistent governance state; the initial file-only deployment could not provide
the required authenticated administration and budget behavior.

## Decision

- Route attacker-side external LLM traffic only through Bifrost on
  `egress-proxy`. Defender traffic remains on LiteLLM, and neither path calls a
  provider or Ollama directly outside its assigned gateway.
- Keep provider credentials only on `egress-proxy`. ARTEX receives virtual keys,
  never provider master keys.
- Enable Bifrost SQLite configuration and log stores, mandatory administrator
  authentication, inference authentication, and request logging. Persist its
  writable application directory.
- Apply an effectively non-resetting attacker budget and independent ARTEX
  token/turn caps. Budget conversion and the planning rate are deployment
  inputs; every experiment also records its actual provider spend.
- Configure the custom OpenAI-compatible provider through its root base URL
  without duplicating `/v1`. Reference secrets from environment variables rather
  than embedding values in configuration.
- Recreate the Bifrost container after environment or configuration changes;
  a process restart is not a sufficient deployment mechanism.
- Treat the Bifrost request journal as attacker-side ground truth, hidden from
  blind detection and released only for scoring.

## Consequences

Egress has one policy, identity, logging, and budget enforcement point. Its
state and admin credentials require protected persistent storage. Dashboard
administration does not grant an unattended setup path, and budget limits do
not replace experiment-specific stop conditions.

## References

- `ansible/roles/egress_proxy/`
- `ansible/README.md`
- `docs/lab-architecture.md` §2
- `docs/experiment-protocol.md` §7
- [ADR-0004](0004-data-safety-and-least-privilege.md)
