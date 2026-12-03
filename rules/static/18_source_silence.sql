-- Source silence / health: an expected telemetry source that has never
-- reported, or whose latest heartbeat is older than its per-source budget
-- (stale_after_seconds in security_logs.range_expected_sources).
-- LEFT JOIN without join_use_nulls: an unmatched heartbeat yields the
-- default epoch-0 timestamp, which produces an enormous dateDiff — so
-- never-reporting sources fire exactly like stale ones, and
-- never_reported=true distinguishes them in context.
-- Silence of a source must never be read as absence of activity.
SELECT
    s.source,
    s.source_host,
    max(h.heartbeat_time) AS last_heartbeat,
    dateDiff('second', max(h.heartbeat_time), now()) AS seconds_silent,
    'medium' AS severity,
    dateDiff('second', max(h.heartbeat_time), now()) AS triggered_value,
    format('{{"source":"{}","source_host":"{}","last_heartbeat":"{}","never_reported":{},"seconds_silent":{}}}',
        s.source, s.source_host, toString(max(h.heartbeat_time)),
        max(h.heartbeat_time) = toDateTime64(0, 3, 'UTC'),
        dateDiff('second', max(h.heartbeat_time), now())) AS context
FROM security_logs.range_expected_sources AS s
LEFT JOIN security_logs.source_heartbeats AS h
    ON s.source = h.source AND s.source_host = h.source_host
GROUP BY s.source, s.source_host, s.stale_after_seconds
HAVING seconds_silent > max(s.stale_after_seconds)
ORDER BY last_heartbeat ASC
