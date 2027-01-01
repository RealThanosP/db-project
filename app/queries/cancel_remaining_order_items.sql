UPDATE Order_Items
SET refused_qty = wanted_qty - COALESCE((
    SELECT SUM(di.quantity)
    FROM Delivery_Items di
    JOIN Delivery d ON d.id = di.delivery_id
    WHERE di.order_id = Order_Items.order_id
      AND di.order_item_idx = Order_Items.idx
      AND d.state IN ('dispatched', 'delivered')
), 0)
WHERE order_id = ?;