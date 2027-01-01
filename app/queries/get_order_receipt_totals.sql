SELECT
    o.id,
    o.state,
    COALESCE(
        SUM(t.wanted_qty - t.refused_qty), 0
    ) AS required_qty,
    COALESCE(SUM(t.shipped_qty), 0) AS shipped_qty,
    COALESCE((
        SELECT SUM(di.quantity)
        FROM Delivery_Items di
        JOIN Delivery d ON d.id = di.delivery_id
        WHERE di.order_id = o.id
        AND d.state = 'delivered'
    ), 0) AS delivered_qty
FROM "Order" o
LEFT JOIN Order_Item_Totals t ON t.order_id = o.id
WHERE o.id = ?
GROUP BY o.id, o.state;