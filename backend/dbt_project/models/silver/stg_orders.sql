WITH deduped AS (
    SELECT
        CAST(order_id AS INTEGER) AS order_id,
        TRIM(CAST(customer AS VARCHAR)) AS customer,
        TRIM(CAST(category AS VARCHAR)) AS category,
        TRIM(CAST(item AS VARCHAR)) AS item,
        COALESCE(CAST(quantity AS INTEGER), 0) AS quantity,
        COALESCE(CAST(unit_price AS DOUBLE), 0.0) AS unit_price,
        UPPER(TRIM(COALESCE(CAST(status AS VARCHAR), 'UNKNOWN'))) AS status,
        ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY order_id) AS _rn
    FROM {{ source('bronze', 'raw_orders') }}
    WHERE order_id IS NOT NULL
)
SELECT
    order_id,
    customer,
    category,
    item,
    quantity,
    unit_price,
    ROUND(quantity * unit_price, 2) AS total_amount,
    status
FROM deduped
WHERE _rn = 1
