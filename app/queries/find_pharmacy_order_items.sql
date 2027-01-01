SELECT t.order_id, m.commercial_name AS name, t.wanted_qty, t.shipped_qty, t.refused_qty
FROM Order_Item_Totals t
JOIN "Order" o ON o.id = t.order_id
JOIN Medicine m ON m.barcode = t.medicine_id
WHERE o.pharmacy_id = ? -- python goes here
ORDER BY t.order_id, t.idx;
