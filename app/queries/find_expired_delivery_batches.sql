SELECT 1
FROM Selected_Delivery_Items_Batch a
JOIN Batch b ON b.id = a.batch_id
WHERE a.delivery_id = ? AND (date(b.exp_date) IS NULL OR date(b.exp_date) < ?)
LIMIT 1;
