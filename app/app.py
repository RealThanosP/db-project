import os
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from functools import wraps
from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash
from app.db import get_db, init_app

# Magic Values, this is where the magic happens
QUERY_DIR = Path(__file__).resolve().parent / "queries"

def _secret_from_env_file(path: Path) -> str | None:
    """Loads env file parameters"""
    if not path.is_file():
        return None

    for line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and name.strip() == "SECRET_KEY":
            return value.strip().strip("\"'") or None
    return None

def get_query(filename):
    """Helper to get queries from .sql files"""
    return (QUERY_DIR / filename).read_text(encoding="utf-8").strip().rstrip(";")

def allocate_delivery_batches(db, delivery_id, dispatch_date):
    remaining = {}
    batch_totals = Counter()
    allocations = []
    for option in db.execute(get_query("find_delivery_batch_options.sql"), (delivery_id, dispatch_date)):
        idx, batch_id = option["idx"], option["batch_id"]
        needed = remaining.setdefault(idx, option["required_qty"])
        if batch_id is None:
            continue
        quantity = min(needed, option["batch_available"] - batch_totals[batch_id])
        if quantity <= 0:
            continue
        remaining[idx] -= quantity
        batch_totals[batch_id] += quantity
        allocations.append((idx, delivery_id, batch_id, quantity))

    if any(remaining.values()):
        return False
    db.executemany(get_query("insert_delivery_batch_allocation.sql"), allocations)
    return True

def customer_matches(customer, search):
    """Checks for matching customers with search query"""
    fields = [(customer[field] or "").lower() for field in ("name", "city", "email", "vat")]
    fields.extend((customer["phones"] or "").split(", "))

    def matches(field, term):
        letters = iter(field)
        return all(any(character == letter for character in letters) for letter in term)

    return all(any(matches(field, term) for field in fields) for term in search.lower().split())

def pharmacy_form_id(value: str) -> int | None:
    try:
        pharmacy_id = int(value)
    except ValueError:
        return None

    return pharmacy_id # if -(2**63) <= pharmacy_id < 2**63 else None

