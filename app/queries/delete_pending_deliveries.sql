DELETE FROM Delivery
WHERE order_id = ?
AND state = 'pending';