DELETE FROM Delivery_Items
WHERE delivery_id IN (
    SELECT id
    FROM Delivery
    WHERE order_id = ?
    AND state = 'pending'
);