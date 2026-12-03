-- Pentest-range telemetry: raw source tables and a normalized projection.
--
-- Ingest path: thin Vector sensors on range hosts forward raw log lines
-- (envelope: raw + source + source_host + zone + file path + journal
-- timestamp) to the central Vector on lab-detector (native vector v2
-- protocol, :6000); the central Vector parses, filters, reduces and writes
-- here. Sensors hold no ClickHouse credentials.
--
-- Each raw table keeps the full original record in `raw` (JSON line or raw
-- syslog/access text) plus typed fields needed by the detection contract.
-- The view `security_logs.range_events` is the normalized projection the
-- static range rules (11_..18_) and the agent run against; the agent never
-- queries the raw tables directly unless it needs full evidence.
--
-- Common contract columns shared by all event tables (and exposed by the
-- union view):
--   event_id, event_time, ingest_time,
--   source, source_host, zone,
--   request_id, flow_id, trace_id,
--   src, src_port, dst, dst_port, proto,
--   principal, action, outcome,
--   bytes_in, bytes_out, evidence,
--   raw, schema_version, parser_version
--
-- `src`/`dst` are String on purpose: sources emit a mix of IPv4, IPv6 and
-- hostnames, and rules compare them to documented placeholder lists, so
-- typed IP columns would lose non-IP evidence.

