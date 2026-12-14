WITH deduped AS (
    SELECT
        TRIM(CAST(dept_name AS VARCHAR)) AS dept_name,
        TRIM(CAST(dept_head AS VARCHAR)) AS dept_head,
        COALESCE(CAST(floor AS INTEGER), 1) AS floor,
        COALESCE(CAST(annual_budget AS DOUBLE), 0.0) AS annual_budget,
        ROW_NUMBER() OVER (PARTITION BY dept_name ORDER BY dept_name) AS _rn
    FROM {{ source('bronze', 'raw_departments') }}
    WHERE dept_name IS NOT NULL
)
SELECT
    dept_name,
    dept_head,
    floor,
    annual_budget
FROM deduped
WHERE _rn = 1
