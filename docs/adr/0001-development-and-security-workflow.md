# ADR-0001: Locked Python Tooling and MCP-Only Security Checks

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 1, 8, 9

## Context

The agent needs reproducible builds and one consistent security-review path.
Unpinned Python dependencies make local and container results diverge. Running
separate local scanners duplicates the AppSecGate MCP control plane and creates
inconsistent finding states.

## Decision

- Use Python 3.12 with `uv`, `agent/pyproject.toml`, and the committed `uv.lock`.
  Dependency changes go through the manifest and lockfile; ad-hoc `pip` installs
  and manually created virtual environments are not supported.
- Use ruff, mypy, and pytest through the Make targets. Tests are mandatory for
  normalization, the MCP parser, and the SQL Validator.
- Run security scanning only through AppSecGate MCP: `scan_file` after edits,
  `scan_diff` before commits, and `scan_project` at stage completion. Findings
  follow the documented fix, verification, feedback, or dated-suppression flow.
- Record architectural deviations as ADRs under `docs/adr/`; do not resume the
  legacy numbered prose log.

## Consequences

Build inputs and security findings have one source of truth. New dependencies
require an explicit manifest and lockfile change. Work cannot claim completion
while required checks or MCP scans are missing; unavailable tooling must be
reported rather than silently replaced with another scanner.

The obsolete local-scanner allowlist and other scanner-specific configuration
are not architectural requirements.

## References

- `AGENTS.md`
- `Makefile`
- `agent/pyproject.toml`
- `docs/mcp-scan-skill.md`
