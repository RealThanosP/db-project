import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.app import create_app
from app.db import initialize_database


class SubmitOrderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        database = Path(self.directory.name) / "test.sqlite"
        initialize_database(database, Path(__file__).resolve().parents[1] / "schema.sql")
        with closing(sqlite3.connect(database)) as db, db:
            address_id = db.execute('INSERT INTO "Address" (city, street) VALUES (?, ?)', ("City", "Street")).lastrowid
            self.pharmacy_id = db.execute('INSERT INTO "Pharmacy" (VAT, name, address_id) VALUES (?, ?, ?)', (1, "Pharmacy", address_id)).lastrowid
            self.user_id = db.execute('INSERT INTO "User" (username, name, password, employer_id) VALUES (?, ?, ?, ?)', ("user", "User", "hash", self.pharmacy_id)).lastrowid
            db.execute('INSERT INTO "Medicine" VALUES (?, ?, ?, ?, ?)', (123, "Medicine", "tablet", 10, 2.5))
        self.database = database
        app = create_app()
        app.config.update(TESTING=True, DATABASE=str(database), SECRET_KEY="test", WTF_CSRF_ENABLED=False)
        self.client = app.test_client()

    def login(self):
        with self.client.session_transaction() as session:
            session["user_id"] = self.user_id

    def test_requires_a_pharmacy_session(self):
        response = self.client.post("/order", json={"items": [{"barcode": "123", "quantity": 2}]})
        self.assertEqual(response.status_code, 401)

    def test_order_and_items_are_recorded(self):
        self.login()
        response = self.client.post("/order", json={"user_id": str(self.user_id), "items": [{"barcode": "123", "quantity": 2}]})
        self.assertEqual(response.status_code, 201)
        order_id = response.get_json()["order_id"]
        self.assertIsInstance(order_id, int)
        with closing(sqlite3.connect(self.database)) as db, db:
            self.assertEqual(db.execute('SELECT user_id, pharmacy_id, state FROM "Order"').fetchone(), (self.user_id, self.pharmacy_id, "new"))
            self.assertEqual(db.execute('SELECT order_id, medicine_id, wanted_qty FROM "Order_Items"').fetchone(), (order_id, 123, 2))

    def test_invalid_items_do_not_create_an_order(self):
        self.login()
        for items in ([{"barcode": "123", "quantity": 0}],
                      [{"barcode": "123", "quantity": 1}, {"barcode": "999", "quantity": 1}]):
            self.assertEqual(self.client.post("/order", json={"items": items}).status_code, 400)
        with closing(sqlite3.connect(self.database)) as db, db:
            self.assertEqual(db.execute('SELECT count(*) FROM "Order"').fetchone()[0], 0)

    def test_order_history_is_shared_only_with_the_same_pharmacy(self):
        self.login()
        self.assertIn(b"No orders for this pharmacy yet.", self.client.get("/pharmacy").data)
        response = self.client.post("/order", json={"items": [{"barcode": "123", "quantity": 3}]})
        own_order = response.get_json()["order_id"]

        with closing(sqlite3.connect(self.database)) as db, db:
            address_id = db.execute('SELECT address_id FROM Pharmacy WHERE id = ?', (self.pharmacy_id,)).fetchone()[0]
            other_pharmacy = db.execute(
                'INSERT INTO Pharmacy (VAT, name, address_id) VALUES (2, ?, ?)', ("Other", address_id)
            ).lastrowid
            for name, pharmacy_id in (("Colleague", self.pharmacy_id), ("Outside employee", other_pharmacy)):
                user_id = db.execute(
                    'INSERT INTO "User" (username, name, password, employer_id) VALUES (?, ?, ?, ?)',
                    (name, name, "hash", pharmacy_id),
                ).lastrowid
                db.execute(
                    'INSERT INTO "Order" (submit_date, state, user_id, pharmacy_id) VALUES (?, ?, ?, ?)',
                    ("2025-01-01", "processing", user_id, pharmacy_id),
                )

        page = self.client.get("/pharmacy", query_string={"pharmacy_id": other_pharmacy}).get_data(as_text=True)
        self.assertIn(f"#ORD-{own_order}<", page)
        self.assertIn("€7.50", page)
        self.assertIn("€0.00", page)
        self.assertIn("Colleague", page)
        self.assertNotIn("Outside employee", page)


if __name__ == "__main__":
    unittest.main()
