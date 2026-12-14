{{
    config(
        materialized='incremental',
        unique_key='order_id'
    )
}}

WITH deduped AS (
    SELECT
        CAST(order_id AS INTEGER) AS order_id,
        TRIM(CAST(customer AS VARCHAR)) AS customer,
        TRIM(CAST(category AS VARCHAR)) AS category,
        TRIM(CAST(item AS VARCHAR)) AS item,
        COALESCE(CAST(quantity AS INTEGER), 0) AS quantity,
        COALESCE(CAST(unit_price AS DOUBLE), 0.0) AS unit_price,
        UPPER(TRIM(COALESCE(CAST(status AS VARCHAR), 'UNKNOWN'))) AS status,
        CAST(updated_at AS TIMESTAMP) AS updated_at,
        ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY updated_at DESC, order_id) AS _rn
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
    status,
    updated_at
FROM deduped
WHERE _rn = 1
{% if is_incremental() %}
  AND updated_at > (SELECT COALESCE(MAX(updated_at), TIMESTAMP '1970-01-01 00:00:00') FROM {{ this }})
{% endif %}
