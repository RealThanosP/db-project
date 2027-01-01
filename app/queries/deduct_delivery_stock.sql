WITH shipment AS (
    SELECT batch_id, SUM(quantity_delivered_per_batch) AS quantity
    FROM Selected_Delivery_Items_Batch
    WHERE delivery_id = ?
    GROUP BY batch_id
)
UPDATE Batch
SET available_qty = available_qty - (
    SELECT s.quantity FROM shipment s WHERE s.batch_id = Batch.id
)
WHERE id IN (SELECT batch_id FROM shipment);
