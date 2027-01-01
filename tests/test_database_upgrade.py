import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.app import create_app
from app.db import initialize_database
from scripts.seed_db import seed_database


SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


class DatabaseUpgradeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "pharma.sqlite"
        self.database.touch()
        self.assertTrue(initialize_database(self.database, SCHEMA))
        seed_database(self.database, seed=42)
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys = ON")

    def snapshot(self):
        return list(self.db.iterdump())

    def test_seed_and_repeatable_upgrade_of_legacy_deliveries(self):
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Medicine_Composition").fetchone()[0], 20)
        allocations = "SELECT * FROM Selected_Delivery_Items_Batch ORDER BY 1, 2, 3"
        seeded = self.db.execute(allocations).fetchall()
        self.assertEqual(len(seeded), 16)
        with self.db:
            # Leave half of one assignment in place, like an interrupted import.
            self.db.execute("DELETE FROM Selected_Delivery_Items_Batch")
            idx, delivery, batch, quantity = seeded[0]
            self.db.execute("INSERT INTO Selected_Delivery_Items_Batch VALUES (?, ?, ?, ?)",
                            (idx, delivery, batch, quantity // 2))
            self.db.execute("DROP TABLE Cancelled_Delivery")
            for trigger in ("track_batch_insert", "track_batch_update", "track_batch_delete"):
                self.db.execute(f"DROP TRIGGER {trigger}")
            self.db.execute("DROP TABLE Stock_Movement")

        self.assertFalse(initialize_database(self.database, SCHEMA))
        self.assertEqual(self.db.execute(allocations).fetchall(), seeded)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM Cancelled_Delivery").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT movement_type, COUNT(*) FROM Stock_Movement GROUP BY 1").fetchall(),
                         [("opening_balance", 40)])
        migrated = self.snapshot()
        self.assertFalse(initialize_database(self.database, SCHEMA))
        self.assertEqual(self.snapshot(), migrated)

    def test_upgrade_failure_rolls_back_schema_and_data(self):
        with self.db:
            self.db.execute("DROP TABLE Cancelled_Delivery")
        before = self.snapshot()
        broken_schema = self.database.with_suffix(".sql")
        broken_schema.write_text(SCHEMA.read_text() + "\nSELECT * FROM missing_table;")
        with self.assertRaises(sqlite3.OperationalError):
            initialize_database(self.database, broken_schema)
        self.assertEqual(self.snapshot(), before)

    def test_legacy_dispatch_and_receipt(self):
        delivery, order = self.db.execute("SELECT id, order_id FROM Delivery ORDER BY id LIMIT 1").fetchone()
        with self.db:
            self.db.execute("DELETE FROM Selected_Delivery_Items_Batch WHERE delivery_id=?", (delivery,))
        app = create_app()
        app.config.update(TESTING=True, DATABASE=str(self.database), SECRET_KEY="test", WTF_CSRF_ENABLED=False)
        client = app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = self.db.execute("SELECT id FROM User WHERE employer_id IS NULL").fetchone()[0]
        url = f"/warehouse/deliveries/{delivery}"
        client.post(url + "/dispatch")
        self.assertEqual(self.db.execute("SELECT state FROM Delivery WHERE id=?", (delivery,)).fetchone()[0], "dispatched")
        with self.db:
            self.db.execute("UPDATE [Order] SET state='completed' WHERE id=?", (order,))
        stock = self.db.execute("SELECT id, available_qty FROM Batch ORDER BY id").fetchall()
        client.post(url + "/receive")
        self.assertEqual(self.db.execute("SELECT state FROM Delivery WHERE id=?", (delivery,)).fetchone()[0], "delivered")
        self.assertEqual(self.db.execute("SELECT state FROM [Order] WHERE id=?", (order,)).fetchone()[0], "completed")
        received = self.snapshot()
        client.post(url + "/receive")
        self.assertEqual(self.snapshot(), received)
        self.assertEqual(self.db.execute("SELECT id, available_qty FROM Batch ORDER BY id").fetchall(), stock)
