-- Web UI support tables (docs/web-ui-spec.md §6)
-- Apply on the remote lab with approval: make ch-init substitutes .env values.
-- Both tables are append-only; job_runs uses ReplacingMergeTree so the
-- "finished" row version replaces the "running" one (query with FINAL).

CREATE TABLE IF NOT EXISTS security_logs.job_runs (
    job_id UUID,
    job_type LowCardinality(String),      -- observe / correlate / propose / approve-assets
    trigger LowCardinality(String),       -- schedule / manual
    requested_model String,
    effective_model String,
    started_at DateTime64(3, 'UTC'),
    finished_at Nullable(DateTime64(3, 'UTC')),
    status LowCardinality(String),        -- running / success / error
    counters String,                      -- JSON
    error String,                         -- sanitized error summary
    operator LowCardinality(String) DEFAULT 'ui',
    updated_at DateTime64(3, 'UTC')
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY job_id;

CREATE TABLE IF NOT EXISTS security_logs.ui_audit (
    event_id UUID,
    session_id String,
    kind LowCardinality(String),          -- chat / rule_review / asset_review
    role LowCardinality(String),          -- user / assistant / operator
    content String,                       -- redacted
    model LowCardinality(String),
    created_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = MergeTree
ORDER BY (kind, created_at)
TTL created_at + toIntervalDay(90);

-- Minimal grants for the existing agent users; no privilege extension beyond
-- the two new UI tables.
GRANT SELECT ON security_logs.job_runs TO agent_reader;
GRANT SELECT ON security_logs.ui_audit TO agent_reader;
GRANT INSERT ON security_logs.job_runs TO agent_writer;
GRANT INSERT ON security_logs.ui_audit TO agent_writer;
