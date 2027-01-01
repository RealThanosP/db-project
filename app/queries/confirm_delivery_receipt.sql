UPDATE Delivery
SET state = 'delivered',
    date_of_arrival = CURRENT_TIMESTAMP
WHERE id = ?
AND state = 'dispatched';