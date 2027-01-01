UPDATE Delivery
SET state = 'dispatched',
    dispatch_date = CURRENT_TIMESTAMP
WHERE id = ?
AND state = 'pending';