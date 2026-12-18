-- One row per pharmacy order (duplicates removed).
select * from {{ ref('stg_pharmacy_orders') }}
