SELECT idx, reserved_qty
FROM Order_Item_Totals
WHERE order_id = ? AND reserved_qty > 0
ORDER BY idx;
