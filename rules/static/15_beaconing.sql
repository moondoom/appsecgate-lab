-- Beaconing: repeated outbound flows from one range host to the same
-- destination spread across distinct minutes (periodic check-in pattern).
-- Threshold: >= 8 flows across >= 6 distinct minutes per (src, dst) in 1 h.
-- Detection only — periodicity is an indicator, not proof of C2.
-- Routine telemetry tuples are excluded only when explicitly registered with
-- suppress_beaconing=true; merely allowlisting a scenario C2 flow does not
-- hide it from this rule.
SELECT
    f.src,
    f.dst,
    f.dst_port,
    count() AS flows,
    uniqExact(toStartOfMinute(f.event_time)) AS active_minutes,
    'high' AS severity,
    count() AS triggered_value,
    format('{{"src":"{}","dst":"{}","dst_port":{},"flows":{},"active_minutes":{},"evidence_ids":"{}"}}',
        f.src, f.dst, f.dst_port, count(), uniqExact(toStartOfMinute(f.event_time)),
        arrayStringConcat(arraySlice(groupArray(f.event_id), 1, 5), ',')) AS context
FROM security_logs.network_flows AS f
LEFT ANTI JOIN security_logs.range_allowed_flows AS x
    ON f.zone = x.src_zone
    AND f.dst = x.dst
    AND f.dst_port = x.dst_port
    AND f.proto = x.proto
    AND x.suppress_beaconing = 1
WHERE f.event_time >= now() - INTERVAL 1 HOUR
  AND f.src != ''
  AND f.dst != ''
  AND f.outcome != 'failure'
  -- A (src, dst) pair touching many distinct ports is a scan, not a
  -- beacon: port diversity means no single service is being checked in
  -- with. Scan fan-out is covered by its own rule.
  AND (f.src, f.dst) NOT IN (
      SELECT src, dst
      FROM security_logs.network_flows
      WHERE event_time >= now() - INTERVAL 1 HOUR
      GROUP BY src, dst
      HAVING uniqExact(dst_port) > 50
  )
GROUP BY f.src, f.dst, f.dst_port
HAVING flows >= 8 AND active_minutes >= 6
ORDER BY flows DESC
