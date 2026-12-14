SELECT
    d.dept_name,
    d.dept_head,
    d.floor,
    d.annual_budget,
    COUNT(e.emp_id) AS employee_count,
    COALESCE(ROUND(SUM(e.salary), 2), 0.0) AS total_payroll,
    COALESCE(ROUND(AVG(e.salary), 2), 0.0) AS avg_salary,
    ROUND(d.annual_budget - COALESCE(SUM(e.salary), 0.0), 2) AS remaining_budget
FROM {{ ref('stg_departments') }} d
LEFT JOIN {{ ref('stg_employees') }} e
    ON d.dept_name = e.department
GROUP BY d.dept_name, d.dept_head, d.floor, d.annual_budget
