SELECT oi.order_id, m.commercial_name AS name, m.barcode, t.wanted_qty,
       t.refused_qty, t.reserved_qty, t.pending_qty, t.shipped_qty
FROM Order_Items oi
JOIN Medicine m ON m.barcode = oi.medicine_id
JOIN Order_Item_Totals t ON t.order_id = oi.order_id AND t.idx = oi.idx
ORDER BY oi.order_id, oi.idx;
