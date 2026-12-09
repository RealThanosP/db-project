SELECT p.id, p.name, a.street, a.st_number, a.city 
FROM "Pharmacy" p JOIN "Address" a ON a.id = p.address_id 
ORDER BY p.name, p.id;