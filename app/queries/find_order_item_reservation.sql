SELECT t.wanted_qty, t.refused_qty, t.reserved_qty, t.pending_qty, t.shipped_qty,
       COALESCE((SELECT SUM(b.available_qty) FROM Batch b
                 WHERE b.med_id = t.medicine_id AND date(b.exp_date) >= date('now')), 0) AS stock,
       COALESCE((SELECT SUM(MAX(other.reserved_qty, other.pending_qty)) FROM Order_Item_Totals other
                 WHERE other.medicine_id = t.medicine_id), 0) AS committed
FROM Order_Item_Totals t
WHERE t.order_id = ? AND t.idx = ?; -- python here
