UPDATE Order_Items
SET refused_qty = wanted_qty - (
    SELECT t.shipped_qty FROM Order_Item_Totals t
    WHERE t.order_id = Order_Items.order_id AND t.idx = Order_Items.idx
)
WHERE order_id = ?;
