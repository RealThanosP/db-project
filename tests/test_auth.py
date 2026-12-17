import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from app.app import create_app
from app.db import initialize_database


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "test.sqlite"
        initialize_database(self.database, Path(__file__).resolve().parents[1] / "schema.sql")
        with closing(sqlite3.connect(self.database)) as db, db:
            self.address_id = db.execute('INSERT INTO "Address" (city, street) VALUES (?, ?)', ("City", "Street")).lastrowid
            self.pharmacy_id = db.execute('INSERT INTO "Pharmacy" (VAT, name, address_id) VALUES (?, ?, ?)', (123456789, "Existing", self.address_id)).lastrowid
            self.staff_id = db.execute('INSERT INTO "User" (username, name, password, employer_id) VALUES (?, ?, ?, ?)', ("staff", "Staff", generate_password_hash("test-password"), None)).lastrowid
        app = create_app()
        app.config.update(TESTING=True, DATABASE=str(self.database), SECRET_KEY="test", WTF_CSRF_ENABLED=False)
        self.client = app.test_client()

    def form(self, **extra):
        return {"name": "Alice", "username": "alice", "password": "password1", "confirm_password": "password1", **extra}

    def test_register_existing_and_submit_order(self):
        response = self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id))
        self.assertEqual(response.status_code, 302)
        with closing(sqlite3.connect(self.database)) as db, db:
            password, employer = db.execute('SELECT password, employer_id FROM "User" WHERE username = ?', ("alice",)).fetchone()
            self.assertTrue(check_password_hash(password, "password1"))
            self.assertEqual(employer, self.pharmacy_id)
            db.execute('INSERT INTO "Medicine" VALUES (?, ?, ?, ?, ?)', (123, "Medicine", "tablet", 10, 2.5))
        response = self.client.post("/order", json={"items": [{"barcode": "123", "quantity": 2}]})
        self.assertEqual(response.status_code, 201)

    def test_register_new_pharmacy(self):
        response = self.client.post("/register", data=self.form(pharmacy_mode="new", pharmacy_name="New Pharmacy", vat="987654321", city="Patras", street="Main"))
        self.assertEqual(response.status_code, 302)
        with closing(sqlite3.connect(self.database)) as db, db:
            user_id, pharmacy_name, city = db.execute(
                'SELECT u.id, p.name, a.city FROM "User" u '
                'JOIN "Pharmacy" p ON p.id = u.employer_id '
                'JOIN "Address" a ON a.id = p.address_id WHERE u.username = ?', ("alice",)
            ).fetchone()
        self.assertEqual((pharmacy_name, city), ("New Pharmacy", "Patras"))
        with self.client.session_transaction() as session:
            self.assertEqual(session["user_id"], user_id)

    def test_registration_validation_and_role_access(self):
        self.assertEqual(self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id="missing")).status_code, 200)
        self.assertEqual(self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id, confirm_password="wrong")).status_code, 200)
        with closing(sqlite3.connect(self.database)) as db, db:
            self.assertIsNone(db.execute('SELECT id FROM "User" WHERE username = ?', ("alice",)).fetchone())
        self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id))
        self.assertEqual(self.client.get("/warehouse").status_code, 403)
        self.client.post("/logout")
        self.assertEqual(self.client.get("/pharmacy").status_code, 302)

    def test_login_failure_and_warehouse_login(self):
        self.assertIn(b"Invalid workplace, username or password", self.client.post("/login", data={"workplace": "warehouse", "username": "staff", "password": "wrong"}).data)
        self.assertEqual(self.client.post("/login", data={"workplace": "warehouse", "username": "staff", "password": "test-password"}).location, "/warehouse")
        self.assertEqual(self.client.get("/pharmacy").status_code, 403)

    def test_usernames_are_scoped_to_the_selected_pharmacy(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            other_id = db.execute('INSERT INTO "Pharmacy" (VAT, name, address_id) VALUES (?, ?, ?)', (222222222, "Other", self.address_id)).lastrowid
        self.assertEqual(self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id)).status_code, 302)
        self.client.post("/logout")
        response = self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id))
        self.assertIn(b"already in use at this pharmacy", response.data)
        self.assertEqual(self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=other_id, password="password2", confirm_password="password2")).status_code, 302)
        self.client.post("/logout")
        self.assertIn(b"Invalid workplace", self.client.post("/login", data={"workplace": f"pharmacy:{other_id}", "username": "alice", "password": "password1"}).data)
        self.assertEqual(self.client.post("/login", data={"workplace": f"pharmacy:{self.pharmacy_id}", "username": "alice", "password": "password1"}).location, "/pharmacy")
        with closing(sqlite3.connect(self.database)) as db:
            users = db.execute('SELECT id, employer_id FROM "User" WHERE username = ?', ("alice",)).fetchall()
            self.assertEqual(len(users), 2)
            self.assertNotEqual(users[0][0], users[1][0])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('INSERT INTO "User" (username, name, password, employer_id) VALUES (?, ?, ?, ?)', ("alice", "A", "hash", self.pharmacy_id))

    def test_changed_account_rejects_stale_cart(self):
        self.client.post("/register", data=self.form(pharmacy_mode="existing", pharmacy_id=self.pharmacy_id))
        response = self.client.post("/order", json={"user_id": self.staff_id, "items": [{"barcode": "123", "quantity": 1}]})
        self.assertEqual(response.status_code, 403)

    def test_csrf_is_required(self):
        self.client.application.config["WTF_CSRF_ENABLED"] = True
        self.assertEqual(self.client.post("/login", data={"workplace": "warehouse", "username": "staff", "password": "test-password"}).status_code, 400)
        self.assertEqual(self.client.post("/register", data=self.form()).status_code, 400)
        self.assertEqual(self.client.post("/logout").status_code, 400)
