SELECT
    o.id,
    o.submit_date,
    o.exp_doa,
    CASE
        WHEN o.state IN ('processing', 'partially_delivered')
        AND EXISTS (
            SELECT 1
            FROM Order_Item_Totals t
            WHERE t.order_id = o.id
            AND t.shipped_qty > 0
        )
        AND NOT EXISTS (
            SELECT 1
            FROM Order_Item_Totals t
            WHERE t.order_id = o.id
            AND t.wanted_qty > t.refused_qty + t.shipped_qty
        )
        THEN 'awaiting_receipt'
        ELSE o.state
    END AS state,
    p.name AS pharmacy,
    u.name AS submitted_by,
    COUNT(oi.idx) AS medicine_count,
    COALESCE(SUM(oi.wanted_qty * m.unit_price), 0)
        AS estimated_total
FROM "Order" o
JOIN Pharmacy p ON p.id = o.pharmacy_id
JOIN "User" u ON u.id = o.user_id
LEFT JOIN Order_Items oi ON oi.order_id = o.id
LEFT JOIN Medicine m ON m.barcode = oi.medicine_id
GROUP BY o.id
ORDER BY o.submit_date DESC, o.id DESC;