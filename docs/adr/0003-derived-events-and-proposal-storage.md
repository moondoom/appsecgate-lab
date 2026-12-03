# ADR-0003: Derived Views and Controlled Proposal Promotion

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 3–5, 16–17, 22, 24–25, second occurrences of 26–29

## Context

Agent queries over raw LiteLLM payloads are expensive and couple detection logic
to a source schema. Proposals and assets also need status changes without
ambiguous duplicate versions, while the agent must not receive unrestricted
writes to production rule and asset tables.

## Decision

- Treat `litellm.spend_logs` as the LiteLLM-owned source. Observer and
  Correlator read `security_logs.spend_logs_extended`, `events_tool_calls`, and
  `events_guardrails`, which expose computed fields without requiring reads of
  the full `messages` payload.
- Use ReplacingMergeTree for versioned proposals and assets. Proposal identity
  is `proposal_id`; asset identity is `(asset_type, asset_key)`. Queries must
  account for asynchronous replacement semantics.
- Observer deterministically proposes `external_api`, `ai_agent`, `user`,
  `tool`, and `guardrail` assets. Approved proposals are promoted; draft assets
  at the configured confidence threshold may auto-promote only under the
  existing policy. Range asset types require an explicit measured policy before
  gaining auto-promotion.
- Use separate narrow promoter accounts for rule and asset insertion. Proposal
  status and promotion state remain distinct.
- Store incidents in append-oriented MergeTree and mutate disposition through
  the supported ClickHouse update path; inserting a second "resolved" row does
  not close the original incident.
- Make derived-view backfills idempotent by excluding already materialized
  request IDs. Normalize known polymorphic source fields in the derived views,
  not independently in each consumer.
- SQL rules use ClickHouse-compatible joins and settings verified against the
  deployed version.

## Consequences

Consumers depend on a stable derived contract rather than raw gateway internals.
Promotion remains reviewable and least-privileged. Rebuilding derived data is
possible without modifying the protected source, but backfills and versioned
queries require explicit deduplication discipline.

## References

- `clickhouse/init/02_users.sql`
- `clickhouse/init/04_assets_mcp.sql`
- `clickhouse/init/06_rules.sql`
- `clickhouse/init/07_proposals.sql`
- `clickhouse/init/08_derived_views.sql`
- `agent/src/agent/observer/`
- `agent/src/agent/asset_promoter.py`
