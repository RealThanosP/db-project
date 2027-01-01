DELETE FROM Selected_Delivery_Items_Batch
WHERE delivery_id IN (
    SELECT id
    FROM Delivery
    WHERE order_id = ?
    AND state = 'pending'
);