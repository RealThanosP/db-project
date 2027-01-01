SELECT
    t.idx,
    m.commercial_name AS name,
    m.barcode,
    t.wanted_qty,
    COALESCE((
        SELECT SUM(di.quantity)
        FROM Delivery_Items di
        WHERE di.delivery_id = d.id
        AND di.order_id = t.order_id
        AND di.order_item_idx = t.idx
    ), 0) AS delivery_qty,
    t.shipped_qty,
    t.pending_qty,
    t.refused_qty,
    MAX(0,
        t.wanted_qty - t.refused_qty
        - t.shipped_qty - t.pending_qty
    ) AS remaining_qty
FROM Delivery d
JOIN Order_Item_Totals t ON t.order_id = d.order_id
JOIN Medicine m ON m.barcode = t.medicine_id
WHERE d.id = ?
ORDER BY t.idx;