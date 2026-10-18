-- Fraction of runs that required remote assistance / human intervention.
-- One row per scenario, per category, and a fleet total.
WITH base AS (
    SELECT
        scenario_id,
        category,
        CAST(ra_requested AS INTEGER) AS intervention
    FROM runs
),
scenario_agg AS (
    SELECT
        'scenario' AS scope,
        scenario_id,
        category,
        COUNT(*) AS runs,
        SUM(intervention) AS intervention_runs,
        AVG(intervention) AS intervention_rate
    FROM base
    GROUP BY scenario_id, category
),
category_agg AS (
    SELECT
        'category' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        category,
        COUNT(*) AS runs,
        SUM(intervention) AS intervention_runs,
        AVG(intervention) AS intervention_rate
    FROM base
    GROUP BY category
),
fleet AS (
    SELECT
        'fleet' AS scope,
        CAST(NULL AS VARCHAR) AS scenario_id,
        CAST(NULL AS VARCHAR) AS category,
        COUNT(*) AS runs,
        SUM(intervention) AS intervention_runs,
        AVG(intervention) AS intervention_rate
    FROM base
)
SELECT * FROM scenario_agg
UNION ALL
SELECT * FROM category_agg
UNION ALL
SELECT * FROM fleet
ORDER BY scope, scenario_id NULLS LAST, category NULLS LAST;
