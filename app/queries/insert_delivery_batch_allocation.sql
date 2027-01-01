INSERT INTO "Selected_Delivery_Items_Batch"
    (delivery_item_idx, delivery_id, batch_id, quantity_delivered_per_batch)
VALUES (?, ?, ?, ?)
ON CONFLICT(delivery_item_idx, delivery_id, batch_id)
DO UPDATE SET quantity_delivered_per_batch =
    quantity_delivered_per_batch + excluded.quantity_delivered_per_batch;
