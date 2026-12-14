{{
    config(
        materialized='incremental',
        unique_key='order_id'
    )
}}

SELECT
    order_id,
    customer,
    category,
    item,
    quantity,
    unit_price,
    total_amount,
    status,
    CASE WHEN status = 'COMPLETED' THEN TRUE ELSE FALSE END AS is_completed,
    updated_at
FROM {{ ref('stg_orders') }}
{% if is_incremental() %}
  WHERE updated_at > (SELECT COALESCE(MAX(updated_at), TIMESTAMP '1970-01-01 00:00:00') FROM {{ this }})
{% endif %}
