# ADR-0004: Data Safety, SQL Validation, and Operational Privileges

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 20, 31

## Context

The laboratory processes sensitive prompts and controls remote infrastructure.
A generated query, concurrent agent worker, or unreviewed remote mutation could
expose data or damage irrecoverable evidence. Convenience must not override
these boundaries.

## Decision

- `litellm.spend_logs` is SELECT-only for every automated path. No agent or
  operator workflow may insert, update, delete, alter, truncate, drop, optimize,
  or otherwise rewrite it.
- Every LLM-generated SQL statement passes the sqlglot Validator before storage
  or execution: SELECT only, `security_logs.*` and `system.*` table allowlists,
  and a denied function list including external file/URL/table access. There is
  no debugging bypass.
- Keep `agent_reader`, `agent_writer`, `agent_promoter`, and
  `agent_asset_promoter` privileges fixed. Use the narrow promoter paths rather
  than expanding general agent accounts.
- Apply Presidio before every write to `alert_incidents.context`. Compute IDs,
  timestamps, hashes, counts, and aggregates deterministically; verify structured
  model judgment before any write.
- Local agent execution is allowed only against the remote laboratory after
  explicit approval, remote `agent-observer` shutdown, and confirmation that no
  second worker remains. Normal writes use existing `agent_*` accounts.
- Every other remote mutation requires explicit approval immediately before
  execution. Recoverable views may be recreated with approval; their protected
  sources remain read-only.
- Store real SSH mappings and credentials only in user-managed gitignored files.
  Local Compose infrastructure and local smoke runs are forbidden in this
  checkout.

## Consequences

The safety rules are deliberate operational friction. Read-only inspection does
not imply permission to mutate, and approval for one action does not authorize
another. A blocked safety check stops the affected operation rather than
justifying a workaround.

## References

- `AGENTS.md`
- `docs/local-debugging.md`
- `agent/src/agent/validator.py`
- `clickhouse/init/02_users.sql`
- `docs/system-architecture.md` §2
