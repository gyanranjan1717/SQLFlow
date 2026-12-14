SELECT
    order_id,
    customer,
    category,
    item,
    quantity,
    unit_price,
    total_amount,
    status,
    CASE WHEN status = 'COMPLETED' THEN TRUE ELSE FALSE END AS is_completed
FROM {{ ref('stg_orders') }}
