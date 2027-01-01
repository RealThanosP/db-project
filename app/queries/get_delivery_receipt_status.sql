SELECT
    d.id,
    d.order_id,
    d.state,
    d.dispatch_date,
    d.date_of_arrival,
    o.pharmacy_id,
    o.state AS order_state
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
WHERE d.id = ?;