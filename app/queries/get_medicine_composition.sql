SELECT substance_name, content, content_unit
FROM Medicine_Composition
WHERE barcode = ?
ORDER BY substance_name;