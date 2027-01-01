WITH stock AS (
    SELECT
        COALESCE(SUM(available_qty), 0) AS physical_stock,
        COALESCE(SUM(
            CASE
                WHEN date(exp_date) >= date('now', 'localtime')
                THEN available_qty
                ELSE 0
            END
        ), 0) AS usable_stock
    FROM Batch
    WHERE med_id = ?
),
commitments AS (
    SELECT
        COALESCE(SUM(MAX(reserved_qty, pending_qty)), 0)
            AS reserved_stock
    FROM Order_Item_Totals
    WHERE medicine_id = ?
)
SELECT
    physical_stock,
    physical_stock - usable_stock AS unusable_stock,
    reserved_stock,
    MAX(0, usable_stock - reserved_stock) AS available_stock
FROM stock
CROSS JOIN commitments;