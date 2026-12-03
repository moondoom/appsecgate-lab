-- Bulk network exfiltration: one source emitting an abnormal volume of
-- outbound bytes toward a single destination. Bytes come from network_flows
-- only — flow records are the authoritative byte counter; http/firewall
-- byte fields describe the same traffic and would double-count.
-- Threshold: > 100 MB bytes_out per (src, dst) in 15 min (documented range
-- baseline for legitimate traffic is far lower).
-- Detection only — volume alone does not confirm data left the range.
SELECT
    f.src,
    f.source_host,
    f.dst,
    sum(f.bytes_out) AS bytes_out_total,
    count() AS flows,
    'high' AS severity,
    sum(f.bytes_out) AS triggered_value,
    format('{{"src":"{}","source_host":"{}","dst":"{}","bytes_out":{},"flows":{},"evidence_ids":"{}"}}',
        f.src, f.source_host, f.dst, sum(f.bytes_out), count(),
        arrayStringConcat(arraySlice(groupArray(f.event_id), 1, 5), ',')) AS context
FROM security_logs.network_flows AS f
WHERE f.event_time >= now() - INTERVAL 15 MINUTE
  AND f.src != ''
  AND f.dst != ''
GROUP BY f.src, f.source_host, f.dst
HAVING bytes_out_total > 104857600
ORDER BY bytes_out_total DESC
