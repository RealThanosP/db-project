-- Returns the order state and if the order has a delivery linked to it with pending status
SELECT o.state,
       EXISTS (SELECT 1 FROM Delivery d WHERE d.order_id = o.id AND d.state = 'pending') AS has_pending_delivery
FROM "Order" o
WHERE o.id = ?; -- python goes here
