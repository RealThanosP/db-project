SELECT d.id, d.order_id, d.state, o.state AS order_state, o.submit_date,
       EXISTS (SELECT 1 FROM Delivery other WHERE other.order_id = d.order_id
               AND other.id <> d.id AND other.state = 'pending') AS has_other_pending_delivery
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
WHERE d.id = ?;
