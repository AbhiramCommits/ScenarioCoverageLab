-- Fault injections normalized by simulated distance, by category and fleet.
-- 1,609.344 metres per mile, so rate = faults / (metres / 1,609.344) / 1000.
WITH base AS (
    SELECT
        category,
        COUNT(*) AS faults,
        SUM(distance_m) AS distance_m
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL
    GROUP BY category
),
category_agg AS (
    SELECT
        'category' AS scope,
        category,
        faults,
        distance_m / 1609.344 AS distance_miles,
        faults * 1609344.0 / NULLIF(distance_m, 0) AS fault_rate_per_1k_miles
    FROM base
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS faults,
        SUM(distance_m) / 1609.344 AS distance_miles,
        COUNT(*) * 1609344.0 / NULLIF(SUM(distance_m), 0) AS fault_rate_per_1k_miles
    FROM v_run_timeline
    WHERE fault_t IS NOT NULL
)
SELECT * FROM category_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, category NULLS LAST;
