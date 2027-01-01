import os
import sqlite3
import sys
import math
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
        medicines = db.execute(query, (pattern, pattern, pattern)).fetchall()

        order_scope = request.args.get("order_scope", "all")

        if order_scope not in ("all", "mine"):
            order_scope = "all"

        orders = db.execute(
            get_query("find_orders_from_pharmacy_id.sql"),
            (
                g.user["employer_id"],
                order_scope,
                g.user["id"]
            )
        ).fetchall()

        return render_template(
            "pharmacy.html",
            view="pharmacy",
            medicines=medicines,
            orders=orders,
            query=q,
            order_scope=order_scope
        )


    @app.get("/pharmacy/orders/<int:order_id>")
    @role_required(True)
    def pharmacy_order_details(order_id):
        db = get_db()

        if not 0 < order_id <= 2**63 - 1:
            return "Order not found.", 404

        params = (
            order_id,
            g.user["employer_id"]
        )

        with db:
            db.execute("BEGIN")

            order = db.execute(
                get_query("get_pharmacy_order_details.sql"),
                params
            ).fetchone()

            if order is None:
                return "Order not found.", 404

            order_items = db.execute(
                get_query("get_pharmacy_order_items.sql"),
                params
            ).fetchall()

            deliveries = db.execute(
                get_query("get_pharmacy_order_deliveries.sql"),
                params
            ).fetchall()

        estimated_total = sum(
            item["estimated_total"]
            for item in order_items
        )

        return render_template(
            "pharmacy-order-details.html",
            view="pharmacy",
            order=order,
            order_items=order_items,
            deliveries=deliveries,
            estimated_total=estimated_total
        )


    @app.post("/pharmacy/orders/<int:order_id>/cancel")
    @role_required(True)
    def cancel_order(order_id):
        db = get_db()

        details_url = url_for(
            "pharmacy_order_details",
            order_id=order_id
        )

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                order = db.execute(
                    get_query("get_order_cancellation_status.sql"),
                    (order_id, g.user["employer_id"])
                ).fetchone()

                if order is None:
                    return "Order not found.", 404

                if (
                    order["state"] not in (
                        "new", "processing", "partially_delivered"
                    )
                    or order["cancellable_qty"] <= 0
                ):
                    flash(
                        "There are no quantities to cancel.",
                        "order-error"
                    )
                    return redirect(details_url, code=303)

                db.execute(
                    get_query("archive_cancelled_deliveries.sql"),
                    (g.user["id"], order_id)
                )

                for query in (
                    "delete_pending_delivery_allocations.sql",
                    "delete_pending_delivery_items.sql",
                    "delete_pending_deliveries.sql",
                    "release_order_reservations.sql",
                    "cancel_remaining_order_items.sql"
                ):
                    db.execute(get_query(query), (order_id,))

                if order["shipped_qty"] == 0:
                    new_state = "cancelled"

                elif order["delivered_qty"] == order["shipped_qty"]:
                    new_state = "completed"

                elif order["delivered_qty"] > 0:
                    new_state = "partially_delivered"

                else:
                    new_state = "processing"

                db.execute(
                    get_query("update_order_state.sql"),
                    (new_state, order_id, order["state"])
                )

        except sqlite3.IntegrityError:
            flash(
                "Cancellation failed. Please try again.",
                "order-error"
            )
            return redirect(details_url, code=303)

        flash(
            "Remaining order quantities cancelled successfully.",
            "order-success"
        )

        return redirect(details_url, code=303)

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

        medicines = db.execute(get_query("med_catalog.sql"), (pattern, pattern, pattern)).fetchall()
        customers = db.execute(get_query("customer_catalog.sql")).fetchall()
        matching_customer_ids = {customer["id"] for customer in customers
                                 if customer_matches(customer, customer_query)}
        order_status = request.args.get("order_status", "new")

        statuses = (
            "all",
            "new",
            "processing",
            "awaiting_receipt",
            "partially_delivered",
            "completed",
            "cancelled"
        )

        if order_status not in statuses:
            order_status = "new"

        order_search = request.args.get("order_q", "").strip()
        deliveries = db.execute(get_query("find_warehouse_deliveries.sql")).fetchall()
        cancelled_deliveries = db.execute(
            get_query("get_cancelled_deliveries.sql")
        ).fetchall()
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


        expiry_alerts = db.execute(
            get_query("get_expiring_batches.sql")
        ).fetchall()

        expired_count = sum(
            batch["expiry_status"] == "Expired"
            for batch in expiry_alerts
        )

        expiring_count = sum(
            batch["expiry_status"] == "Expiring soon"
            for batch in expiry_alerts
        )
        low_stock_alerts = db.execute(
            get_query("get_low_stock.sql")
        ).fetchall()

        out_of_stock_count = sum(
            medicine["available"] == 0
            for medicine in low_stock_alerts
        )

        low_stock_count = sum(
            medicine["available"] > 0
            for medicine in low_stock_alerts
        )

        return render_template(
            "warehouse.html", view="warehouse",
            medicines=medicines, query=q,
            customers=customers, customer_query=customer_query,
            matching_customer_ids=matching_customer_ids,
            orders=orders, order_items=order_items,
            deliveries=deliveries,
            cancelled_deliveries=cancelled_deliveries,
            order_status=order_status,
            order_statuses=statuses,
            order_counts=order_counts,
            order_search=order_search,
            matching_order_ids=matching_order_ids,
            suggestions=suggestions,
            expiry_alerts=expiry_alerts,
            expired_count=expired_count,
            expiring_count=expiring_count,
            low_stock_alerts=low_stock_alerts,
            out_of_stock_count=out_of_stock_count,
            low_stock_count=low_stock_count
        )

    
    
    @app.get("/warehouse/deliveries/<int:delivery_id>")
    @role_required(False)
    def warehouse_delivery_details(delivery_id):
        db = get_db()

        delivery = db.execute(
            get_query("get_warehouse_delivery_details.sql"),
            (delivery_id,)
        ).fetchone()

        if delivery is None:
            return "Delivery not found.", 404

        delivery_items = db.execute(
            get_query("get_warehouse_delivery_items.sql"),
            (delivery_id,)
        ).fetchall()

        batches = db.execute(
            get_query("get_warehouse_delivery_batches.sql"),
            (delivery_id,)
        ).fetchall()

        order_deliveries = [
            row for row in db.execute(
                get_query("find_warehouse_deliveries.sql")
            ).fetchall()
            if row["order_id"] == delivery["order_id"]
        ]

        order_cancelled = [
            row for row in db.execute(
                get_query("get_cancelled_deliveries.sql")
            ).fetchall()
            if row["order_id"] == delivery["order_id"]
        ]

        return render_template(
            "warehouse-delivery-details.html",
            view="warehouse",
            delivery=delivery,
            delivery_items=delivery_items,
            batches=batches,
            order_deliveries=order_deliveries,
            order_cancelled=order_cancelled
        )
    

    @app.post("/warehouse/deliveries/<int:delivery_id>/dispatch")
    @role_required(False)
    def dispatch_delivery(delivery_id):
        db = get_db()

        back_url = url_for(
            "warehouse_delivery_details",
            delivery_id=delivery_id
        )

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                delivery = db.execute(
                    get_query("get_warehouse_delivery_details.sql"),
                    (delivery_id,)
                ).fetchone()

                if delivery is None:
                    return "Delivery not found.", 404

                if delivery["state"] != "pending":
                    flash("Delivery has already been dispatched.",
                          "delivery-error")
                    return redirect(back_url, code=303)

                order = db.execute(
                    get_query("find_order_state.sql"),
                    (delivery["order_id"],)
                ).fetchone()

                if order is None or order["state"] not in (
                    "processing", "partially_delivered"
                ):
                    flash("Order is no longer active.", "delivery-error")
                    return redirect(back_url, code=303)

                items = db.execute(
                    get_query("get_delivery_dispatch_items.sql"),
                    (delivery_id,)
                ).fetchall()

                batches = db.execute(
                    get_query("get_delivery_dispatch_batches.sql"),
                    (delivery_id,)
                ).fetchall()

                if not items or not batches or any(
                    item["quantity"] != item["allocated_qty"]
                    for item in items
                ):
                    flash("Incomplete batch allocations.",
                          "delivery-error")
                    return redirect(back_url, code=303)

                if any(
                    batch["expired"]
                    or batch["quantity"] > batch["available_qty"]
                    for batch in batches
                ):
                    flash("Insufficient stock or expired batches.",
                          "delivery-error")
                    return redirect(back_url, code=303)

                for item in items:
                    db.execute(
                        get_query("release_dispatched_reservation.sql"),
                        (
                            item["quantity"],
                            item["order_id"],
                            item["order_item_idx"]
                        )
                    )

                selected = db.execute(
                    get_query("dispatch_delivery.sql"),
                    (delivery_id,)
                )

                if selected.rowcount != 1:
                    raise sqlite3.IntegrityError(
                        "Delivery status changed."
                    )

                for batch in batches:

                    previous_movement_id = db.execute(
                        get_query("get_last_stock_movement_id.sql")
                    ).fetchone()["last_id"]

                    updated = db.execute(
                        get_query("decrease_batch_for_dispatch.sql"),
                        (
                            batch["quantity"],
                            batch["batch_id"],
                            batch["quantity"]
                        )
                    )

                    if updated.rowcount != 1:
                        raise sqlite3.IntegrityError(
                            "Stock update failed."
                        )

                    movement = db.execute(
                        get_query("set_stock_movement_context.sql"),
                        (
                            f"Dispatch delivery #DEL-{delivery_id}",
                            g.user["id"],
                            batch["batch_id"],
                            previous_movement_id
                        )
                    )

                    if movement.rowcount != 1:
                        raise sqlite3.IntegrityError(
                            "Stock history update failed."
                        )

        except sqlite3.IntegrityError:
            flash(
                "Dispatch failed. Please review delivery quantities.",
                "delivery-error"
            )
            return redirect(back_url, code=303)

        flash("Delivery dispatched successfully.", "delivery-success")

        return redirect(back_url, code=303)


    def receive_delivery(delivery_id, pharmacy_user):
        db = get_db()

        category = "order" if pharmacy_user else "delivery"

        back_url = url_for(
            "pharmacy" if pharmacy_user else "warehouse"
        )

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                delivery = db.execute(
                    get_query("get_delivery_receipt_status.sql"),
                    (delivery_id,)
                ).fetchone()

                if delivery is None:
                    return "Delivery not found.", 404

                if pharmacy_user and (
                    delivery["pharmacy_id"] != g.user["employer_id"]
                ):
                    return "Delivery not found.", 404

                if pharmacy_user:
                    back_url = url_for(
                        "pharmacy_order_details",
                        order_id=delivery["order_id"]
                    )
                else:
                    back_url = url_for(
                        "warehouse_delivery_details",
                        delivery_id=delivery_id
                    )

                if delivery["state"] != "dispatched":
                    flash(
                        "Delivery is not awaiting receipt.",
                        f"{category}-error"
                    )
                    return redirect(back_url, code=303)

                if delivery["order_state"] not in (
                    "processing", "partially_delivered"
                ):
                    flash(
                        "Order is no longer active.",
                        f"{category}-error"
                    )
                    return redirect(back_url, code=303)

                updated = db.execute(
                    get_query("confirm_delivery_receipt.sql"),
                    (delivery_id,)
                )

                if updated.rowcount != 1:
                    raise sqlite3.IntegrityError(
                        "Receipt confirmation failed."
                    )

                totals = db.execute(
                    get_query("get_order_receipt_totals.sql"),
                    (delivery["order_id"],)
                ).fetchone()

                if totals["delivered_qty"] == totals["required_qty"]:
                    new_state = "completed"
                else:
                    new_state = "partially_delivered"

                db.execute(
                    get_query("update_order_state.sql"),
                    (
                        new_state,
                        delivery["order_id"],
                        totals["state"]
                    )
                )

        except sqlite3.IntegrityError:
            flash(
                "Receipt confirmation failed. Please try again.",
                f"{category}-error"
            )
            return redirect(back_url, code=303)

        flash(
            "Delivery receipt confirmed successfully.",
            f"{category}-success"
        )

        return redirect(back_url, code=303)


    @app.post("/pharmacy/deliveries/<int:delivery_id>/receive")
    @role_required(True)
    def confirm_pharmacy_receipt(delivery_id):
        return receive_delivery(delivery_id, True)


    @app.post("/warehouse/deliveries/<int:delivery_id>/receive")
    @role_required(False)
    def confirm_warehouse_receipt(delivery_id):
        return receive_delivery(delivery_id, False)
    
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

                remaining = {}
                quantities = Counter()
                batch_totals = Counter()
                allocations = []
                for option in db.execute(get_query("find_delivery_batch_options.sql"), (order_id,)):
                    idx, batch_id = option["idx"], option["batch_id"]
                    needed = remaining.setdefault(idx, option["reserved_for_delivery"])

                    if batch_id is None:
                        continue

                    available = option["batch_available"] - batch_totals[batch_id]
                    quantity = min(needed, available)
                    if quantity <= 0:
                        continue
                    remaining[idx] -= quantity
                    quantities[idx] += quantity
                    batch_totals[batch_id] += quantity
                    allocations.append((idx, batch_id, quantity))

                if not remaining:
                    flash("Save a reservation before preparing a delivery.", "order-error")
                    return redirect(orders_url, code=303)
                if any(remaining.values()):
                    flash("There aren’t enough unexpired packs for the saved reservation. Review the reserved quantities.", "order-error")
                    return redirect(orders_url, code=303)

                delivery_id = db.execute(
                    get_query("insert_delivery.sql"),
                    (order["address_id"], order_id),
                ).lastrowid
                db.executemany(
                    get_query("insert_delivery_item.sql"),
                    [(idx, delivery_id, quantity, order_id, idx) for idx, quantity in quantities.items()],
                )
                db.executemany(
                    get_query("insert_delivery_batch_allocation.sql"),
                    [(idx, delivery_id, batch_id, quantity) for idx, batch_id, quantity in allocations],
                )
        except sqlite3.IntegrityError:
            flash("Stock or reservations changed. Review the order and try again.", "order-error")
            return redirect(orders_url, code=303)

        return redirect(deliveries_url, code=303)


    @app.post("/warehouse/medicines/add")
    @role_required(False)
    def add_medicine():
        db = get_db()

        try:
            barcode = int(request.form.get("barcode", ""))
            name = request.form.get("commercial_name", "").strip()
            unit = request.form.get("measure_unit", "").strip()
            package_qty = int(request.form.get("package_qty", ""))
            price = float(request.form.get("unit_price", ""))

            if (
                not 0 < barcode <= 2**63 - 1
                or not name
                or len(name) > 255
                or not unit
                or len(unit) > 255
                or not 0 < package_qty <= 2**63 - 1
                or not math.isfinite(price)
                or price < 0
            ):
                raise ValueError

            substance_names = request.form.getlist("substance_name")
            contents = request.form.getlist("content")
            content_units = request.form.getlist("content_unit")

            if not (
                1 <= len(substance_names) <= 30
                and len(substance_names) == len(contents)
                and len(contents) == len(content_units)
            ):
                raise ValueError

            composition = []
            seen = set()

            for substance, content, content_unit in zip(
                substance_names, contents, content_units
            ):
                substance = substance.strip().lower()
                content = float(content)
                content_unit = content_unit.strip()

                if (
                    not substance
                    or len(substance) > 255
                    or substance in seen
                    or not math.isfinite(content)
                    or content <= 0
                    or not content_unit
                    or len(content_unit) > 255
                ):
                    raise ValueError

                seen.add(substance)
                composition.append(
                    (substance, content, content_unit)
                )

        except ValueError:
            flash(
                "Invalid medicine or composition details.",
                "medicine-error"
            )
            return redirect(url_for("warehouse") + "#catalog")

        try:
            with db:
                db.execute(
                    get_query("insert_medicine.sql"),
                    (barcode, name, unit, package_qty, price)
                )

                for substance, content, content_unit in composition:

                    db.execute(
                        get_query("insert_active_substance.sql"),
                        (substance,)
                    )

                    db.execute(
                        get_query("insert_medicine_composition.sql"),
                        (barcode, substance, content, content_unit)
                    )

        except sqlite3.IntegrityError:
            flash(
                "Medicine could not be added. "
                "Check for duplicate barcode or invalid data.",
                "medicine-error"
            )
            return redirect(url_for("warehouse") + "#catalog")

        flash("Medicine added successfully.", "medicine-success")
        return redirect(url_for("warehouse") + "#catalog")
    
    @app.route("/warehouse/medicines/<int:barcode>/edit",
               methods=["GET", "POST"])
    @role_required(False)
    def edit_medicine(barcode):
        db = get_db()

        if not 0 < barcode <= 2**63 - 1:
            return "Medicine not found.", 404

        medicine = db.execute(
            get_query("get_medicine.sql"),
            (barcode,)
        ).fetchone()

        if medicine is None:
            return "Medicine not found.", 404

        if request.method == "POST":
            try:
                name = request.form.get(
                    "commercial_name", ""
                ).strip()

                unit = request.form.get(
                    "measure_unit", ""
                ).strip()

                package_qty = int(
                    request.form.get("package_qty", "")
                )

                price = float(
                    request.form.get("unit_price", "")
                )

                if (
                    not name
                    or len(name) > 255
                    or not unit
                    or len(unit) > 255
                    or not 0 < package_qty <= 2**63 - 1
                    or not math.isfinite(price)
                    or price < 0
                ):
                    raise ValueError

            except ValueError:
                flash("Invalid medicine details.",
                      "medicine-error")
                return redirect(url_for(
                    "edit_medicine", barcode=barcode
                ))

            try:
                with db:
                    result = db.execute(
                        get_query("update_medicine.sql"),
                        (name, unit, package_qty,
                         price, barcode)
                    )

                    if result.rowcount == 0:
                        return "Medicine not found.", 404

            except sqlite3.IntegrityError:
                flash("Could not update medicine.",
                      "medicine-error")
                return redirect(url_for(
                    "edit_medicine", barcode=barcode
                ))

            flash("Medicine updated successfully.",
                  "medicine-success")

            return redirect(url_for("warehouse") + "#catalog")

        return render_template(
            "medicine-edit.html",
            view="warehouse",
            medicine=medicine
        )

    @app.post("/warehouse/medicines/<int:barcode>/delete")
    @role_required(False)
    def delete_medicine(barcode):
        db = get_db()

        if not 0 < barcode <= 2**63 - 1:
            return "Medicine not found.", 404

        try:
            with db:
                db.execute(
                    get_query("delete_medicine_composition.sql"),
                    (barcode,)
                )

                result = db.execute(
                    get_query("delete_medicine.sql"),
                    (barcode,)
                )

                if result.rowcount == 0:
                    flash("Medicine not found.",
                          "medicine-error")
                else:
                    flash("Medicine deleted successfully.",
                          "medicine-success")

        except sqlite3.IntegrityError:
            flash(
                "Cannot delete medicine because it is "
                "linked to batches, orders or other records.",
                "medicine-error"
            )

        return redirect(url_for("warehouse") + "#catalog")

    @app.get("/warehouse/medicines/<int:barcode>/composition")
    @role_required(False)
    def medicine_composition(barcode):
        db = get_db()

        if not 0 < barcode <= 2**63 - 1:
            return "Medicine not found.", 404

        medicine = db.execute(
            get_query("get_medicine.sql"),
            (barcode,)
        ).fetchone()

        if medicine is None:
            return "Medicine not found.", 404

        composition = db.execute(
            get_query("get_medicine_composition.sql"),
            (barcode,)
        ).fetchall()

        return render_template(
            "medicine-composition.html",
            view="warehouse",
            medicine=medicine,
            composition=composition
        )
    

    @app.route(
        "/warehouse/medicines/<int:barcode>/batches",
        methods=["GET", "POST"]
    )
    
    @role_required(False)
    def medicine_batches(barcode):
        db = get_db()

        if not 0 < barcode <= 2**63 - 1:
            return "Medicine not found.", 404

        medicine = db.execute(
            get_query("get_medicine.sql"),
            (barcode,)
        ).fetchone()

        if medicine is None:
            return "Medicine not found.", 404

        if request.method == "POST":
            try:
                number = int(
                    request.form.get("number", "")
                )

                quantity = int(
                    request.form.get("available_qty", "")
                )

                expiration = request.form.get(
                    "exp_date", ""
                ).strip()

                expiration_date = date.fromisoformat(expiration)

                if (
                    not 0 < number <= 2**63 - 1
                    or not 1 <= quantity <= 1000000
                    or expiration_date < date.today()
                ):
                    raise ValueError

                expiration = expiration_date.isoformat()

            except ValueError:
                flash("Invalid batch details.", "batch-error")
                return redirect(url_for(
                    "medicine_batches", barcode=barcode
                ))

            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")

                    existing = db.execute(
                        get_query("find_batch_by_number.sql"),
                        (barcode, number)
                    ).fetchone()

                    if existing:
                        flash(
                            "Batch number already exists.",
                            "batch-error"
                        )
                        return redirect(url_for(
                            "medicine_batches", barcode=barcode
                        ))

                    previous_movement_id = db.execute(
                        get_query("get_last_stock_movement_id.sql")
                    ).fetchone()["last_id"]

                    batch_id = db.execute(
                        get_query("insert_batch.sql"),
                        (barcode, expiration, quantity, number)
                    ).lastrowid

                    movement = db.execute(
                        get_query("set_stock_movement_context.sql"),
                        (
                            "New batch registered",
                            g.user["id"],
                            batch_id,
                            previous_movement_id
                        )
                    )

                    if movement.rowcount != 1:
                        raise sqlite3.IntegrityError(
                            "Stock movement could not be recorded."
                        )

                flash("Batch added successfully.", "batch-success")

            except sqlite3.IntegrityError:
                flash("Could not add batch.", "batch-error")

            return redirect(url_for(
                "medicine_batches", barcode=barcode
            ))

        batches = db.execute(
            get_query("get_medicine_batches.sql"),
            (barcode,)
        ).fetchall()

        total_stock = sum(
            batch["available_qty"] for batch in batches
        )

        stock_summary = db.execute(
            get_query("get_medicine_stock_summary.sql"),
            (barcode, barcode)
        ).fetchone()

        return render_template(
            "medicine-batches.html",
            view="warehouse",
            medicine=medicine,
            batches=batches,
            total_stock=total_stock,
            stock_summary=stock_summary,
            today=date.today().isoformat()
        )
    

    @app.post("/warehouse/medicines/<int:barcode>/batches/<int:batch_id>/quantity")
    @role_required(False)
    def update_batch_quantity(barcode, batch_id):
        db = get_db()
        back_url = url_for("medicine_batches", barcode=barcode)

        if not (0 < barcode <= 2**63 - 1
                and 0 < batch_id <= 2**63 - 1):
            return "Batch not found.", 404

        try:
            quantity = int(request.form.get("quantity", ""))
            reason = request.form.get("reason", "").strip()

            if (
                not 0 <= quantity <= 2**63 - 1
                or not reason
                or len(reason) > 500
            ):
                raise ValueError

        except ValueError:
            flash("Enter a valid quantity and reason.", "batch-error")
            return redirect(back_url, code=303)

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                batch = db.execute("""
                    SELECT b.available_qty,
                           date(b.exp_date) >=
                           date('now', 'localtime') AS is_current,

                           COALESCE((
                               SELECT SUM(available_qty)
                               FROM Batch
                               WHERE med_id = b.med_id
                               AND date(exp_date) >=
                                   date('now', 'localtime')
                           ), 0)
                           -
                           COALESCE((
                               SELECT SUM(MAX(reserved_qty, pending_qty))
                               FROM Order_Item_Totals
                               WHERE medicine_id = b.med_id
                           ), 0) AS unreserved_qty

                    FROM Batch b
                    WHERE b.id = ? AND b.med_id = ?
                """, (batch_id, barcode)).fetchone()

                if batch is None:
                    return "Batch not found.", 404

                reduction = batch["available_qty"] - quantity

                if (
                    batch["is_current"]
                    and reduction > 0
                    and reduction > batch["unreserved_qty"]
                ):
                    flash(
                        "Cannot reduce stock below reserved quantities.",
                        "batch-error"
                    )
                    return redirect(back_url, code=303)

                if quantity == batch["available_qty"]:
                    flash("Stock quantity is unchanged.", "batch-success")
                    return redirect(back_url, code=303)

                previous_movement_id = db.execute(
                    get_query("get_last_stock_movement_id.sql")
                ).fetchone()["last_id"]

                db.execute(
                    get_query("update_batch_quantity.sql"),
                    (quantity, batch_id, barcode)
                )

                movement = db.execute(
                    get_query("set_stock_movement_context.sql"),
                    (
                        reason,
                        g.user["id"],
                        batch_id,
                        previous_movement_id
                    )
                )

                if movement.rowcount != 1:
                    raise sqlite3.IntegrityError(
                        "Stock history could not be recorded."
                    )

        except sqlite3.IntegrityError:
            flash(
                "Cannot update stock due to existing reservations.",
                "batch-error"
            )
            return redirect(back_url, code=303)

        flash("Batch quantity updated successfully.", "batch-success")
        return redirect(back_url, code=303)

    @app.post("/warehouse/medicines/<int:barcode>/batches/<int:batch_id>/edit")
    @role_required(False)
    def edit_batch_details(barcode, batch_id):
        db = get_db()
        back_url = url_for("medicine_batches", barcode=barcode)

        if not (0 < barcode <= 2**63 - 1
                and 0 < batch_id <= 2**63 - 1):
            return "Batch not found.", 404

        try:
            number = int(request.form.get("number", ""))
            exp_date = date.fromisoformat(
                request.form.get("exp_date", "")
            )

            if not 0 < number <= 2**63 - 1:
                raise ValueError

        except ValueError:
            flash("Invalid batch details.", "batch-error")
            return redirect(back_url, code=303)

        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                batch = db.execute("""
                    SELECT b.available_qty,
                           date(b.exp_date) >=
                           date('now', 'localtime') AS is_current,

                           COALESCE((
                               SELECT SUM(available_qty)
                               FROM Batch
                               WHERE med_id = b.med_id
                               AND date(exp_date) >=
                                   date('now', 'localtime')
                           ), 0)
                           -
                           COALESCE((
                               SELECT SUM(MAX(reserved_qty, pending_qty))
                               FROM Order_Item_Totals
                               WHERE medicine_id = b.med_id
                           ), 0) AS unreserved_qty

                    FROM Batch b
                    WHERE b.id = ? AND b.med_id = ?
                """, (batch_id, barcode)).fetchone()

                if batch is None:
                    return "Batch not found.", 404

                if (
                    batch["is_current"]
                    and exp_date < date.today()
                    and batch["available_qty"] > 0
                    and batch["available_qty"] > batch["unreserved_qty"]
                ):
                    flash(
                        "Expiry change conflicts with reserved stock.",
                        "batch-error"
                    )
                    return redirect(back_url, code=303)

                result = db.execute(
                    get_query("update_batch_details.sql"),
                    {
                        "number": number,
                        "exp_date": exp_date.isoformat(),
                        "batch_id": batch_id,
                        "barcode": barcode
                    }
                )

                if result.rowcount == 0:
                    flash(
                        "Duplicate batch number or batch linked "
                        "to deliveries or returns.",
                        "batch-error"
                    )
                    return redirect(back_url, code=303)

        except sqlite3.IntegrityError:
            flash("Could not update batch.", "batch-error")
            return redirect(back_url, code=303)

        flash("Batch details updated successfully.", "batch-success")
        return redirect(back_url, code=303)


    @app.post("/pharmacy/cart/check")
    @role_required(True)
    def check_cart_availability():
        db = get_db()
        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            return jsonify(error="Invalid cart."), 400

        if str(data.get("user_id")) != str(g.user["id"]):
            return jsonify(error="Your account has changed."), 403

        items = data.get("items")

        if not isinstance(items, list) or not items:
            return jsonify(error="Your cart is empty."), 400

        warnings = []
        seen = set()

        with db:
            db.execute("BEGIN")

            for item in items:
                if not isinstance(item, dict):
                    return jsonify(error="Invalid cart item."), 400

                barcode = item.get("barcode")
                quantity = item.get("quantity")

                if (
                    not isinstance(barcode, str)
                    or not barcode.isascii()
                    or not barcode.isdigit()
                    or len(barcode) > 19
                    or not 0 < int(barcode) <= 2**63 - 1
                    or str(int(barcode)) != barcode
                    or barcode in seen
                    or type(quantity) is not int
                    or not 1 <= quantity <= 1_000_000
                ):
                    return jsonify(error="Invalid cart item."), 400

                seen.add(barcode)

                medicine = db.execute(
                    get_query("get_cart_medicine_availability.sql"),
                    (barcode,)
                ).fetchone()

                if medicine is None:
                    return jsonify(
                        error="A medicine no longer exists in the catalog."
                    ), 400

                if quantity > medicine["available"]:
                    warnings.append({
                        "medicine_name": medicine["medicine_name"],
                        "status": (
                            "unavailable"
                            if medicine["available"] == 0
                            else "insufficient"
                        )
                    })

        return jsonify(warnings=warnings)

    @app.get("/warehouse/stock-history")
    @role_required(False)
    def stock_history():
        db = get_db()

        stock_movements = db.execute(
            get_query("get_stock_movements.sql")
        ).fetchall()

        return render_template(
            "stock-history.html",
            view="warehouse",
            stock_movements=stock_movements
        )
    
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

        
        flash(
            f"Order #{order_id} submitted successfully.",
            "order-success"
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
