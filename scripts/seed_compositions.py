import sqlite3
from pathlib import Path
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
database = ROOT / "instance" / "pharma.sqlite"

# Fictional data for testing purposes
substances = [
    ("sample substance a", 500, "mg"),
    ("sample substance b", 200, "mg"),
    ("sample substance c", 250, "mg")
]

def add_sample_composition(db, barcode):
    name, content, unit = substances[barcode % len(substances)]
    db.execute(
        "INSERT INTO Active_Substances (inn_name) VALUES (?) ON CONFLICT DO NOTHING",
        (name,)
    )
    db.execute("""
        INSERT INTO Medicine_Composition (barcode, substance_name, content, content_unit)
        VALUES (?, ?, ?, ?)
    """, (barcode, name, content, unit))


def main():
    if not database.is_file():
        raise FileNotFoundError(database)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        medicines = db.execute("""
            SELECT barcode FROM Medicine AS m
            WHERE commercial_name LIKE '% Sample %'
              AND NOT EXISTS (SELECT 1 FROM Medicine_Composition WHERE barcode = m.barcode)
        """).fetchall()
        for (barcode,) in medicines:
            add_sample_composition(db, barcode)
    print(f"Compositions added to {len(medicines)} sample medicines.")


if __name__ == "__main__":
    main()
