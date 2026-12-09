SELECT id, password, employer_id 
FROM "User" 
WHERE username = ? -- python input goes here
AND employer_id IS NULL;