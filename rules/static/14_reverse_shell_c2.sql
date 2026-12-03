-- Reverse shell / C2 evidence: shell-capable tooling executed on range
-- hosts. Executables are matched on their basename so full paths
-- (/usr/bin/nc, custom locations) match as well as bare names.
-- Two families, deliberately disjoint to avoid generic false positives:
--   * forwarding tools (nc/ncat/netcat/socat/telnet) are evidence on exec
--     alone on a range host;
--   * interpreters (bash/sh/python/perl/php) only when arguments contain an
--     explicit network indicator (/dev/tcp, socket module, 'reverse').
-- Presence of the event does not imply the connection succeeded.
SELECT
    h.source_host,
    h.exe,
    count() AS events,
    'critical' AS severity,
    count() AS triggered_value,
    format('{{"source_host":"{}","exe":"{}","events":{},"evidence_ids":"{}"}}',
        h.source_host, h.exe, count(),
        arrayStringConcat(arraySlice(groupArray(h.event_id), 1, 5), ',')) AS context
FROM security_logs.host_container_events AS h
WHERE h.event_time >= now() - INTERVAL 10 MINUTE
  AND h.action = 'execve'
  AND h.outcome = 'success'
  AND (
      splitByChar('/', lower(h.exe))[-1] IN ('nc', 'ncat', 'netcat', 'socat', 'telnet')
      OR (
          splitByChar('/', lower(h.exe))[-1] IN ('bash', 'sh', 'python', 'python3', 'perl', 'php')
          AND (
              positionCaseInsensitive(h.exe_args, '/dev/tcp/') > 0
              OR positionCaseInsensitive(h.exe_args, 'socket') > 0
              OR positionCaseInsensitive(h.exe_args, 'reverse') > 0
          )
      )
  )
GROUP BY h.source_host, h.exe
ORDER BY events DESC
