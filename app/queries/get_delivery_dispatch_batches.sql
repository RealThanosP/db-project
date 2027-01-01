SELECT
    b.id AS batch_id,
    b.available_qty,
    b.exp_date,
    SUM(a.quantity_delivered_per_batch) AS quantity,
    CASE
        WHEN date(b.exp_date) IS NULL
          OR date(b.exp_date) < date('now')
        THEN 1
        ELSE 0
    END AS expired
FROM Selected_Delivery_Items_Batch a
JOIN Batch b ON b.id = a.batch_id
WHERE a.delivery_id = ?
GROUP BY b.id, b.available_qty, b.exp_date;