SELECT o.state, p.address_id,
       EXISTS (SELECT 1 FROM Delivery d WHERE d.order_id = o.id AND d.state = 'pending') AS has_pending_delivery
FROM "Order" o
JOIN Pharmacy p ON p.id = o.pharmacy_id
WHERE o.id = ?;
