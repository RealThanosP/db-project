SELECT di.delivery_id, m.commercial_name AS name, di.quantity
FROM Delivery_Items di
JOIN Order_Items oi ON oi.order_id = di.order_id AND oi.idx = di.order_item_idx
JOIN Medicine m ON m.barcode = oi.medicine_id
ORDER BY di.delivery_id, di.item_idx;
