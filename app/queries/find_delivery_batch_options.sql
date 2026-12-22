WITH pending_batch_quantities AS (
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
    WHERE b.exp_date >= date('now')
)
SELECT t.idx, t.reserved_qty AS reserved_for_delivery, b.id AS batch_id, b.batch_available
FROM Order_Item_Totals t
LEFT JOIN eligible_batches b ON b.med_id = t.medicine_id AND b.batch_available > 0
WHERE t.order_id = ? AND t.reserved_qty > 0
ORDER BY t.idx, b.exp_date, b.id;
