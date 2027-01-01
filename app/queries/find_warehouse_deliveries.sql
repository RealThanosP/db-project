SELECT d.id, d.order_id, d.state, d.dispatch_date, p.name AS pharmacy, o.submit_date
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
JOIN Pharmacy p ON p.id = o.pharmacy_id
ORDER BY d.id DESC;
