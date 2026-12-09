import re
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_db, log_activity

auth_bp = Blueprint("auth", __name__)

def is_valid_email(email):
    """Validates email format using regex."""
    pattern = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
    return re.match(pattern, email) is not None

def is_valid_phone(phone):
    """Validates phone number (digits, length 10 to 15)."""
    clean_phone = re.sub(r"[-\s+()]", "", phone)
    return clean_phone.isdigit() and (10 <= len(clean_phone) <= 15)

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in as administrator.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        if session.get("user_role") != "admin":
            flash("Access denied. Administrator privileges required.", "danger")
            return redirect(url_for("user.dashboard"))
        return f(*args, **kwargs)
    return decorated_function

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        if session.get("user_role") == "admin":
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("user.dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "danger")
            return render_template("login.html", email=email)

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE LOWER(email) = ?", (email,)).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            # Session assignment
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_email"] = user["email"]
            session["user_role"] = user["role"]
            session.permanent = True

            log_activity(
                action="USER_LOGIN",
                details=f"User {user['name']} ({user['email']}) logged in.",
                user_id=user["id"],
                user_name=user["name"],
                ip_address=request.remote_addr,
                conn=db
            )

            flash(f"Welcome back, {user['name']}!", "success")
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)

            if user["role"] == "admin":
                return redirect(url_for("admin.dashboard"))
            return redirect(url_for("user.dashboard"))
        else:
            flash("Invalid email address or password. Please try again.", "danger")
            return render_template("login.html", email=email)

    return render_template("login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("user.dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        # Validations
        errors = []
        if not name or len(name) < 2:
            errors.append("Please enter your full name (at least 2 characters).")
        if not phone or not is_valid_phone(phone):
            errors.append("Please provide a valid 10-15 digit phone number.")
        if not email or not is_valid_email(email):
            errors.append("Please enter a valid email address.")
        if not password or len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("register.html", name=name, phone=phone, email=email)

        db = get_db()
        existing = db.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
        if existing:
            flash("An account with this email address already exists. Please log in.", "warning")
            return render_template("register.html", name=name, phone=phone, email=email)

        hashed_pw = generate_password_hash(password)
        try:
            db.execute("""
                INSERT INTO users (name, phone, email, password_hash, role)
                VALUES (?, ?, ?, ?, 'user')
            """, (name, phone, email, hashed_pw))
            db.commit()

            log_activity(
                action="USER_REGISTRATION",
                details=f"New user registered: {name} ({email})",
                user_name=name,
                ip_address=request.remote_addr,
                conn=db
            )

            flash("Account registered successfully! You can now log in.", "success")
            return redirect(url_for("auth.login"))
        except Exception as e:
            db.rollback()
            flash(f"Registration failed: {str(e)}", "danger")
            return render_template("register.html", name=name, phone=phone, email=email)

    return render_template("register.html")


@auth_bp.route("/logout")
def logout():
    user_name = session.get("user_name", "User")
    session.clear()
    flash(f"You have been logged out safely.", "info")
    return redirect(url_for("auth.login"))
