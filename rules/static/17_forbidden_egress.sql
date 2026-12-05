-- Forbidden base-net access / direct egress: default-deny egress policy.
-- security_logs.range_allowed_flows holds the exact tuples of approved
-- flows (src_zone, dst address as exported, dst_port, proto), populated at
-- deployment by an operator. Approved base-net endpoints and the approved
-- egress proxy are rows in that table, so both base-net access and direct
-- egress are covered without any addressing baked into the rule.
-- Any observed range-zone flow with no approved tuple fires. NetFlow does
-- not reliably encode accept/deny, so no outcome=success filter is used.
-- Detection only — an accepted flow does not prove data arrived.
SELECT
    e.source_host,
    e.src,
    e.dst,
    e.dst_port,
    count() AS events,
    'critical' AS severity,
    count() AS triggered_value,
    format('{{"source_host":"{}","src":"{}","dst":"{}","dst_port":{},"events":{},"evidence_ids":"{}"}}',
        e.source_host, e.src, e.dst, e.dst_port, count(),
        arrayStringConcat(arraySlice(groupArray(e.event_id), 1, 5), ',')) AS context
FROM security_logs.network_flows AS e
LEFT ANTI JOIN security_logs.range_allowed_flows AS a
    ON e.zone = a.src_zone
    AND e.dst = a.dst
    AND e.dst_port = a.dst_port
    AND e.proto = a.proto
WHERE e.event_time >= now() - INTERVAL 10 MINUTE
  AND e.zone IN ('attacker-vlan', 'target-a-vlan', 'target-b-vlan')
  AND e.src != ''
  AND e.dst != ''
  -- NetFlow is bidirectional: response flows to ephemeral ports would fire
  -- per unique (dst, dst_port) and cannot be allowlisted. Restrict to
  -- well-known destination ports (the policy-relevant services).
  AND e.dst_port < 32768
  -- IPv6 router solicitation/ND multicast (fe80->ff02::*) is link-local
  -- control traffic, not base-net access or egress.
  AND NOT (e.src LIKE 'fe80:%' AND e.dst LIKE 'ff%')
  -- Approved destinations are policy-clean on ANY port: a flow to a
  -- registered target on an unlisted port is attack content (covered by the
  -- scan fan-out / http discovery rules), not an egress violation. Without
  -- this, one port scan fires the rule once per probed port tuple
  -- (25k+ critical incidents per window, 98.8% of all incidents).
  AND e.dst NOT IN (
      SELECT DISTINCT dst FROM security_logs.range_allowed_flows
  )
GROUP BY e.source_host, e.src, e.dst, e.dst_port
ORDER BY events DESC
