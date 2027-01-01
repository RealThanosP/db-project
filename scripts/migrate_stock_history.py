import sqlite3
from pathlib import Path
from datetime import datetime
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "instance" / "pharma.sqlite"

if not DATABASE.exists():
    raise FileNotFoundError("Database not found.")

schema = (ROOT / "schema.sql").read_text(
    encoding="utf-8-sig"
)

_, start, remaining = schema.partition(
    "-- Stock movement history"
)

migration_sql, end, _ = remaining.partition(
    "-- End stock movement history"
)

if not start or not end:
    raise RuntimeError("Stock history section not found.")

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

backup_path = DATABASE.with_name(
    f"pharma-backup-{timestamp}.sqlite"
)

with closing(sqlite3.connect(DATABASE)) as db:

    with closing(sqlite3.connect(backup_path)) as backup:
        db.backup(backup)

    db.execute("PRAGMA foreign_keys = ON")

    try:
        db.executescript(
            "BEGIN IMMEDIATE;\n" + migration_sql
        )

        result = db.execute("""
            INSERT INTO Stock_Movement (
                batch_id,
                batch_number,
                medicine_barcode,
                medicine_name,
                old_quantity,
                new_quantity,
                movement_type,
                reason
            )
            SELECT
                b.id,
                b.number,
                b.med_id,
                m.commercial_name,
                0,
                b.available_qty,
                'opening_balance',
                'Opening balance at migration'
            FROM Batch b
            JOIN Medicine m ON m.barcode = b.med_id
            WHERE NOT EXISTS (
                SELECT 1
                FROM Stock_Movement s
                WHERE s.batch_id = b.id
            )
        """)

        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Foreign key violations found.")

        db.commit()

    except Exception:
        db.rollback()
        raise

    print("Stock movement history created successfully.")
    print("Opening balances added:", result.rowcount)
    print("Backup saved:", backup_path)