SELECT
    o.id,
    o.submit_date,
    o.exp_doa,
    o.state,
    p.name AS pharmacy_name,
    u.name AS submitted_by

FROM "Order" o

JOIN Pharmacy p
    ON p.id = o.pharmacy_id

JOIN User u
    ON u.id = o.user_id

WHERE o.id = ?
AND o.pharmacy_id = ?;