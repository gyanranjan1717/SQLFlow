WITH deduped AS (
    SELECT
        CAST(emp_id AS INTEGER) AS emp_id,
        TRIM(CAST(name AS VARCHAR)) AS name,
        TRIM(CAST(department AS VARCHAR)) AS department,
        TRIM(CAST(role AS VARCHAR)) AS role,
        COALESCE(CAST(salary AS DOUBLE), 0.0) AS salary,
        COALESCE(CAST(experience AS INTEGER), 0) AS experience,
        COALESCE(CAST(rating AS DOUBLE), 0.0) AS rating,
        ROW_NUMBER() OVER (PARTITION BY emp_id ORDER BY emp_id) AS _rn
    FROM {{ source('bronze', 'raw_employees') }}
    WHERE emp_id IS NOT NULL
)
SELECT
    emp_id,
    name,
    department,
    role,
    salary,
    experience,
    rating
FROM deduped
WHERE _rn = 1
