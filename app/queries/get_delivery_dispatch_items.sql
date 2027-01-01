SELECT
    di.order_id,
    di.order_item_idx,
    di.item_idx,
    di.quantity,
    COALESCE(
        SUM(a.quantity_delivered_per_batch), 0
    ) AS allocated_qty
FROM Delivery_Items di
LEFT JOIN Selected_Delivery_Items_Batch a
    ON a.delivery_id = di.delivery_id
    AND a.delivery_item_idx = di.item_idx
WHERE di.delivery_id = ?
GROUP BY
    di.order_id,
    di.order_item_idx,
    di.item_idx,
    di.quantity;