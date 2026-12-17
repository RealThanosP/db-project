INSERT INTO Commits (order_id, order_item_idx, commited_qty) 
VALUES (?, ?, ?) -- python here
ON CONFLICT(order_id, order_item_idx) 
DO UPDATE SET commited_qty = excluded.commited_qty;
