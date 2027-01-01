SELECT o.id, o.submit_date, o.exp_doa, o.state, 
        u.name AS submitted_by,
        COUNT(DISTINCT oi.medicine_id) AS medicine_count,
        COALESCE(SUM(oi.wanted_qty * m.unit_price), 0) AS estimated_total
FROM "Order" AS o
JOIN "User" AS u ON u.id = o.user_id
LEFT JOIN Order_Items oi ON oi.order_id = o.id
LEFT JOIN Medicine m ON m.barcode = oi.medicine_id
WHERE o.pharmacy_id = ?
AND (? = 'all' OR o.user_id = ?)
GROUP BY o.id
ORDER BY o.submit_date DESC, o.id DESC;
