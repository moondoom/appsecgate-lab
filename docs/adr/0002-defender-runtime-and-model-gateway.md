# ADR-0002: LiteLLM-Centered Runtime and Minimal Service Stack

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 2, 6, 7, 11–15, 18, 21, 23, 30, 32, 33, 41

## Context

The defender needs one observable model path and a small scheduled runtime.
Earlier experiments added an unimplemented OTel/Jaeger path and optional n8n
automation. Those components duplicated existing data or introduced resources
and operational dependencies without supporting the pentest-range experiment.

## Decision

- LiteLLM is the defender's only model gateway. It writes request telemetry to
  `litellm.spend_logs`; no parallel tracing pipeline is required for this path.
- LiteLLM uses its internal PostgreSQL database for virtual keys, teams,
  budgets, and Admin UI CRUD. The database is not published to the host.
- The `agent-observer` container runs the scheduled `agent serve` loop with
  APScheduler and exposes its Prometheus metrics endpoint. Local and remote
  agent loops never run concurrently.
- OpenAI-compatible providers use the LiteLLM-supported model and base-URL
  configuration. Model selection is an experiment variable recorded in the run
  manifest, not a permanent architectural constant.
- OTel Collector, Jaeger, the unused `otel` account, and n8n are excluded from
  the target stack. Workflow-generated load is replaced by dedicated attacker
  agents.
- LiteLLM-specific schema initialization and connection details are operational
  concerns documented in `docs/spend-logs.md`, not separate architectural
  decisions.

## Consequences

The stack has fewer services and one defender telemetry stream. Model and
provider changes remain reproducible through manifests. Removing n8n avoids its
separate worker requirement; removing the unused tracing contour eliminates a
second, incomplete observability contract.

## References

- `docker-compose.yml`
- `litellm/config.yaml`
- `docs/local-debugging.md`
- `docs/spend-logs.md`
- [ADR-0004](0004-data-safety-and-least-privilege.md)
