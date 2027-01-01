UPDATE Stock_Movement
SET reason = ?,
    user_id = ?
WHERE batch_id = ?
AND id > ?;