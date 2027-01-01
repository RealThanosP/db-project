UPDATE Batch
SET available_qty = available_qty - ?
WHERE id = ?
AND available_qty >= ?
AND date(exp_date) >= date('now');