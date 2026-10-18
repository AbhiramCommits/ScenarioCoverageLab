-- Time from fault injection to safe-stop completion, per run then aggregated.
-- The scenario pass/fail threshold uses the 95th percentile; mean/p50/max are
-- reported for engineering review.
WITH tts AS (
    SELECT
        scenario_id,
        category,
        safe_stop_t - fault_t AS time_to_safe_stop_s
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL
      AND safe_stop_t IS NOT NULL
      AND safe_stop_t >= fault_t
),
scenario_agg AS (
    SELECT
        'scenario' AS scope,
        scenario_id,
        category,
        COUNT(*) AS runs,
        AVG(time_to_safe_stop_s) AS mean_s,
        QUANTILE_CONT(time_to_safe_stop_s, 0.5) AS p50_s,
        QUANTILE_CONT(time_to_safe_stop_s, 0.95) AS p95_s,
        MAX(time_to_safe_stop_s) AS max_s
    FROM tts
    GROUP BY scenario_id, category
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS runs,
        AVG(time_to_safe_stop_s) AS mean_s,
        QUANTILE_CONT(time_to_safe_stop_s, 0.5) AS p50_s,
        QUANTILE_CONT(time_to_safe_stop_s, 0.95) AS p95_s,
        MAX(time_to_safe_stop_s) AS max_s
    FROM tts
)
SELECT * FROM scenario_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, scenario_id NULLS LAST;
