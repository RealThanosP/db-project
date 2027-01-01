WITH outstanding AS (
    SELECT di.item_idx AS idx, oi.medicine_id,
           di.quantity - COALESCE(SUM(a.quantity_delivered_per_batch), 0) AS required_qty
    FROM Delivery_Items di
    JOIN Order_Items oi ON oi.order_id = di.order_id AND oi.idx = di.order_item_idx
    LEFT JOIN Selected_Delivery_Items_Batch a
        ON a.delivery_id = di.delivery_id AND a.delivery_item_idx = di.item_idx
    WHERE di.delivery_id = ?
    GROUP BY di.item_idx
), pending_batch_quantities AS (
    SELECT allocation.batch_id, SUM(allocation.quantity_delivered_per_batch) AS quantity
    FROM Selected_Delivery_Items_Batch allocation
    JOIN Delivery d ON d.id = allocation.delivery_id
    WHERE d.state = 'pending'
    GROUP BY allocation.batch_id
), eligible_batches AS (
    SELECT b.id, b.med_id, date(b.exp_date) AS exp_date,
    b.available_qty - COALESCE(pending.quantity, 0) AS batch_available
    FROM Batch b
    LEFT JOIN pending_batch_quantities pending ON pending.batch_id = b.id
    WHERE date(b.exp_date) >= ?
)
SELECT t.idx, t.required_qty, b.id AS batch_id, b.batch_available
FROM outstanding t
LEFT JOIN eligible_batches b ON b.med_id = t.medicine_id AND b.batch_available > 0
WHERE t.required_qty > 0
ORDER BY t.idx, b.exp_date, b.id;
