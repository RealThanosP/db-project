SELECT
    d.id,
    d.order_id,
    d.state,
    p.name AS pharmacy,
    o.exp_doa,
    d.dispatch_date,
    d.date_of_arrival,
    COALESCE((
        SELECT SUM(di.quantity)
        FROM Delivery_Items di
        WHERE di.delivery_id = d.id
    ), 0) AS packages
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
JOIN Pharmacy p ON p.id = o.pharmacy_id
ORDER BY d.id DESC;