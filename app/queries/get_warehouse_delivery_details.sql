SELECT
    d.id,
    d.order_id,
    d.state,
    d.dispatch_date,
    d.date_of_arrival,
    o.exp_doa,
    p.name AS pharmacy,
    a.city,
    a.street,
    a.st_number,
    a.floor
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
JOIN Pharmacy p ON p.id = o.pharmacy_id
JOIN Address a ON a.id = d.address_id
WHERE d.id = ?;