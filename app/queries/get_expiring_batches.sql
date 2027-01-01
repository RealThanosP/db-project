SELECT
    b.id AS batch_id,
    b.number AS batch_number,
    m.barcode,
    m.commercial_name AS medicine_name,
    b.available_qty,
    b.exp_date,

    CAST(
        julianday(date(b.exp_date)) -
        julianday(date('now', 'localtime'))
        AS INTEGER
    ) AS days_left,

    CASE
        WHEN date(b.exp_date) < date('now', 'localtime')
            THEN 'Expired'
        ELSE 'Expiring soon'
    END AS expiry_status
FROM Batch b
JOIN Medicine m
    ON b.med_id = m.barcode
WHERE b.available_qty > 0
AND date(b.exp_date) <= date('now', 'localtime', '+30 days')
ORDER BY date(b.exp_date), m.commercial_name, b.id;