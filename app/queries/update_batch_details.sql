UPDATE Batch
SET number = :number,
    exp_date = :exp_date
WHERE id = :batch_id
AND med_id = :barcode

AND NOT EXISTS (
    SELECT 1
    FROM Batch AS b
    WHERE b.med_id = Batch.med_id
    AND b.number = :number
    AND b.id <> Batch.id
)

AND NOT EXISTS (
    SELECT 1
    FROM Selected_Delivery_Items_Batch AS s
    WHERE s.batch_id = Batch.id
)

AND NOT EXISTS (
    SELECT 1
    FROM Returns AS r
    WHERE r.batch_id = Batch.id
);