INSERT INTO Active_Substances (inn_name)
VALUES (?)
ON CONFLICT(inn_name) DO NOTHING;