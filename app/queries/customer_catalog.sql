SELECT p.id, p.name, p.email, a.city, printf('%09d', p.VAT) AS vat,
       GROUP_CONCAT(ph.phone, ', ') AS phones -- have all the phones together
FROM Pharmacy p
JOIN Address a ON a.id = p.address_id
LEFT JOIN Phones ph ON ph.pharmacy_id = p.id
GROUP BY p.id, p.name, p.email, a.city, p.VAT
ORDER BY p.name, p.id;
