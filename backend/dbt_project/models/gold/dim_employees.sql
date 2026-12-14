SELECT
    e.emp_id,
    e.name,
    e.department,
    e.role,
    e.salary,
    e.experience,
    e.rating,
    d.dept_head,
    d.floor AS office_floor,
    CASE
        WHEN e.salary >= 100000 THEN 'Executive'
        WHEN e.salary >= 70000 THEN 'Senior'
        ELSE 'Standard'
    END AS compensation_band
FROM {{ ref('stg_employees') }} e
LEFT JOIN {{ ref('stg_departments') }} d
    ON e.department = d.dept_name
