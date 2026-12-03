-- HTTP discovery: one client requesting many distinct paths or generating
-- many 404 responses (path enumeration / content discovery) against range
-- web services. Threshold: > 50 distinct paths or > 50 404s per src in
-- 10 min. Other failure codes are ignored here — they are not discovery
-- signal.
-- Detection only — discovery traffic does not imply exploitation succeeded.
SELECT
    h.src,
    h.source_host,
    uniqExact(h.path) AS distinct_paths,
    countIf(h.status_code = 404) AS not_found_count,
    'medium' AS severity,
    greatest(uniqExact(h.path), countIf(h.status_code = 404)) AS triggered_value,
    format('{{"src":"{}","source_host":"{}","distinct_paths":{},"not_found":{},"evidence_ids":"{}"}}',
        h.src, h.source_host, uniqExact(h.path), countIf(h.status_code = 404),
        arrayStringConcat(arraySlice(groupArray(h.event_id), 1, 5), ',')) AS context
FROM security_logs.http_access_events AS h
WHERE h.event_time >= now() - INTERVAL 10 MINUTE
  AND h.src != ''
  AND h.path != ''
GROUP BY h.src, h.source_host
HAVING distinct_paths > 50 OR not_found_count > 50
ORDER BY triggered_value DESC
