-- Reaction timing: fault injection -> fault detected, and fault injection ->
-- braking started. The p95 braking latency is the published reaction metric.
WITH reaction AS (
    SELECT
        scenario_id,
        category,
        detected_t - fault_t AS detection_latency_s,
        braking_t - fault_t AS reaction_latency_s
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL
      AND detected_t IS NOT NULL
      AND braking_t IS NOT NULL
),
scenario_agg AS (
    SELECT
        'scenario' AS scope,
        scenario_id,
        category,
        COUNT(*) AS runs,
        AVG(detection_latency_s) AS detection_mean_s,
        QUANTILE_CONT(detection_latency_s, 0.5) AS detection_p50_s,
        QUANTILE_CONT(detection_latency_s, 0.95) AS detection_p95_s,
        QUANTILE_CONT(reaction_latency_s, 0.5) AS reaction_p50_s,
        QUANTILE_CONT(reaction_latency_s, 0.95) AS reaction_p95_s
    FROM reaction
    GROUP BY scenario_id, category
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS runs,
        AVG(detection_latency_s) AS detection_mean_s,
        QUANTILE_CONT(detection_latency_s, 0.5) AS detection_p50_s,
        QUANTILE_CONT(detection_latency_s, 0.95) AS detection_p95_s,
        QUANTILE_CONT(reaction_latency_s, 0.5) AS reaction_p50_s,
        QUANTILE_CONT(reaction_latency_s, 0.95) AS reaction_p95_s
    FROM reaction
)
SELECT * FROM scenario_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, scenario_id NULLS LAST;
