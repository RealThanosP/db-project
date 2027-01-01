SELECT id, number, exp_date, available_qty
FROM Batch
WHERE med_id = ?
ORDER BY exp_date, id;