import sqlite3
from pathlib import Path
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
database = ROOT / "instance" / "pharma.sqlite"

if not database.is_file():
    raise FileNotFoundError("Database not found.")

# Fictional data for testing purposes
substances = [
    ("sample substance a", 500, "mg"),
    ("sample substance b", 200, "mg"),
    ("sample substance c", 250, "mg")
]

with closing(sqlite3.connect(database)) as db:

    db.execute("PRAGMA foreign_keys = ON")

    with db:

        medicines = db.execute("""
            SELECT m.barcode
            FROM Medicine m
            WHERE m.commercial_name LIKE '% Sample %'
            AND NOT EXISTS (
                SELECT 1
                FROM Medicine_Composition mc
                WHERE mc.barcode = m.barcode
            )
            ORDER BY m.barcode
        """).fetchall()

        for (barcode,) in medicines:

            name, content, unit = substances[
                barcode % len(substances)
            ]

            db.execute("""
                INSERT INTO Active_Substances (inn_name)
                VALUES (?)
                ON CONFLICT(inn_name) DO NOTHING
            """, (name,))

            db.execute("""
                INSERT INTO Medicine_Composition (
                    barcode,
                    substance_name,
                    content,
                    content_unit
                )
                VALUES (?, ?, ?, ?)
            """, (barcode, name, content, unit))

print(f"Compositions added to {len(medicines)} sample medicines.")