-- Evaluate every scenario expectation against SQL-measured behavior.
-- Thresholds are provided by the scenario_thresholds parameter table built
-- from the YAML scenario library, not hard-coded in this query.
WITH
intervention AS (
    SELECT scenario_id, AVG(CAST(ra_requested AS INTEGER)) AS measured_value
    FROM runs
    GROUP BY scenario_id
),
tts AS (
    SELECT
        scenario_id,
        QUANTILE_CONT(safe_stop_t - fault_t, 0.95) AS measured_value
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL AND safe_stop_t IS NOT NULL
    GROUP BY scenario_id
),
handoff AS (
    SELECT
        scenario_id,
        QUANTILE_CONT(ra_connected_t - ra_request_t, 0.95) AS measured_value
    FROM v_run_timeline
    WHERE ra_request_t IS NOT NULL AND ra_connected_t IS NOT NULL
    GROUP BY scenario_id
),
reaction AS (
    SELECT
        scenario_id,
        QUANTILE_CONT(braking_t - fault_t, 0.95) AS measured_value
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL AND braking_t IS NOT NULL
    GROUP BY scenario_id
),
fault_rate AS (
    SELECT
        scenario_id,
        COUNT(*) * 1609344.0 / NULLIF(SUM(distance_m), 0) AS measured_value
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL
    GROUP BY scenario_id
),
dwell AS (
    SELECT
        r.scenario_id,
        QUANTILE_CONT(t.dwell_s, 0.95) AS measured_value
    FROM (
        SELECT run_id, COUNT(*) * 0.2 AS dwell_s
        FROM telemetry
        WHERE mode = 'degraded'
        GROUP BY run_id
    ) t
    JOIN runs r ON t.run_id = r.run_id
    GROUP BY r.scenario_id
),
resolution AS (
    SELECT
        scenario_id,
        CASE
            WHEN SUM(CAST(ra_requested AS INTEGER)) = 0 THEN NULL
            ELSE SUM(CAST(ra_resolved AS INTEGER))::DOUBLE
                 / SUM(CAST(ra_requested AS INTEGER))
        END AS measured_value
    FROM runs
    GROUP BY scenario_id
),
measured AS (
    SELECT scenario_id, 'intervention_rate' AS metric, measured_value FROM intervention
    UNION ALL
    SELECT scenario_id, 'time_to_safe_stop_s', measured_value FROM tts
    UNION ALL
    SELECT scenario_id, 'handoff_latency_p95_s', measured_value FROM handoff
    UNION ALL
    SELECT scenario_id, 'reaction_time_p95_s', measured_value FROM reaction
    UNION ALL
    SELECT scenario_id, 'fault_rate_per_1k_miles', measured_value FROM fault_rate
    UNION ALL
    SELECT scenario_id, 'degraded_mode_dwell_s', measured_value FROM dwell
    UNION ALL
    SELECT scenario_id, 'ra_resolution_rate', measured_value FROM resolution
)
SELECT
    t.scenario_id,
    t.title,
    t.category,
    t.severity,
    t.metric,
    m.measured_value,
    t.op,
    t.threshold_value,
    COALESCE(
        CASE t.op
            WHEN '<=' THEN m.measured_value <= t.threshold_value
            WHEN '<'  THEN m.measured_value < t.threshold_value
            WHEN '>=' THEN m.measured_value >= t.threshold_value
            WHEN '>'  THEN m.measured_value > t.threshold_value
            ELSE FALSE
        END,
        FALSE
    ) AS passed,
    CASE
        WHEN t.op IN ('<=', '<') THEN t.threshold_value - m.measured_value
        ELSE m.measured_value - t.threshold_value
    END AS margin
FROM scenario_thresholds t
LEFT JOIN measured m
    ON t.scenario_id = m.scenario_id
   AND t.metric = m.metric
ORDER BY t.category, t.scenario_id, t.metric;
