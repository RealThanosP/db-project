import os
import sqlite3
import sys
from pathlib import Path
from functools import wraps
from flask import Flask, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash
from app.db import get_db, init_app

# Magic Values, this is where the magic happens
QUERY_DIR = Path(__file__).resolve().parent / "queries"

def _secret_from_env_file(path: Path) -> str | None:
    if not path.is_file():
        return None

    for line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and name.strip() == "SECRET_KEY":
            return value.strip().strip("\"'") or None
    return None

def get_query(filename):
    return (QUERY_DIR / filename).read_text(encoding="utf-8").strip().rstrip(";")

def pharmacy_form_id(value: str) -> int | None:
    try:
        pharmacy_id = int(value)
    except ValueError:
        return None
    return pharmacy_id if -(2**63) <= pharmacy_id < 2**63 else None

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
            g.user = get_db().execute('SELECT id, name, password, employer_id FROM "User" WHERE id = ?', (user_id,)).fetchone()
            if g.user is None:
                session.clear()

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

        return render_template(
            "pharmacy.html", view="pharmacy", medicines=medicines, query=q
        )

    @app.get("/warehouse")
    @role_required(False)
    def warehouse():
        q = request.args.get("q", "").strip()
        # Reservations and pending deliveries can overlap for the same order item.
        # Count the larger of the two, as the schema does, without joining batches
        # and order items together (which would multiply their quantities).
        pattern = "%" + q + "%"
        db = get_db()
        query = get_query("med_catalog.sql")

        medicines = db.execute(query, (pattern, pattern)).fetchall()

        return render_template(
            "warehouse.html", view="warehouse", medicines=medicines, query=q
        )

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
                if not db.execute('SELECT 1 FROM "Pharmacy" WHERE id = ?', (pharmacy_id,)).fetchone():
                    error = "Select an existing pharmacy."
                elif db.execute('SELECT 1 FROM "User" WHERE employer_id = ? AND username = ?', (pharmacy_id, username)).fetchone():
                    error = "That username is already in use at this pharmacy."
            elif mode == "new":
                if (not pharmacy_name or not city or not street or not vat.isascii()
                        or not vat.isdigit() or len(vat) != 9
                        or any(len(value) > 255 for value in (pharmacy_name, city, street, email))):
                    error = "Enter a pharmacy name, city, street and 9-digit VAT number."
                elif db.execute('SELECT 1 FROM "Pharmacy" WHERE VAT = ?', (int(vat),)).fetchone():
                    error = "A pharmacy with this VAT number already exists; select it instead."
            else:
                error = "Choose how to associate your pharmacy."

            if error is None:
                password_hash = generate_password_hash(password)
                try:
                    with db:
                        if mode == "new":
                            address_id = db.execute(
                                get_query("insert_address.sql"), (city, street, st_name, floor)
                            ).lastrowid
                            pharmacy_id = db.execute(
                                get_query("insert_pharmacy.sql"), (int(vat), email or None, pharmacy_name, address_id)
                            ).lastrowid
                        user_id = db.execute(
                            get_query("insert_user.sql"), (username, name, password_hash, pharmacy_id)
                        ).lastrowid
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
