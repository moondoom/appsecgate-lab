# Documentation Map

All project documentation and Architecture Decision Records are written in
English. Use pseudonyms and placeholders only; real infrastructure mappings and
secrets belong in gitignored operator files.

## Start here

1. [System architecture](system-architecture.md) — shared invariants and the
   top-level map.
2. [Lab architecture](lab-architecture.md) — deployed components, trust
   boundaries, telemetry, funnel, and SYS traceability.
3. [Experiment architecture](experiment-architecture.md) — run control,
   blinding, replay, scoring, and adaptation.
4. [Experiment protocol](experiment-protocol.md) — normative procedure and EXP
   registry.
5. [Detection coverage](detection-coverage.md) — deterministic ATT&CK/ATLAS
   model and COV registry.

## Decision records

- [ADR guide and index](adr/README.md) — authoring rules and all active ADRs.
- [Decision register](decisions.md) — categorized index and migration map from
  the retired numbered decision log.

ADRs explain durable rationale. They do not duplicate implementation status,
run procedures, or verification claims from the normative documents.

## Specifications and measurement

- [Agent metrics and experiments](agent-metrics-and-experiments.md) — metric
  definitions, experiment-stage ladder S0–S6, funnels, and cost formulas.
- [Web UI specification](web-ui-spec.md) — operator interface requirements and
  security boundaries.
- [Range design](pentest-range-design.md) — original motivation, topology,
  resource constraints, and safety background.
- [Range test plan](pentest-range-test-plan.md) — H-stage infrastructure
  acceptance checklist.

Where background documents differ from the normative architecture or protocol,
the normative document and its stable registry take precedence. Record any
intentional architectural change as a new or superseding ADR.

## Operations and reference

- [Remote lab debugging](local-debugging.md) — approval boundaries, local agent
  rules, synchronization, and private endpoint mapping.
- [LiteLLM spend logs](spend-logs.md) — source schema, derived views, retention,
  and data-sensitivity notes.
- [MCP scanning](mcp-scan-skill.md) — security scanning workflow.
- [Dry-run defender simulation](simulation.md) — fixture contract, local-model
  findings, journals, and replay boundaries.
- [Ansible guide](../ansible/README.md) — reproducible bootstrap, targeted
  deployment, and deployment lessons.
- [Terraform guide](../terraform/README.md) — provider-specific compute and
  inventory provisioning.
- [Vector guide](../vector/README.md) — sensor/central configuration and
  envelope/parser reference.

## Change discipline

- Preserve SYS/COV/EXP and ADR identifiers; never renumber them.
- Update the owning normative document when behavior or implementation status
  changes.
- Update ADR links and traceability matrices when a decision changes.
- Keep planned capabilities explicitly distinct from implemented and measured
  capabilities.
- Run the checks and MCP scans required by `AGENTS.md` before completion.
