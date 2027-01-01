UPDATE Medicine
SET
    commercial_name = ?,
    measure_unit = ?,
    package_qty = ?,
    unit_price = ?
WHERE barcode = ?;
