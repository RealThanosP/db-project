SELECT d.id, d.order_id, d.state, p.name AS pharmacy, o.exp_doa
FROM Delivery d
JOIN "Order" o ON o.id = d.order_id
JOIN Pharmacy p ON p.id = o.pharmacy_id
ORDER BY d.id DESC;
