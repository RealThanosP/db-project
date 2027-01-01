SELECT
    d.id,
    d.state,
    d.dispatch_date,
    d.date_of_arrival,

    COALESCE((
        SELECT SUM(di.quantity)
        FROM Delivery_Items di
        WHERE di.delivery_id = d.id
    ), 0) AS total_packages

FROM Delivery d

JOIN "Order" o
    ON o.id = d.order_id

WHERE d.order_id = ?
AND o.pharmacy_id = ?

ORDER BY d.id;