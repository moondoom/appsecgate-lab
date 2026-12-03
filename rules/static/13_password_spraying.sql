-- Password spraying: one source failing authentication against many
-- distinct accounts. Threshold: >= 20 distinct principals with failed auth
-- per src in 10 min (spraying spreads failures across accounts, brute force
-- concentrates on one).
-- Detection only — failed logins do not imply no account was compromised.
SELECT
    a.src,
    a.source_host,
    a.service,
    uniqExact(a.principal) AS distinct_accounts,
    count() AS failures,
    'high' AS severity,
    uniqExact(a.principal) AS triggered_value,
    format('{{"src":"{}","source_host":"{}","service":"{}","distinct_accounts":{},"failures":{},"evidence_ids":"{}"}}',
        a.src, a.source_host, a.service, uniqExact(a.principal), count(),
        arrayStringConcat(arraySlice(groupArray(a.event_id), 1, 5), ',')) AS context
FROM security_logs.app_auth_events AS a
WHERE a.event_time >= now() - INTERVAL 10 MINUTE
  AND a.outcome = 'failure'
  AND a.action IN ('login', 'auth', 'password_verify')
  AND a.src != ''
  AND a.principal != ''
GROUP BY a.src, a.source_host, a.service
HAVING distinct_accounts >= 20
ORDER BY distinct_accounts DESC
