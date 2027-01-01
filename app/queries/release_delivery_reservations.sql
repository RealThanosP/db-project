WITH shipment AS (
    SELECT order_id, order_item_idx, SUM(quantity) AS quantity
    FROM Delivery_Items
    WHERE delivery_id = ?
    GROUP BY order_id, order_item_idx
)
UPDATE Commits
SET commited_qty = 
    MAX(0, commited_qty - (
    SELECT s.quantity FROM shipment s
    WHERE s.order_id = Commits.order_id AND s.order_item_idx = Commits.order_item_idx
))
WHERE (order_id, order_item_idx) IN (SELECT order_id, order_item_idx FROM shipment);
