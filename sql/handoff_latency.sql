-- Remote-assistance handoff latency (request -> operator connected) and
-- resolution latency (request -> resolved), with p50/p95 per scenario.
-- Requests that time out have no connected timestamp and remain in the
-- denominator of resolution_rate.
WITH requests AS (
    SELECT
        scenario_id,
        category,
        ra_request_t,
        ra_connected_t,
        ra_resolved_t,
        ra_connected_t - ra_request_t AS handoff_s,
        ra_resolved_t - ra_request_t AS resolution_s
    FROM v_run_timeline
    WHERE ra_request_t IS NOT NULL
),
scenario_agg AS (
    SELECT
        'scenario' AS scope,
        scenario_id,
        category,
        COUNT(*) AS requests,
        COUNT(handoff_s) AS connected,
        COUNT(resolution_s) AS resolved,
        AVG(CASE WHEN resolution_s IS NOT NULL THEN 1.0 ELSE 0.0 END) AS resolution_rate,
        QUANTILE_CONT(handoff_s, 0.5) AS handoff_p50_s,
        QUANTILE_CONT(handoff_s, 0.95) AS handoff_p95_s,
        QUANTILE_CONT(resolution_s, 0.95) AS resolution_p95_s
    FROM requests
    GROUP BY scenario_id, category
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS requests,
        COUNT(handoff_s) AS connected,
        COUNT(resolution_s) AS resolved,
        AVG(CASE WHEN resolution_s IS NOT NULL THEN 1.0 ELSE 0.0 END) AS resolution_rate,
        QUANTILE_CONT(handoff_s, 0.5) AS handoff_p50_s,
        QUANTILE_CONT(handoff_s, 0.95) AS handoff_p95_s,
        QUANTILE_CONT(resolution_s, 0.95) AS resolution_p95_s
    FROM requests
)
SELECT * FROM scenario_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, scenario_id NULLS LAST;
