-- Time spent in degraded mode, measured from 0.2 s telemetry samples.
-- dwell = number of samples in mode 'degraded' * 0.2 s.
WITH dwell AS (
    SELECT
        t.run_id,
        r.scenario_id,
        r.category,
        COUNT(*) * 0.2 AS dwell_s
    FROM telemetry t
    JOIN runs r ON t.run_id = r.run_id
    WHERE t.mode = 'degraded'
    GROUP BY t.run_id, r.scenario_id, r.category
),
scenario_agg AS (
    SELECT
        'scenario' AS scope,
        scenario_id,
        category,
        COUNT(*) AS runs_with_degraded_mode,
        AVG(dwell_s) AS mean_s,
        QUANTILE_CONT(dwell_s, 0.5) AS p50_s,
        QUANTILE_CONT(dwell_s, 0.95) AS p95_s,
        MAX(dwell_s) AS max_s
    FROM dwell
    GROUP BY scenario_id, category
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS runs_with_degraded_mode,
        AVG(dwell_s) AS mean_s,
        QUANTILE_CONT(dwell_s, 0.5) AS p50_s,
        QUANTILE_CONT(dwell_s, 0.95) AS p95_s,
        MAX(dwell_s) AS max_s
    FROM dwell
)
SELECT * FROM scenario_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, scenario_id NULLS LAST;
