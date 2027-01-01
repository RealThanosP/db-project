import sqlite3
from pathlib import Path

db_path = (
    Path(__file__).resolve().parents[1]
    / "instance"
    / "pharma.sqlite"
)

if not db_path.is_file():
    raise FileNotFoundError(db_path)

with sqlite3.connect(db_path) as db:
    db.execute("PRAGMA foreign_keys = ON")

    db.execute("""
        CREATE TABLE IF NOT EXISTS Cancelled_Delivery (
            id INTEGER PRIMARY KEY,
            delivery_id INTEGER NOT NULL,
            order_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity >= 0),
            expected_arrival DATE,
            cancelled_at DATETIME NOT NULL
                DEFAULT CURRENT_TIMESTAMP,
            cancelled_by INTEGER NOT NULL,
            FOREIGN KEY (order_id) REFERENCES "Order"(id),
            FOREIGN KEY (cancelled_by) REFERENCES "User"(id)
        );
    """)

db.close()

print("Cancelled_Delivery table is ready.")