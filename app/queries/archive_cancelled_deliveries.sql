INSERT INTO Cancelled_Delivery (
    delivery_id,
    order_id,
    quantity,
    expected_arrival,
    cancelled_by
)
SELECT
    d.id,
    d.order_id,
    COALESCE(SUM(di.quantity), 0),
    o.exp_doa,
    ?
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
LEFT JOIN Delivery_Items di ON di.delivery_id = d.id
WHERE d.order_id = ?
AND d.state = 'pending'
GROUP BY d.id, d.order_id, o.exp_doa;