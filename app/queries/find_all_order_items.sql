SELECT oi.order_id, oi.idx, m.commercial_name AS name, m.barcode, t.wanted_qty,
       t.refused_qty, t.reserved_qty, t.pending_qty, t.shipped_qty,
       MAX(0, COALESCE((SELECT SUM(b.available_qty) FROM Batch b
                        WHERE b.med_id = m.barcode AND date(b.exp_date) >= date('now')), 0)
              - COALESCE((SELECT SUM(MAX(other.reserved_qty, other.pending_qty))
                          FROM Order_Item_Totals other WHERE other.medicine_id = m.barcode), 0)) AS available
FROM Order_Items oi
JOIN Medicine m ON m.barcode = oi.medicine_id
JOIN Order_Item_Totals t ON t.order_id = oi.order_id AND t.idx = oi.idx
ORDER BY oi.order_id, oi.idx;