def create_app():
    app = Flask(__name__, instance_relative_config=True)

    env_path = Path(app.root_path).parent / ".env"

    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or _secret_from_env_file(env_path)
    app.config["DATABASE"] = str(Path(app.instance_path) / "pharma.sqlite")

    # Init the application and add a key for login
    CSRFProtect(app)
    init_app(app)

    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = None
        if user_id is not None:
            g.user = get_db().execute(get_query("find_user_from_id.sql"), (user_id,)).fetchone()
            if g.user is None:
                session.clear()

    # Custom role required decorator, to force pharmacy workspaces to only logged in users
    def role_required(pharmacy_user):
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if g.user is None:
                    return redirect(url_for("login"))
                if (g.user["employer_id"] is not None) != pharmacy_user:
                    return "You do not have access to this workspace.", 403
                return view(*args, **kwargs)
            return wrapped
        return decorator

    # Routing happens from the functions below, this is where the magic is done
    @app.get("/")
    def index():
        return render_template("index.html", view=None)

    @app.get("/pharmacy")
    @role_required(True)
    def pharmacy():
        q = request.args.get("q", "").strip()
        # Reservations and pending deliveries can overlap for the same order item.
        # Count the larger of the two, as the schema does, without joining batches
        # and order items together (which would multiply their quantities).
        pattern = "%" + q + "%"
        db = get_db()

        query = get_query("med_catalog.sql")
        medicines = db.execute(query, (pattern, pattern)).fetchall()
        orders = db.execute(
            get_query("find_orders_from_pharmacy_id.sql"), (g.user["employer_id"],)
        ).fetchall()
        order_items = {}
        for item in db.execute(get_query("find_pharmacy_order_items.sql"), (g.user["employer_id"],)):
            order_items.setdefault(item["order_id"], []).append(item)

        return render_template(
            "pharmacy.html", view="pharmacy", medicines=medicines, orders=orders, query=q,
            order_items=order_items
        )

    @app.get("/warehouse")
    @role_required(False)
    def warehouse():
        q = request.args.get("q", "").strip()
        customer_query = request.args.get("customer_q", "").strip()
        # Reservations and pending deliveries can overlap for the same order item.
        # Count the larger of the two, as the schema does, without joining batches
        # and order items together (which would multiply their quantities).
        pattern = "%" + q + "%"
        db = get_db()

        medicines = db.execute(get_query("med_catalog.sql"), (pattern, pattern)).fetchall()
        customers = db.execute(get_query("customer_catalog.sql")).fetchall()
        matching_customer_ids = {customer["id"] for customer in customers
                                 if customer_matches(customer, customer_query)}
        order_status = request.args.get("order_status", "new")

        statuses = ("all", "new", "processing", "partially_delivered", "completed", "cancelled")

        if order_status not in statuses:
            order_status = "new"

        order_search = request.args.get("order_q", "").strip()
        deliveries = db.execute(get_query("find_warehouse_deliveries.sql")).fetchall()
        delivery_items = {}
        for item in db.execute(get_query("find_warehouse_delivery_items.sql")):
            delivery_items.setdefault(item["delivery_id"], []).append(item)
        pending_order_ids = {delivery["order_id"] for delivery in deliveries if delivery["state"] == "pending"}
        orders = [
            order for order in db.execute(get_query("find_all_orders.sql"))
            if order["id"] not in pending_order_ids
        ]

        order_items = {}
        demand_by_medicine = {}
        order_info = {order["id"]: order for order in orders}
        all_order_items = db.execute(get_query("find_all_order_items.sql"))

        for item in all_order_items:
            order = order_info.get(item["order_id"])
            if order is None:
                continue
            order_items.setdefault(item["order_id"], []).append(item)
            if order["state"] in ("new", "processing", "partially_delivered"):
                demand_by_medicine.setdefault(item["barcode"], []).append(item)

        suggestions = {}
        for items in demand_by_medicine.values():
            demands = []
            for item in items:
                covered = max(item["reserved_qty"], item["pending_qty"])
                remaining = max(0, item["wanted_qty"] - item["refused_qty"] - item["shipped_qty"] - covered)
                demands.append((item, covered, remaining))
            total_demand = sum(remaining for _, _, remaining in demands)
            supply = min(items[0]["available"], total_demand)
            allocations = []
            for item, covered, remaining in demands:
                share, remainder = divmod(supply * remaining, total_demand) if total_demand else (0, 0)
                allocations.append([item, covered, share, remainder])
            extra = supply - sum(share for _, _, share, _ in allocations)
            allocations.sort(key=lambda entry: (-entry[3], order_info[entry[0]["order_id"]]["submit_date"], entry[0]["order_id"], entry[0]["idx"]))
            for index, (item, covered, share, _) in enumerate(allocations):
                suggestions[(item["order_id"], item["idx"])] = covered + share + (index < extra)

        order_counts = {status: sum(order["state"] == status for order in orders) for status in statuses if status != "all"}

        order_counts["all"] = len(orders)
        def order_matches(order):
            fields = [str(order["id"]), f'ord-{order["id"]}', order["pharmacy"],
                      order["submitted_by"], order["state"].replace("_", " "), order["submit_date"][:10]]

            fields += [item["name"] for item in order_items.get(order["id"], [])]
            def subsequence(field, term):
                letters = iter(field.lower())
                return all(any(character == letter for character in letters) for letter in term)
            return all(any(subsequence(field, term) for field in fields) for term in order_search.lower().split())
        matching_order_ids = {order["id"] for order in orders if (order_status == "all" or order["state"] == order_status) and order_matches(order)}

        return render_template(
            "warehouse.html", view="warehouse", medicines=medicines, query=q,
            customers=customers, customer_query=customer_query,
            matching_customer_ids=matching_customer_ids, 
            orders=orders, order_items=order_items, deliveries=deliveries, delivery_items=delivery_items,
            order_status=order_status, order_statuses=statuses, order_counts=order_counts,
            order_search=order_search, matching_order_ids=matching_order_ids, suggestions=suggestions,
            today=date.today().isoformat()
        )

    @app.post("/warehouse/orders/<int:order_id>/arrival")
    @role_required(False)
    def update_order_arrival(order_id):
        arrival = request.form.get("exp_doa", "").strip()
        if arrival:
            try:
                if date.fromisoformat(arrival).isoformat() != arrival:
                    raise ValueError
            except ValueError:
                return "Enter a valid date in YYYY-MM-DD format.", 400
        db = get_db()
        with db:
            cursor = db.execute(get_query("update_order_arrival.sql"), (arrival or None, order_id))
        if cursor.rowcount == 0:
            return "Order not found.", 404
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify(exp_doa=arrival)
        return redirect(url_for("warehouse", order_status=request.form.get("order_status", "new"), order_q=request.form.get("order_q", "")) + "#orders")

    @app.post("/warehouse/orders/<int:order_id>/start")
    @role_required(False)
    def start_order_processing(order_id):
        db = get_db()
        with db:
            updated = db.execute(
                get_query("update_order_state.sql"),
                ("processing", order_id, "new"),
            )
        if not updated.rowcount:
            return "Order not found or no longer new. Reload the page.", 409
        return redirect(url_for("warehouse", order_status="new", processing_mode=1) + "#orders")

    @app.post("/warehouse/orders/<int:order_id>/reservations")
    @role_required(False)
    def update_order_reservations(order_id):
        db = get_db()
        try:
            db.execute("BEGIN IMMEDIATE")

            order = db.execute(get_query("find_order_state.sql"), (order_id,)).fetchone()

            if order is None:
                db.rollback()
                return "Order not found.", 404

            if order["state"] not in ("processing", "partially_delivered"):
                db.rollback()
                return "Start processing this order before reserving stock.", 409
            if order["has_pending_delivery"]:
                db.rollback()
                return "Return the pending delivery to processing before editing reservations.", 409

            indices = [row["idx"] for row in db.execute(get_query("find_indeces_order_items.sql"), (order_id,))]
            expected = {f"quantity_{idx}" for idx in indices}
            submitted = {key for key in request.form if key.startswith("quantity_")}

            if not indices or submitted != expected or any(len(request.form.getlist(key)) != 1 for key in expected):
                db.rollback()
                return "Order items changed. Reload and try again.", 400

            changes = []
            for idx in indices:
                raw_qty = request.form[f"quantity_{idx}"]
                if not raw_qty.isascii() or not raw_qty.isdigit() or len(raw_qty) > 9:
                    db.rollback()
                    return "Enter a non-negative whole number for each medicine.", 400

                quantity = int(raw_qty)
                item = db.execute(get_query("find_order_item_reservation.sql"), (order_id, idx)).fetchone()
                delta = max(quantity, item["pending_qty"]) - max(item["reserved_qty"], item["pending_qty"])
                changes.append((delta, idx, quantity))

            for _, idx, quantity in sorted(changes):
                item = db.execute(get_query("find_order_item_reservation.sql"), (order_id, idx)).fetchone()
                remaining = item["wanted_qty"] - item["refused_qty"] - item["shipped_qty"]
                increase = max(quantity, item["pending_qty"]) - max(item["reserved_qty"], item["pending_qty"])

                if quantity > remaining or increase > max(0, item["stock"] - item["committed"]):
                    db.rollback()
                    return "Reservation exceeds the remaining order quantity or available stock. Reload and try again.", 409

                db.execute(get_query("update_order_reservation.sql"), (order_id, idx, quantity))
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            return "The reservation conflicts with current stock or delivery quantities. Reload and try again.", 409

        flash(str(order_id), "reservation-saved")
        return redirect(url_for("warehouse", order_status=order["state"], open_order=order_id) + "#orders")

    @app.post("/warehouse/orders/<int:order_id>/prepare-delivery")
    @role_required(False)
    def prepare_delivery(order_id):
        db = get_db()
        orders_url = url_for("warehouse", order_status="all", open_order=order_id) + "#orders"
        deliveries_url = url_for("warehouse") + "#deliveries"
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                order = db.execute(get_query("find_delivery_order.sql"), (order_id,)).fetchone()
                if order is None:
                    return "Order not found.", 404
                if order["has_pending_delivery"]:
                    return redirect(deliveries_url, code=303)
                if order["state"] not in ("processing", "partially_delivered"):
                    flash("Start processing this order before preparing a delivery.", "order-error")
                    return redirect(orders_url, code=303)

                reserved_items = db.execute(get_query("find_reserved_order_items.sql"), (order_id,)).fetchall()
                if not reserved_items:
                    flash("Save a reservation before preparing a delivery.", "order-error")
                    return redirect(orders_url, code=303)

                delivery_id = db.execute(
                    get_query("insert_delivery.sql"),
                    (order["address_id"], order_id),
                ).lastrowid
                db.executemany(
                    get_query("insert_delivery_item.sql"),
                    [(item["idx"], delivery_id, item["reserved_qty"], order_id, item["idx"])
                     for item in reserved_items],
                )
                if not allocate_delivery_batches(db, delivery_id, date.today().isoformat()):
                    db.rollback()
                    flash("There aren’t enough unexpired packs for the saved reservation. Review the reserved quantities.", "order-error")
                    return redirect(orders_url, code=303)
        except sqlite3.IntegrityError:
            flash("Stock or reservations changed. Review the order and try again.", "order-error")
            return redirect(orders_url, code=303)

        return redirect(deliveries_url, code=303)

    @app.post("/warehouse/deliveries/<int:delivery_id>/dispatch")
    @role_required(False)
    def dispatch_delivery(delivery_id):
        db = get_db()
        deliveries_url = url_for("warehouse") + "#deliveries"
        dispatch_date = request.form.get("dispatch_date", "").strip()
        try:
            if date.fromisoformat(dispatch_date).isoformat() != dispatch_date or dispatch_date > date.today().isoformat():
                raise ValueError
        except ValueError:
            flash("Enter a valid dispatch date on or before today.", "delivery-error")
            return redirect(deliveries_url, code=303)

        try:
            with db: # transaction for dispatching deliveries
                db.execute("BEGIN IMMEDIATE")
                delivery = db.execute(get_query("find_delivery.sql"), (delivery_id,)).fetchone()

                if delivery is None:
                    return "Delivery not found.", 404

                if delivery["state"] != "pending":
                    return redirect(deliveries_url, code=303)

                if dispatch_date < delivery["submit_date"][:10]:
                    flash("The dispatch date cannot be before the order date.", "delivery-error")
                    return redirect(deliveries_url, code=303)

                if delivery["order_state"] in ("completed", "cancelled"):
                    flash("This order is already closed.", "delivery-error")
                    return redirect(deliveries_url, code=303)

                if db.execute(get_query("find_expired_delivery_batches.sql"), (delivery_id, dispatch_date)).fetchone():
                    flash("An allocated batch has expired. Return the delivery to processing and prepare it again.", "delivery-error")
                    return redirect(deliveries_url, code=303)

                if not allocate_delivery_batches(db, delivery_id, dispatch_date):
                    flash("There aren’t enough unexpired packs to dispatch this delivery. Return it to processing to revise the quantities.", "delivery-error")
                    return redirect(deliveries_url, code=303)

                order_id = delivery["order_id"]
                if delivery["has_other_pending_delivery"]:
                    db.execute(get_query("release_delivery_reservations.sql"), (delivery_id,))
                else:
                    db.execute("DELETE FROM Commits WHERE order_id = ?", (order_id,))

                db.execute(get_query("dispatch_delivery.sql"), (dispatch_date, delivery_id))
                db.execute(get_query("deduct_delivery_stock.sql"), (delivery_id,))

                if not delivery["has_other_pending_delivery"]:
                    db.execute(get_query("refuse_unshipped_order_items.sql"), (order_id,))
                    db.execute('UPDATE "Order" SET state = ? WHERE id = ?', ("completed", order_id))
        except sqlite3.IntegrityError:
            flash("Dispatch could not be completed. Review the delivery quantities and available stock.", "delivery-error")
            return redirect(deliveries_url, code=303)

        flash("Delivery dispatched.", "delivery-success")
        return redirect(deliveries_url, code=303)

    @app.post("/warehouse/deliveries/<int:delivery_id>/return-to-processing")
    @role_required(False)
    def return_delivery_to_processing(delivery_id):
        db = get_db()
        deliveries_url = url_for("warehouse") + "#deliveries"
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                delivery = db.execute(get_query("find_delivery.sql"), (delivery_id,)).fetchone()
                if delivery is None:
                    return "Delivery not found.", 404
                if delivery["state"] != "pending":
                    flash("Only pending deliveries can be returned to processing.", "delivery-error")
                    return redirect(deliveries_url, code=303)
                db.execute("DELETE FROM Selected_Delivery_Items_Batch WHERE delivery_id = ?", (delivery_id,))
                db.execute("DELETE FROM Delivery_Items WHERE delivery_id = ?", (delivery_id,))
                db.execute("DELETE FROM Delivery WHERE id = ?", (delivery_id,))
        except sqlite3.IntegrityError:
            flash("The delivery could not be returned to processing.", "delivery-error")
            return redirect(deliveries_url, code=303)

        return redirect(url_for("warehouse", order_status=delivery["order_state"],
                                open_order=delivery["order_id"]) + "#orders", code=303)

    @app.post("/order")
    def submit_order():
        user_id = session.get("user_id")

        if user_id is None:
            return jsonify(error="Sign in to submit an order."), 401

        db = get_db()
        user = db.execute(get_query("find_user_from_id.sql"), (user_id,)).fetchone()

        if user is None or user["employer_id"] is None:
            return jsonify(error="A pharmacy account is required to submit an order."), 403

        data = request.get_json(silent=True)

        cart_user_id = data.get("user_id") if isinstance(data, dict) else None

        if cart_user_id is not None and str(cart_user_id) != str(user_id):
            return jsonify(error="Your account changed in another tab. Reload before submitting."), 403

        items = data.get("items") if isinstance(data, dict) else None

        if not isinstance(items, list) or not items:
            return jsonify(error="Your cart is empty or invalid."), 400

        seen = set()
        for item in items:
            if not isinstance(item, dict):
                return jsonify(error="Invalid cart item."), 400

            barcode, quantity = item.get("barcode"), item.get("quantity")

            if (not isinstance(barcode, str)
                or not barcode.isascii()
                or not barcode.isdigit()
                or len(barcode) > 19 or str(int(barcode)) != barcode or barcode in seen
            ):
                return jsonify(error="Invalid medicine barcode."), 400
            
            if (type(quantity) is not int 
                or not 1 <= quantity <= 1_000_000):
                return jsonify(error="Invalid medicine quantity."), 400

            seen.add(barcode)


        with db: # Start transaction
            for barcode in seen:
                if not db.execute(get_query("find_medicine_from_barcode.sql"), (barcode,)).fetchone():
                    return jsonify(error="A medicine in your cart is no longer available."), 400

            order_id = db.execute(
                get_query("insert_order.sql"),
                (datetime.now().isoformat(), "new", user_id, user["employer_id"]),
            ).lastrowid

            # When submitting order we don't care about configuring qty that we will send and what to refuse
            # Plan is to push those orders to warehouse workers, let them configuring the quantities
            
            # While the app will calculate suggested qty to make everyone happy in warehouse side
            # refused_qty = 0 by default until the warehouse worker changes it based on real inventory
            refused_qty = 0
            
            # we use enumerate(items, 1) so the index number 
            # starts at 1 for use inside the database so orders are like [1, 2, 3 ...] inside the database
            item_list = [(order_id, index, item["quantity"], refused_qty, item["barcode"]) for index, item in enumerate(items, 1)]
            
            db.executemany(
                get_query("insert_order_item.sql"),
                item_list,
            )

        return jsonify(order_id=order_id), 201

    @app.route("/login", methods=["GET", "POST"])
    def login():
        db = get_db()
        error = None
        if request.method == "POST":
            # Account information
            username = request.form.get("username", "").strip()
            workplace = request.form.get("workplace", "")
            password = request.form.get("password", "")

            user = None
            if workplace == "warehouse":
                user = db.execute(get_query("find_warehouse_user.sql"), (username,)).fetchone()
            elif workplace.startswith("pharmacy:"):
                pharmacy_id = pharmacy_form_id(workplace.removeprefix("pharmacy:"))
                user = db.execute(get_query("find_pharmacy_user.sql"), (username, pharmacy_id)).fetchone()

            if user and check_password_hash(user["password"], password):
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("pharmacy" if user["employer_id"] is not None else "warehouse"))

            error = "Invalid workplace, username or password." # No user was found

        pharmacies = db.execute(get_query("find_all_pharmacies.sql")).fetchall()
        return render_template("login.html", view="login", error=error, pharmacies=pharmacies)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        db = get_db()
        error = None
        if request.method == "POST":
            # Account information
            username = request.form.get("username", "").strip()
            name = request.form.get("name", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            # Decides wether we enter a new user and new pharmacy or new user in existing pharmacy
            mode = request.form.get("pharmacy_mode", "")

            # Pharmacy information
            pharmacy_id = pharmacy_form_id(request.form.get("pharmacy_id", ""))
            pharmacy_name = request.form.get("pharmacy_name", "").strip()
            vat = request.form.get("vat", "").strip()
            city = request.form.get("city", "").strip()
            street = request.form.get("street", "").strip()
            email = request.form.get("email", "").strip()

            #TODO LOOK HERE
            # Have to add this in frontend
            st_name = None
            floor = None

            if not username or len(username) > 255 or not name or len(name) > 255:
                error = "Enter a username and Full Name (up to 255 characters each)."
            elif len(password) < 8:
                error = "Password must be longer than 8 characters long."
            elif password != confirm_password:
                error = "Passwords do not match."
            elif mode == "existing":
                if not db.execute(get_query("find_pharmacy_from_id.sql"), (pharmacy_id,)).fetchone():
                    error = "Select an existing pharmacy."
                elif db.execute(get_query("find_pharmacy_username.sql"), (pharmacy_id, username)).fetchone():
                    error = "That username is already in use at this pharmacy."
            elif mode == "new":
                if (not pharmacy_name or not city or not street or not vat.isascii()
                        or not vat.isdigit() or len(vat) != 9
                        or any(len(value) > 255 for value in (pharmacy_name, city, street, email))):
                    error = "Enter a pharmacy name, city, street and 9-digit VAT number."
                elif db.execute(get_query("find_pharmacy_from_vat.sql"), (int(vat),)).fetchone():
                    error = "A pharmacy with this VAT number already exists; select it instead."
            else:
                error = "Choose how to associate your pharmacy."

            if error is None:
                password_hash = generate_password_hash(password)
                try:
                    with db: # Start transaction
                        if mode == "new":
                            address_id = db.execute(get_query("insert_address.sql"), (city, street, st_name, floor)).lastrowid
                            pharmacy_id = db.execute(get_query("insert_pharmacy.sql"), (int(vat), email or None, pharmacy_name, address_id)).lastrowid
                        user_id = db.execute(get_query("insert_user.sql"), (username, name, password_hash, pharmacy_id)).lastrowid
                except sqlite3.IntegrityError as exc:
                    if mode != "existing" or "User.employer_id, User.username" not in str(exc):
                        raise
                    error = "That username is already in use at this pharmacy."
                else: # Successful register
                    session.clear()
                    session["user_id"] = user_id
                    return redirect(url_for("pharmacy"))

        pharmacies = db.execute(get_query("find_all_pharmacies.sql")).fetchall()
        return render_template("register.html", view="register", error=error, pharmacies=pharmacies)
    return app



if __name__ == "__main__":
    create_app().run(debug=True)
