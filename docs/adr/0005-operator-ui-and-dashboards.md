# ADR-0005: Server-Mediated Operator UI and Reproducible Dashboards

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: first occurrences of 26–29, 34

## Context

Operators need interactive exploration and controlled actions, but browsers must
not receive infrastructure credentials or become direct clients of internal
services. Hand-maintained dashboard JSON is difficult to reproduce, and a UI
must not silently become another agent worker.

## Decision

- Implement the operator UI as a NiceGUI/FastAPI backend under
  `agent/src/agent/ui/`. Bind development to `127.0.0.1`, require master-key
  authentication, use constant-time credential comparison and login throttling,
  and enforce idle and absolute session timeouts.
- Route every browser request through the backend. Use bound parameters over a
  unified read-only projection of `security_logs.*`; never expose direct
  ClickHouse, LiteLLM, Grafana, Prometheus, or Ollama access to the browser.
- Keep one administrative role for the MVP. Persist job history and UI audit in
  append-only support tables. Chat may request a validated SELECT or draft rule,
  never activate one.
- A UI process never runs an independent agent loop. Any agent action through it
  follows the same approval and remote-worker stop procedure as a local run.
- Keep Grafana read-only. Generate provisioned dashboard JSON with the
  standard-library `scripts/gen_dashboards.py`, keep datasource UIDs stable, and
  expose only metrics actually exported by the running processes.
- Treat dashboard edits as recoverable presentation state; generated files and
  provisioning remain the reproducible source.

## Consequences

The UI adds little frontend-specific code and no direct infrastructure trust to
the browser. Detector deployment and any write action still require the normal
approval path. Dashboard regeneration can overwrite generated JSON, while UI
changes in Grafana remain recoverable but are not automatically portable.

## References

- `docs/web-ui-spec.md`
- `agent/src/agent/ui/`
- `clickhouse/init/30_ui.sql`
- `grafana/provisioning/`
- `scripts/gen_dashboards.py`
