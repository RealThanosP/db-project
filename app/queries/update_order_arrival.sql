UPDATE "Order"
SET exp_doa = ?
WHERE id = ?
AND state IN (
    'new',
    'processing',
    'partially_delivered'
);
