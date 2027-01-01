UPDATE Commits
SET commited_qty = MAX(0, commited_qty - ?)
WHERE order_id = ?
AND order_item_idx = ?;