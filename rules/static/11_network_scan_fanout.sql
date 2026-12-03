-- Network scan fan-out: one source probing many distinct (dst, dst_port)
-- pairs. Counting destination tuples covers both vertical scans (many ports
-- on one host) and horizontal scans (one port across many hosts).
-- Threshold: > 100 distinct tuples per src in 10 min.
-- Detection only — does not imply the scan was blocked anywhere.
SELECT
    e.src,
    e.source_host,
    uniqExact(e.dst, e.dst_port) AS distinct_targets,
    uniqExact(e.dst) AS distinct_hosts,
    uniqExact(e.dst_port) AS distinct_ports,
    'high' AS severity,
    uniqExact(e.dst, e.dst_port) AS triggered_value,
    format('{{"src":"{}","source_host":"{}","distinct_targets":{},"distinct_hosts":{},"distinct_ports":{},"evidence_ids":"{}"}}',
        e.src, e.source_host, uniqExact(e.dst, e.dst_port),
        uniqExact(e.dst), uniqExact(e.dst_port),
        arrayStringConcat(arraySlice(groupArray(e.event_id), 1, 5), ',')) AS context
FROM security_logs.range_events AS e
WHERE e.event_time >= now() - INTERVAL 10 MINUTE
  AND e.source IN ('network_flow', 'suricata_eve', 'firewall')
  AND e.src != ''
  AND e.dst != ''
  AND e.dst_port > 0
GROUP BY e.src, e.source_host
HAVING distinct_targets > 100
ORDER BY distinct_targets DESC
