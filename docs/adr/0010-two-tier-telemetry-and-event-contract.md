# ADR-0010: Two-Tier Vector Transport and Central Event Normalization

- Status: Accepted
- Date: 2026-12-03
- Legacy decisions: 44, 46, 67, Vector parts of 71

## Context

Per-host ClickHouse sinks distributed credentials and parser configuration into
compromisable target segments. They also made parser versions drift and forced
targets to reach the database. Sensors nevertheless need durability during
central outages, and ClickHouse should receive batches rather than one insert
per line.

## Decision

- Use thin Vector sensors on `range-router` and targets. Sensors read raw
  records, add the raw envelope, and forward through the native Vector v2
  protocol to central Vector on `lab-detector:6000`.
- Give sensors disk buffers, blocking behavior when full, and end-to-end
  acknowledgements. Sensors hold no ClickHouse credentials and need no route to
  ClickHouse.
- Run one central Vector on the detector. It owns routing, parsing, filtering,
  normalization, deterministic event identity, and future lookup-enrichment
  hooks. It is the only ClickHouse writer.
- Batch central inserts at up to 500 events or two seconds, with disk buffers.
  Vector 0.51 requires declarative `data_dir` and a minimum disk-buffer size of
  268435488 bytes.
- Preserve the raw input and sensor-owned identity fields. Only the central
  tier writes contract columns such as `event_id`, normalized timestamps,
  endpoints, outcome, evidence, and parser version.
- Reject malformed JSON and timestamps instead of silently substituting the
  current time. Count parser drops; a persistent parse DLQ remains a planned
  extension and is not claimed as implemented.
- Supply ClickHouse credentials through the sink's structured `auth` block,
  never as endpoint query parameters.

## Consequences

A compromised target can forge telemetry but cannot use shipper credentials to
read or alter existing evidence. Parser changes are centralized and versioned.
Central Vector becomes an ingestion availability and monitoring point; full
buffers and parse failures must be visible. Existing `vector/range/` per-host
ClickHouse sink templates are superseded.

## References

- `vector/sensor/`
- `vector/central/`
- `vector/README.md`
- `ansible/roles/vector_shipper/`
- `docs/lab-architecture.md` §2–4
