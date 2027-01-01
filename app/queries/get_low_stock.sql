WITH stock AS (
    SELECT
        m.barcode,
        m.commercial_name AS medicine_name,

        COALESCE((
            SELECT SUM(b.available_qty)
            FROM Batch b
            WHERE b.med_id = m.barcode
            AND date(b.exp_date) >= date('now', 'localtime')
        ), 0) AS valid_stock,

        COALESCE((
            SELECT SUM(MAX(t.reserved_qty, t.pending_qty))
            FROM Order_Item_Totals t
            WHERE t.medicine_id = m.barcode
        ), 0) AS reserved_stock

    FROM Medicine m
),

availability AS (
    SELECT *,
        MAX(0, valid_stock - reserved_stock) AS available
    FROM stock
)
SELECT *,
    CASE
        WHEN available = 0 THEN 'Out of stock'
        ELSE 'Low stock'
    END AS stock_status
FROM availability
WHERE available < 20
ORDER BY available, medicine_name;