SELECT
    m.barcode,
    m.commercial_name AS medicine_name,

    MAX(0,
        COALESCE((
            SELECT SUM(b.available_qty)
            FROM Batch b
            WHERE b.med_id = m.barcode
            AND date(b.exp_date) >= date('now', 'localtime')
        ), 0)

        -

        COALESCE((
            SELECT SUM(MAX(t.reserved_qty, t.pending_qty))
            FROM Order_Item_Totals t
            WHERE t.medicine_id = m.barcode
        ), 0)
    ) AS available
FROM Medicine m
WHERE m.barcode = ?;