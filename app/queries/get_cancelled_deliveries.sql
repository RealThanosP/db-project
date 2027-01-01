SELECT
    cd.id,
    cd.delivery_id,
    cd.order_id,
    p.name AS pharmacy,
    cd.quantity,
    cd.expected_arrival,
    cd.cancelled_at,
    u.name AS cancelled_by
FROM Cancelled_Delivery cd
JOIN "Order" o ON o.id = cd.order_id
JOIN Pharmacy p ON p.id = o.pharmacy_id
JOIN "User" u ON u.id = cd.cancelled_by
ORDER BY cd.cancelled_at DESC, cd.id DESC;