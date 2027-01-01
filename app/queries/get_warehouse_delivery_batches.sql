SELECT
    m.commercial_name AS name,
    b.id AS batch_id,
    b.number AS batch_number,
    b.exp_date,
    a.quantity_delivered_per_batch AS quantity
FROM Selected_Delivery_Items_Batch a
JOIN Delivery_Items di
    ON di.delivery_id = a.delivery_id
    AND di.item_idx = a.delivery_item_idx
JOIN Batch b ON b.id = a.batch_id
JOIN Medicine m ON m.barcode = b.med_id
WHERE a.delivery_id = ?
ORDER BY di.item_idx, b.exp_date, b.id;