import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.app import create_app
from app.db import initialize_database


class WarehouseOrderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / 'test.sqlite'
        initialize_database(self.database, Path(__file__).resolve().parents[1] / 'schema.sql')
        with closing(sqlite3.connect(self.database)) as db, db:
            address = db.execute('INSERT INTO Address (city, street) VALUES (?, ?)', ('Patras', 'Street')).lastrowid
            pharmacy = db.execute('INSERT INTO Pharmacy (VAT, name, address_id) VALUES (?, ?, ?)', (123, 'Central Pharmacy', address)).lastrowid
            self.pharmacy_user = db.execute('INSERT INTO User (username, name, password, employer_id) VALUES (?, ?, ?, ?)', ('pharmacy', 'Pharmacist', 'hash', pharmacy)).lastrowid
            self.staff = db.execute('INSERT INTO User (username, name, password) VALUES (?, ?, ?)', ('staff', 'Staff', 'hash')).lastrowid
            db.execute('INSERT INTO Medicine VALUES (?, ?, ?, ?, ?)', (123, 'Aspirin', 'tablet', 10, 2.5))
            self.order = db.execute('INSERT INTO "Order" (submit_date, state, user_id, pharmacy_id) VALUES (?, ?, ?, ?)', ('2026-12-01', 'new', self.pharmacy_user, pharmacy)).lastrowid
            db.execute('INSERT INTO Order_Items (order_id, idx, wanted_qty, refused_qty, medicine_id) VALUES (?, 1, 3, 0, 123)', (self.order,))
            self.other = db.execute('INSERT INTO "Order" (submit_date, state, user_id, pharmacy_id) VALUES (?, ?, ?, ?)', ('2026-12-02', 'processing', self.pharmacy_user, pharmacy)).lastrowid
        app = create_app()
        app.config.update(TESTING=True, DATABASE=str(self.database), SECRET_KEY='test', WTF_CSRF_ENABLED=False)
        self.client = app.test_client()

    def login(self, user_id):
        with self.client.session_transaction() as session:
            session['user_id'] = user_id

    def test_orders_filter_search_and_details(self):
        self.login(self.staff)
        page = self.client.get('/warehouse', query_string={'order_status': 'all', 'order_q': 'cntrl asprn'}).get_data(as_text=True)
        self.assertIn(f'data-id="{self.order}"', page)
        self.assertIn('Requested: 3', page)
        self.assertIn('€7.50', page)
        self.assertIn('No medicines in this order.', page)
        from html.parser import HTMLParser
        class Rows(HTMLParser):
            def __init__(self):
                super().__init__()
                self.rows = {}
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'tr' and 'data-order' in attrs:
                    self.rows[int(attrs['data-id'])] = 'hidden' not in attrs
        rows = Rows()
        rows.feed(page)
        self.assertTrue(rows.rows[self.order])
        self.assertFalse(rows.rows[self.other])
        rows = Rows()
        rows.feed(self.client.get('/warehouse').get_data(as_text=True))
        self.assertTrue(rows.rows[self.order])
        self.assertFalse(rows.rows[self.other])

    def test_orders_show_five_and_preserve_open_order(self):
        from html.parser import HTMLParser
        with closing(sqlite3.connect(self.database)) as db, db:
            pharmacy = db.execute('SELECT pharmacy_id FROM "Order" WHERE id = ?', (self.order,)).fetchone()[0]
            for index in range(7):
                db.execute('INSERT INTO "Order" (submit_date, state, user_id, pharmacy_id) VALUES (?, ?, ?, ?)',
                           (f'2026-12-{10 + index:02d}', 'new', self.pharmacy_user, pharmacy))
        class Rows(HTMLParser):
            def __init__(self):
                super().__init__()
                self.rows = {}
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'tr' and 'data-order' in attrs:
                    self.rows[int(attrs['data-id'])] = 'hidden' not in attrs
        self.login(self.staff)
        page = self.client.get('/warehouse').get_data(as_text=True)
        rows = Rows()
        rows.feed(page)
        self.assertEqual(sum(rows.rows.values()), 5)
        self.assertIn('Showing 5 of 8', page)
        page = self.client.get('/warehouse?orders_shown=10').get_data(as_text=True)
        rows = Rows()
        rows.feed(page)
        self.assertEqual(sum(rows.rows.values()), 8)
        page = self.client.get(f'/warehouse?open_order={self.order}').get_data(as_text=True)
        rows = Rows()
        rows.feed(page)
        self.assertTrue(rows.rows[self.order])

    def test_arrival_permissions_validation_and_clear(self):
        url = f'/warehouse/orders/{self.order}/arrival'
        self.login(self.pharmacy_user)
        self.assertEqual(self.client.post(url, data={'exp_doa': '2026-12-15'}).status_code, 403)
        self.login(self.staff)
        self.assertEqual(self.client.post(url, data={'exp_doa': '2026-02-30'}).status_code, 400)
        self.assertEqual(self.client.post('/warehouse/orders/9999/arrival', data={'exp_doa': ''}).status_code, 404)
        response = self.client.post(url, data={'exp_doa': '2026-12-15'}, headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertEqual(response.get_json()['exp_doa'], '2026-12-15')
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT exp_doa FROM "Order" WHERE id = ?', (self.order,)).fetchone()[0], '2026-12-15')
        self.assertEqual(self.client.post(url, data={'exp_doa': ''}).status_code, 302)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertIsNone(db.execute('SELECT exp_doa FROM "Order" WHERE id = ?', (self.order,)).fetchone()[0])

    def test_processing_and_partial_reservations_compete_for_stock(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 5, 1)', ('2999-01-01',))
            db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 100, 2)', ('2000-01-01',))
            db.execute('INSERT INTO Order_Items (order_id, idx, wanted_qty, refused_qty, medicine_id) VALUES (?, 1, 7, 0, 123)', (self.other,))
        reserve = f'/warehouse/orders/{self.order}/reservations'
        other_reserve = f'/warehouse/orders/{self.other}/reservations'
        self.login(self.pharmacy_user)
        self.assertEqual(self.client.post(f'/warehouse/orders/{self.order}/start').status_code, 403)
        self.login(self.staff)
        page = self.client.get('/warehouse?order_status=all').get_data(as_text=True)
        self.assertIn('Suggested reservation: 2', page)
        self.assertIn('Suggested reservation: 3', page)
        self.assertEqual(self.client.post(reserve, data={'quantity_1': '2'}).status_code, 409)
        self.assertEqual(self.client.post(f'/warehouse/orders/{self.order}/start').status_code, 302)
        self.assertEqual(self.client.post(f'/warehouse/orders/{self.order}/start').status_code, 409)
        self.assertEqual(self.client.post(reserve, data={'quantity_1': '2'}).status_code, 302)
        self.assertEqual(self.client.post(other_reserve, data={'quantity_1': '4'}).status_code, 409)
        self.assertEqual(self.client.post(other_reserve, data={'quantity_1': '3'}).status_code, 302)
        self.assertEqual(self.client.post(reserve, data={'quantity_1': '4'}).status_code, 409)
        self.assertEqual(self.client.post(reserve, data={'quantity_1': '1'}).status_code, 302)
        self.assertEqual(self.client.post(other_reserve, data={'quantity_1': '-1'}).status_code, 400)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT commited_qty FROM Commits WHERE order_id = ?', (self.order,)).fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT commited_qty FROM Commits WHERE order_id = ?', (self.other,)).fetchone()[0], 3)

    def test_multiple_reservations_save_together_or_roll_back(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE "Order" SET state = ? WHERE id = ?', ('processing', self.order))
            db.execute('INSERT INTO Medicine VALUES (?, ?, ?, ?, ?)', (456, 'Other medicine', 'tablet', 10, 3))
            db.execute('INSERT INTO Order_Items (order_id, idx, wanted_qty, refused_qty, medicine_id) VALUES (?, 2, 4, 0, 456)', (self.order,))
            db.executemany('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (?, ?, ?, ?)', [(123, '2999-01-01', 5, 1), (456, '2999-01-01', 2, 2)])
        self.login(self.staff)
        url = f'/warehouse/orders/{self.order}/reservations'
        self.assertEqual(self.client.post(url, data={'quantity_1': '2', 'quantity_2': '3'}).status_code, 409)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM Commits WHERE order_id = ?', (self.order,)).fetchone()[0], 0)
        self.assertEqual(self.client.post(url, data={'quantity_1': '2'}).status_code, 400)
        self.assertEqual(self.client.post(url, data={'quantity_1': '2', 'quantity_2': '1'}).status_code, 302)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT order_item_idx, commited_qty FROM Commits WHERE order_id = ? ORDER BY order_item_idx', (self.order,)).fetchall(), [(1, 2), (2, 1)])


if __name__ == '__main__':
    unittest.main()