-- Suricata EVE JSON (IDS alerts and protocol metadata)
CREATE TABLE IF NOT EXISTS security_logs.suricata_eve_events (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'suricata_eve',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',        -- Suricata flow_id for session correlation
    trace_id        String DEFAULT '',
    src             String DEFAULT '',
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT '',
    principal       String DEFAULT '',
    action          LowCardinality(String),   -- alert, drop, pass, anomaly, ...
    outcome         LowCardinality(String),   -- success, failure, alert, unknown
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',        -- short sanitized summary (signature, url, ...)
    event_subtype   LowCardinality(String),   -- EVE event_type: alert, http, dns, tls, flow
    alert_signature String DEFAULT '',
    alert_category  LowCardinality(String) DEFAULT '',
    alert_severity  UInt8 DEFAULT 0,          -- Suricata severity, 1 = highest
    app_proto       LowCardinality(String) DEFAULT '',
    tls_sni         String DEFAULT '',        -- TLS client SNI (tls.sni)
    tls_version     LowCardinality(String) DEFAULT '',  -- negotiated TLS version
    ja3_hash        String DEFAULT '',        -- TLS client JA3 MD5 (tls.ja3.hash)
    ja3_string      String DEFAULT '',        -- TLS client JA3 full string
    ja3s_hash       String DEFAULT '',        -- TLS server JA3S MD5 (tls.ja3s.hash)
    ja3s_string     String DEFAULT '',        -- TLS server JA3S full string
    ja4_hash        Nullable(String),         -- future: TLS client JA4 (NULL when the sensor Suricata does not emit it)
    ja4s_hash       Nullable(String),         -- future: TLS server JA4S
    raw             String,                   -- original EVE JSON line
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- Live-database migrations; CREATE IF NOT EXISTS does not add new columns.
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS tls_sni String DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS tls_version LowCardinality(String) DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja3_hash String DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja3_string String DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja3s_hash String DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja3s_string String DEFAULT '';
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja4_hash Nullable(String);
ALTER TABLE security_logs.suricata_eve_events ADD COLUMN IF NOT EXISTS ja4s_hash Nullable(String);

-- Network flows (unidirectional flow records, e.g. from a flow exporter
-- written as JSON lines by an external collector)
CREATE TABLE IF NOT EXISTS security_logs.network_flows (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),     -- flow start time
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'network_flow',
    source_host     LowCardinality(String),   -- exporter/sensor host
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT '',
    principal       String DEFAULT '',
    action          LowCardinality(String) DEFAULT 'flow',
    outcome         LowCardinality(String) DEFAULT 'unknown',
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',
    packets         UInt64 DEFAULT 0,
    flow_duration_ms UInt64 DEFAULT 0,
    raw             String,
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- Firewall events (network and host firewall logs via syslog)
CREATE TABLE IF NOT EXISTS security_logs.firewall_events (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'firewall',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT '',
    principal       String DEFAULT '',
    action          LowCardinality(String),   -- accept, deny, reject, ...
    outcome         LowCardinality(String),   -- success (allowed) / failure (blocked)
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',
    rule_name       String DEFAULT '',
    iface           LowCardinality(String) DEFAULT '',
    raw             String,
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- HTTP/WAF access events (reverse proxy / web app access logs)
CREATE TABLE IF NOT EXISTS security_logs.http_access_events (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'http_access',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',        -- X-Request-ID when present
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT 'tcp',
    principal       String DEFAULT '',        -- authenticated user, if any
    action          LowCardinality(String) DEFAULT 'http_request',
    outcome         LowCardinality(String),   -- success/failure derived from status
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',
    method          LowCardinality(String) DEFAULT '',
    path            String DEFAULT '',
    status_code     UInt16 DEFAULT 0,
    user_agent      String DEFAULT '',
    raw             String,
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- Application and authentication events (app logs, auth daemons, sudo, ...)
CREATE TABLE IF NOT EXISTS security_logs.app_auth_events (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'app_auth',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT '',
    principal       String DEFAULT '',        -- account that was targeted
    action          LowCardinality(String),   -- login, logout, password_change, ...
    outcome         LowCardinality(String),   -- success / failure
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',
    auth_method     LowCardinality(String) DEFAULT '',  -- password, key, token, ...
    service         LowCardinality(String) DEFAULT '',  -- ssh, sudo, webapp, ...
    raw             String,
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- Host and container events (execve-like audit, container runtime events)
CREATE TABLE IF NOT EXISTS security_logs.host_container_events (
    event_id        String,
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'host_container',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',        -- peer address for network events
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT '',
    principal       String DEFAULT '',        -- local user / uid that ran the action
    action          LowCardinality(String),   -- execve, connect, container_start, ...
    outcome         LowCardinality(String),
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',
    event_type      LowCardinality(String),   -- process, network, container
    pid             UInt32 DEFAULT 0,
    exe             String DEFAULT '',
    exe_args        String DEFAULT '',
    container_id    String DEFAULT '',
    raw             String,
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- WAF events (ModSecurity JSON audit log, parsed on the central Vector)
CREATE TABLE IF NOT EXISTS security_logs.waf_events (
    event_id        String,                 -- "waf-<transaction_id>" or content hash
    event_time      DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    source          LowCardinality(String) DEFAULT 'waf',
    source_host     LowCardinality(String),
    zone            LowCardinality(String) DEFAULT '',
    request_id      String DEFAULT '',
    flow_id         String DEFAULT '',
    trace_id        String DEFAULT '',
    src             String DEFAULT '',      -- transaction.client_ip
    src_port        UInt32 DEFAULT 0,
    dst             String DEFAULT '',      -- transaction.host_ip
    dst_port        UInt32 DEFAULT 0,
    proto           LowCardinality(String) DEFAULT 'tcp',
    principal       String DEFAULT '',
    action          LowCardinality(String), -- blocked / detected / pass (from audit_data.action)
    outcome         LowCardinality(String), -- alert (blocked) / success (pass)
    bytes_in        UInt64 DEFAULT 0,
    bytes_out       UInt64 DEFAULT 0,
    evidence        String DEFAULT '',      -- first matched rule message, truncated
    transaction_id  String DEFAULT '',      -- ModSecurity transaction_id / unique_id
    rule_ids        Array(String) DEFAULT [], -- matched CRS/ModSecurity rule IDs
    message         String DEFAULT '',      -- first rule message
    anomaly_score   Float64 DEFAULT 0,      -- only when the audit record carries one
    intervention    String DEFAULT '',      -- audit_data.action (e.g. "Blocked"), empty if absent
    method          LowCardinality(String) DEFAULT '',
    path            String DEFAULT '',
    status_code     UInt16 DEFAULT 0,
    user_agent      String DEFAULT '',
    raw             String,                 -- original audit log JSON line
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_time)
ORDER BY (source_host, event_time, event_id)
TTL event_time + INTERVAL 90 DAY;

-- Source health: one row per shipper heartbeat (vector itself, external
-- collectors, exporter agents). Used by rule 18_source_silence to detect
-- silent/dead telemetry sources; never infer absence of attacks from silence.
CREATE TABLE IF NOT EXISTS security_logs.source_heartbeats (
    source          LowCardinality(String),   -- logical source name (suricata_eve, firewall, ...)
    source_host     LowCardinality(String),
    heartbeat_time  DateTime64(3, 'UTC'),
    ingest_time     DateTime64(3, 'UTC') DEFAULT now64(3),
    events_per_min  UInt32 DEFAULT 0,
    status          LowCardinality(String) DEFAULT 'ok',  -- ok, degraded, error
    message         String DEFAULT '',
    schema_version  LowCardinality(String) DEFAULT '1',
    parser_version  LowCardinality(String) DEFAULT ''
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(heartbeat_time)
ORDER BY (source, source_host, heartbeat_time)
TTL heartbeat_time + INTERVAL 90 DAY;

-- Reference data for detection rules. These are configuration tables,
-- populated at deployment by an admin/operator — deliberately NOT granted
-- to the vector shipper or any agent_* account (see 02_users.sql).

-- Default-deny egress policy: the set of approved flows out of range zones.
-- Rule 17_forbidden_egress fires on any observed range flow that has no
-- matching row here. Rows are exact approved tuples — enumerate endpoints
-- explicitly (the anti join uses equality on all four columns; wildcard
-- semantics would break equi-join). `dst` stores the destination address as
-- exported by the collector. Private mappings are inserted at deployment;
-- this tracked file contains no real network addressing.
CREATE TABLE IF NOT EXISTS security_logs.range_allowed_flows (
    src_zone        LowCardinality(String),   -- range zone the flow originates from
    dst             String,                   -- destination address exactly as exported by the collector
    dst_port        UInt32,
    proto           LowCardinality(String),
    comment         String DEFAULT '',
    suppress_beaconing Bool DEFAULT 0          -- true only for registered routine telemetry flows
) ENGINE = MergeTree()
ORDER BY (src_zone, dst, dst_port, proto);

-- Expected telemetry sources and their per-source staleness budget.
-- Rule 18_source_silence fires when an expected source has never reported
-- or its last heartbeat is older than stale_after_seconds.
CREATE TABLE IF NOT EXISTS security_logs.range_expected_sources (
    source              LowCardinality(String),   -- matches source_heartbeats.source
    source_host         LowCardinality(String),   -- matches source_heartbeats.source_host
    stale_after_seconds UInt32 DEFAULT 900,       -- per-source staleness budget
    description         String DEFAULT ''
) ENGINE = MergeTree()
ORDER BY (source, source_host);

-- Normalized projection over all event tables. Raw tables keep the full
-- record; this view exposes the common detection contract.
CREATE OR REPLACE VIEW security_logs.range_events AS
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'suricata_eve_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.suricata_eve_events
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'network_flows' AS raw_table,
    schema_version, parser_version
FROM security_logs.network_flows
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'firewall_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.firewall_events
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'http_access_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.http_access_events
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'app_auth_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.app_auth_events
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'host_container_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.host_container_events
UNION ALL
SELECT
    event_id, event_time, ingest_time, source, source_host, zone,
    request_id, flow_id, trace_id,
    src, src_port, dst, dst_port, proto,
    principal, action, outcome,
    bytes_in, bytes_out, evidence,
    'waf_events' AS raw_table,
    schema_version, parser_version
FROM security_logs.waf_events;
