UPDATE Delivery
SET state = 'dispatched', dispatch_date = ?
WHERE id = ? AND state = 'pending';
