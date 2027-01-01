SELECT
    sm.id,
    sm.batch_id,
    sm.batch_number,
    sm.medicine_barcode,
    sm.medicine_name,
    sm.old_quantity,
    sm.new_quantity,

    sm.new_quantity - sm.old_quantity AS quantity_change,

    sm.movement_type,
    sm.reason,

    COALESCE(u.name, 'System / Unknown') AS performed_by,

    datetime(sm.movement_date, 'localtime') AS movement_date

FROM Stock_Movement sm
LEFT JOIN User u
    ON sm.user_id = u.id

ORDER BY sm.id DESC
LIMIT 100;