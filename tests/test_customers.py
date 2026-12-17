import sqlite3
import tempfile
import unittest
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path

from app.app import create_app
from app.db import initialize_database


class CustomerRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'tr' and 'data-customer-name' in attrs:
            self.rows[attrs['data-customer-name']] = 'hidden' not in attrs


class CustomerCatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        database = Path(self.directory.name) / 'test.sqlite'
        initialize_database(database, Path(__file__).resolve().parents[1] / 'schema.sql')
        with closing(sqlite3.connect(database)) as db, db:
            address = db.execute('INSERT INTO Address (city, street) VALUES (?, ?)', ('Patras', 'Main')).lastrowid
            for i, name in enumerate(('Central Pharmacy', 'Olive Pharmacy', 'Third', 'Fourth', 'Fifth', 'Sixth')):
                pharmacy = db.execute('INSERT INTO Pharmacy (VAT, name, email, address_id) VALUES (?, ?, ?, ?)', (i + 1, name, 'test@example.com', address)).lastrowid
                if name == 'Central Pharmacy':
                    db.executemany('INSERT INTO Phones (phone, pharmacy_id) VALUES (?, ?)', [(2610123456, pharmacy), (6901234567, pharmacy)])
            self.pharmacy_user = db.execute('INSERT INTO User (username, name, password, employer_id) VALUES (?, ?, ?, ?)', ('user', 'User', 'hash', pharmacy)).lastrowid
            self.warehouse_user = db.execute('INSERT INTO User (username, name, password) VALUES (?, ?, ?)', ('staff', 'Staff', 'hash')).lastrowid
        app = create_app()
        app.config.update(TESTING=True, DATABASE=str(database), SECRET_KEY='test')
        self.client = app.test_client()

    def login(self, user_id):
        with self.client.session_transaction() as session:
            session['user_id'] = user_id

    def test_access_and_customer_search(self):
        self.assertEqual(self.client.get('/warehouse').status_code, 302)
        self.login(self.pharmacy_user)
        self.assertEqual(self.client.get('/warehouse').status_code, 403)
        self.login(self.warehouse_user)
        response = self.client.get('/warehouse', query_string={'customer_q': 'cntrl phrm'})
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('test@example.com', page)
        self.assertIn('Patras', page)
        rows = CustomerRows()
        rows.feed(page)
        self.assertTrue(rows.rows['Central Pharmacy'])
        self.assertFalse(rows.rows['Olive Pharmacy'])
        self.assertIn('Showing 1 of 1', page)

    def test_pagination_and_empty_search(self):
        self.login(self.warehouse_user)
        page = self.client.get('/warehouse').get_data(as_text=True)
        rows = CustomerRows()
        rows.feed(page)
        self.assertEqual(sum(rows.rows.values()), 5)
        page = self.client.get('/warehouse?customers_shown=10').get_data(as_text=True)
        rows = CustomerRows()
        rows.feed(page)
        self.assertEqual(sum(rows.rows.values()), 6)
        page = self.client.get('/warehouse?customer_q=zzzz').get_data(as_text=True)
        self.assertIn('No pharmacies match your search.', page)

    def test_search_across_name_city_and_email(self):
        self.login(self.warehouse_user)
        for search in ('ptrs', 'tst@exmpl.com', 'cntrl ptrs tst@exmpl.com'):
            with self.subTest(search=search):
                page = self.client.get('/warehouse', query_string={'customer_q': search}).get_data(as_text=True)
                rows = CustomerRows()
                rows.feed(page)
                self.assertTrue(rows.rows['Central Pharmacy'])
        page = self.client.get('/warehouse', query_string={'customer_q': 'cntrl ptrs tst@exmpl.com'}).get_data(as_text=True)
        rows = CustomerRows()
        rows.feed(page)
        self.assertFalse(rows.rows['Olive Pharmacy'])

    def test_phone_display_and_search(self):
        self.login(self.warehouse_user)
        page = self.client.get('/warehouse', query_string={'customer_q': 'cntrl 6901357'}).get_data(as_text=True)
        self.assertIn('2610123456, 6901234567', page)
        rows = CustomerRows()
        rows.feed(page)
        self.assertTrue(rows.rows['Central Pharmacy'])
        self.assertFalse(rows.rows['Olive Pharmacy'])

    def test_vat_display_and_fuzzy_search(self):
        self.login(self.warehouse_user)
        page = self.client.get('/warehouse', query_string={'customer_q': 'cntrl 0001'}).get_data(as_text=True)
        self.assertIn('000000001', page)
        rows = CustomerRows()
        rows.feed(page)
        self.assertTrue(rows.rows['Central Pharmacy'])
        self.assertFalse(rows.rows['Olive Pharmacy'])


if __name__ == '__main__':
    unittest.main()
