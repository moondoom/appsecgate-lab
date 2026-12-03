# ADR-0013: Clean Attack State with Retained Detector Evidence

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 53–54

## Context

Every attack run must begin without prior ARTEX memory or modified target
state. At the same time, deleting detector evidence would prevent cross-run
analysis and destroy the history needed to measure adaptation.

## Decision

- Drive the lifecycle through Make and the range playbook. A new run resets
  ARTEX PostgreSQL state and target fixture volumes, removes stale dynamic
  ARTEX containers, and creates a fresh run window.
- Register `run_id`, model, noise profile, and start/end timestamps in
  `security_logs.range_runs`. Keep the current local run ID in a gitignored
  runtime file.
- Never truncate detector evidence as part of a run reset. Scope analysis by
  run windows and retain defender knowledge only through the versioned policy
  defined by the experiment protocol.
- Recreate the read-only ARTEX analytics account after its deliberate database
  reset. Grafana may use a narrow SELECT-only path to the attacker journal for
  attack-versus-defense presentation; this path is never a detection input.
- Expose the ARTEX UI through an SSH tunnel rather than a published interface.
- Record exact images, model/provider, budgets, scope, and state hashes in the
  immutable experiment manifest. Lifecycle convenience does not grant approval
  for an attack or remote mutation.

## Consequences

Runs are independent at the attacker/target layer while evidence remains
comparable at the defender layer. The analytics feed is a deliberate blinding
exception for presentation only and must not enter rules or prompts. Resetting
ARTEX also resets its authentication and requires documented initialization.

## References

- `ansible/playbooks/range-run.yml`
- `ansible/README.md`
- `docs/experiment-architecture.md` §3, §5
- `docs/experiment-protocol.md` §4, §6, §12
- [ADR-0017](0017-blind-replay-and-adaptation-measurement.md)
