SELECT
    t.idx,
    m.barcode,
    m.commercial_name AS medicine_name,

    t.wanted_qty AS requested_qty,
    t.refused_qty AS cancelled_qty,
    t.shipped_qty,

    MAX(0,
        t.wanted_qty - t.refused_qty - t.shipped_qty
    ) AS remaining_qty,

    m.unit_price AS current_unit_price,
    t.wanted_qty * m.unit_price AS estimated_total

FROM Order_Item_Totals t

JOIN Medicine m
    ON m.barcode = t.medicine_id

JOIN "Order" o
    ON o.id = t.order_id

WHERE t.order_id = ?
AND o.pharmacy_id = ?

ORDER BY t.idx;