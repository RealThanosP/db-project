import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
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
        self.assertIn('Process order', page)
        self.assertEqual(self.client.post(reserve, data={'quantity_1': '2'}).status_code, 409)
        response = self.client.post(f'/warehouse/orders/{self.order}/start')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/warehouse?order_status=new&processing_mode=1#orders')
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

    def test_prepare_delivery_moves_order_to_deliveries_in_one_click(self):
        insert_batch = 'INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, ?, ?)'
        with closing(sqlite3.connect(self.database)) as db, db:
            first = db.execute(insert_batch, ('2999-01-01', 2, 11)).lastrowid
            second = db.execute(insert_batch, ('2999-02-01', 4, 12)).lastrowid
            db.execute(insert_batch, ('2000-01-01', 10, 13))
            db.execute('UPDATE Order_Items SET wanted_qty = 4 WHERE order_id = ?', (self.order,))

        order_url = f'/warehouse/orders/{self.order}'
        prepare_url = f'{order_url}/prepare-delivery'
        order_row = f'data-id="{self.order}"'.encode()
        self.login(self.pharmacy_user)
        self.assertEqual(self.client.post(prepare_url).status_code, 403)
        self.login(self.staff)
        self.assertEqual(self.client.get(prepare_url).status_code, 405)
        self.client.post(f'{order_url}/start')
        processing_url = f'/warehouse?order_status=processing&open_order={self.order}'
        warehouse = self.client.get(processing_url)
        self.assertIn(f'formaction="{prepare_url}" disabled>Prepare delivery'.encode(), warehouse.data)
        response = self.client.post(prepare_url, follow_redirects=True)
        self.assertIn(b'Save a reservation', response.data)
        self.assertIn(order_row, response.data)
        warehouse = self.client.post(f'{order_url}/reservations', data={'quantity_1': '0'}, follow_redirects=True)
        self.assertIn(b'role="status">No reservation has been made.', warehouse.data)
        self.assertIn(f'formaction="{prepare_url}" disabled>Prepare delivery'.encode(), warehouse.data)
        self.assertNotIn(b'You can prepare it for delivery.', warehouse.data)
        warehouse = self.client.post(f'{order_url}/reservations', data={'quantity_1': '3'}, follow_redirects=True)
        self.assertEqual(warehouse.history[0].status_code, 302)
        self.assertIn(f'formaction="{prepare_url}">Prepare delivery'.encode(), warehouse.data)
        self.assertIn(b'role="status">Reservation saved.', warehouse.data)
        self.assertIn(b'You can prepare it for delivery.', warehouse.data)
        self.assertIn(order_row, warehouse.data)
        self.assertNotIn(b'Reservation saved.', self.client.get(processing_url).data)
        warehouse = self.client.get('/warehouse?order_status=all')
        self.assertIn(f'formaction="{prepare_url}" disabled>Prepare delivery'.encode(), warehouse.data)

        response = self.client.post(prepare_url, data={'quantity_1': '1'}, follow_redirects=True)
        self.assertEqual(response.history[0].status_code, 303)
        self.assertEqual(response.history[0].location, '/warehouse#deliveries')
        self.assertNotIn(order_row, response.data)
        self.assertNotIn(order_row, self.client.get('/warehouse?order_status=all').data)
        self.assertIn(b'#DEL-1', response.data)
        self.assertIn(b'Pending</span>', response.data)
        self.assertIn(b'aria-controls="delivery-details-1"', response.data)
        delivery_details = response.data.split(b'id="delivery-details-1"', 1)[1].split(b'</tr>', 1)[0]
        self.assertIn(b'<strong>Aspirin</strong>', delivery_details)
        self.assertIn(b'Quantity: 3 packages', delivery_details)
        replay = self.client.post(prepare_url)
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(replay.location, '/warehouse#deliveries')

        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state, address_id, order_id FROM Delivery').fetchall(),
                             [('pending', 1, self.order)])
            self.assertEqual(db.execute('SELECT order_item_idx, quantity FROM Delivery_Items').fetchall(), [(1, 3)])
            selected = db.execute(
                'SELECT batch_id, quantity_delivered_per_batch FROM Selected_Delivery_Items_Batch ORDER BY batch_id'
            ).fetchall()
            self.assertEqual(selected, [(first, 2), (second, 1)])
            self.assertEqual(db.execute('SELECT available_qty FROM Batch ORDER BY id').fetchall(), [(2,), (4,), (10,)])
            self.assertEqual(db.execute('SELECT commited_qty FROM Commits').fetchall(), [(3,)])
            self.assertEqual(db.execute('SELECT reason FROM Schema_Violations').fetchall(), [])

    def test_prepare_delivery_keeps_order_visible_when_batches_cannot_cover_reservation(self):
        order_url = f'/warehouse/orders/{self.order}'
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE "Order" SET state = ? WHERE id = ?', ('processing', self.order))
            db.execute("INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, '2999-01-01', 2, 1)")
            db.execute("INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, '2000-01-01', 1, 2)")
            db.execute('INSERT INTO Commits VALUES (?, 1, 3)', (self.order,))

        self.login(self.staff)
        response = self.client.post(f'{order_url}/prepare-delivery', follow_redirects=True)
        self.assertTrue(response.history[0].location.endswith('#orders'))
        self.assertIn(b'enough unexpired packs', response.data)
        self.assertIn(f'data-id="{self.order}"'.encode(), response.data)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM Delivery').fetchone()[0], 0)

    def test_partial_dispatch_closes_order_and_refuses_unshipped_quantities(self):
        today = date.today().isoformat()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE "Order" SET submit_date = ? WHERE id = ?', (today, self.order))
            db.execute('UPDATE Order_Items SET wanted_qty = 10 WHERE order_id = ?', (self.order,))
            db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 6, 1)', ('2999-01-01',))
        order_url = f'/warehouse/orders/{self.order}'
        self.login(self.staff)
        self.client.post(f'{order_url}/start')
        self.client.post(f'{order_url}/reservations', data={'quantity_1': '6'})
        self.client.post(f'{order_url}/prepare-delivery')
        dispatch_url = '/warehouse/deliveries/1/dispatch'

        page = self.client.get('/warehouse')
        self.assertIn(b'name="dispatch_date"', page.data)
        self.assertIn(b'Return to processing', page.data)
        self.login(self.pharmacy_user)
        self.assertEqual(self.client.post(dispatch_url, data={'dispatch_date': today}).status_code, 403)
        self.login(self.staff)
        future = (date.today() + timedelta(days=1)).isoformat()
        response = self.client.post(dispatch_url, data={'dispatch_date': future}, follow_redirects=True)
        self.assertIn(b'Enter a valid dispatch date', response.data)

        response = self.client.post(dispatch_url, data={'dispatch_date': today}, follow_redirects=True)
        self.assertIn(b'Delivery dispatched.', response.data)
        self.assertIn(b'Dispatched</span>', response.data)
        delivery_details = response.data.split(b'id="delivery-details-1"', 1)[1].split(b'</tr>', 1)[0]
        self.assertIn(b'Quantity: 6 packages', delivery_details)
        self.client.post(dispatch_url, data={'dispatch_date': today})
        self.client.post('/warehouse/deliveries/1/return-to-processing')
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state, dispatch_date FROM Delivery').fetchall(), [('dispatched', today)])
            self.assertEqual(db.execute('SELECT state FROM "Order" WHERE id = ?', (self.order,)).fetchone()[0], 'completed')
            self.assertEqual(db.execute('SELECT wanted_qty, refused_qty, shipped_qty FROM Order_Item_Totals WHERE order_id = ?', (self.order,)).fetchall(), [(10, 4, 6)])
            self.assertEqual(db.execute('SELECT available_qty FROM Batch').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM Commits').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT reason FROM Schema_Violations').fetchall(), [])
        self.assertEqual(self.client.post(f'{order_url}/reservations', data={'quantity_1': '1'}).status_code, 409)
        self.login(self.pharmacy_user)
        self.assertIn(b'Requested: 10', self.client.get('/pharmacy').data)
        self.assertIn(b'Shipped: 6', self.client.get('/pharmacy').data)
        self.assertIn(b'Refused: 4', self.client.get('/pharmacy').data)

    def test_return_pending_delivery_preserves_reservations_and_stock(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 5, 1)', ('2999-01-01',))
        self.login(self.staff)
        order_url = f'/warehouse/orders/{self.order}'
        self.client.post(f'{order_url}/start')
        self.client.post(f'{order_url}/reservations', data={'quantity_1': '3'})
        self.client.post(f'{order_url}/prepare-delivery')
        self.assertEqual(self.client.post(f'{order_url}/reservations', data={'quantity_1': '2'}).status_code, 409)
        response = self.client.post('/warehouse/deliveries/1/return-to-processing', follow_redirects=True)
        self.assertIn(f'data-id="{self.order}"'.encode(), response.data)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM Delivery').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM Selected_Delivery_Items_Batch').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT commited_qty FROM Commits').fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT available_qty FROM Batch').fetchone()[0], 5)
        self.assertEqual(self.client.post(f'{order_url}/reservations', data={'quantity_1': '2'}).status_code, 302)

    def test_dispatch_allocates_batches_for_legacy_pending_delivery(self):
        today = date.today().isoformat()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE "Order" SET state = ?, submit_date = ? WHERE id = ?', ('processing', today, self.order))
            db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 3, 1)', ('2999-01-01',))
            db.execute('INSERT INTO Commits VALUES (?, 1, 3)', (self.order,))
            delivery = db.execute('INSERT INTO Delivery (state, address_id, order_id) VALUES (?, 1, ?)', ('pending', self.order)).lastrowid
            db.execute('INSERT INTO Delivery_Items VALUES (1, ?, 3, ?, 1)', (delivery, self.order))
        self.login(self.staff)
        response = self.client.post(f'/warehouse/deliveries/{delivery}/dispatch', data={'dispatch_date': today}, follow_redirects=True)
        self.assertIn(b'Delivery dispatched.', response.data)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT quantity_delivered_per_batch FROM Selected_Delivery_Items_Batch').fetchall(), [(3,)])
            self.assertEqual(db.execute('SELECT available_qty FROM Batch').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT reason FROM Schema_Violations').fetchall(), [])

    def test_expired_allocation_prevents_dispatch_without_changing_stock(self):
        today = date.today()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE "Order" SET submit_date = ?, state = ? WHERE id = ?', ((today - timedelta(days=2)).isoformat(), 'processing', self.order))
            batch = db.execute('INSERT INTO Batch (med_id, exp_date, available_qty, number) VALUES (123, ?, 3, 1)', ((today - timedelta(days=1)).isoformat(),)).lastrowid
            db.execute('INSERT INTO Commits VALUES (?, 1, 3)', (self.order,))
            delivery = db.execute('INSERT INTO Delivery (state, address_id, order_id) VALUES (?, 1, ?)', ('pending', self.order)).lastrowid
            db.execute('INSERT INTO Delivery_Items VALUES (1, ?, 3, ?, 1)', (delivery, self.order))
            db.execute('INSERT INTO Selected_Delivery_Items_Batch VALUES (1, ?, ?, 3)', (delivery, batch))
        self.login(self.staff)
        response = self.client.post(f'/warehouse/deliveries/{delivery}/dispatch', data={'dispatch_date': today.isoformat()}, follow_redirects=True)
        self.assertIn(b'An allocated batch has expired.', response.data)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state, dispatch_date FROM Delivery').fetchall(), [('pending', None)])
            self.assertEqual(db.execute('SELECT commited_qty FROM Commits').fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT available_qty FROM Batch').fetchone()[0], 3)


if __name__ == '__main__':
    unittest.main()
