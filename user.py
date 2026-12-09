from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_db, log_activity
from auth import login_required
from booking import book_event_synchronized, cancel_event_registration

user_bp = Blueprint("user", __name__)

@user_bp.before_request
@login_required
def before_user_request():
    """Ensure user is logged in for all user routes."""
    pass

# ==============================================================================
# 1. USER DASHBOARD OVERVIEW
# ==============================================================================
@user_bp.route("/dashboard")
def dashboard():
    user_id = session.get("user_id")
    db = get_db()

    # User profile
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    # Total active events available
    total_available_events = db.execute("SELECT COUNT(*) as c FROM events WHERE status = 'active'").fetchone()["c"]

    # User's total confirmed registrations
    my_registrations_count = db.execute("""
        SELECT COUNT(*) as c FROM registrations 
        WHERE user_id = ? AND registration_status = 'confirmed'
    """, (user_id,)).fetchone()["c"]

    # Upcoming events user is registered for
    my_upcoming_events = db.execute("""
        SELECT r.id as reg_id, r.registered_at, r.registration_status,
               e.id as event_id, e.name, e.event_date, e.start_time, e.end_time, e.venue, e.category
        FROM registrations r
        JOIN events e ON r.event_id = e.id
        WHERE r.user_id = ? AND r.registration_status = 'confirmed'
        ORDER BY e.event_date ASC
        LIMIT 5
    """, (user_id,)).fetchall()

    # Featured available events
    featured_events = db.execute("""
        SELECT e.*,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count,
               EXISTS(SELECT 1 FROM registrations r WHERE r.event_id = e.id AND r.user_id = ? AND r.registration_status = 'confirmed') as is_registered
        FROM events e
        WHERE e.status = 'active'
        ORDER BY e.event_date ASC
        LIMIT 4
    """, (user_id,)).fetchall()

    return render_template(
        "user/dashboard.html",
        user=user,
        total_available_events=total_available_events,
        my_registrations_count=my_registrations_count,
        my_upcoming_events=my_upcoming_events,
        featured_events=featured_events
    )

# ==============================================================================
# 2. EXPLORE EVENTS
# ==============================================================================
@user_bp.route("/explore")
def explore():
    user_id = session.get("user_id")
    category = request.args.get("category", "").strip()
    search = request.args.get("search", "").strip()
    db = get_db()

    query = """
        SELECT e.*,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count,
               EXISTS(SELECT 1 FROM registrations r WHERE r.event_id = e.id AND r.user_id = ? AND r.registration_status = 'confirmed') as is_registered
        FROM events e
        WHERE e.status != 'cancelled'
    """
    params = [user_id]

    if category:
        query += " AND e.category = ?"
        params.append(category)

    if search:
        query += " AND (e.name LIKE ? OR e.description LIKE ? OR e.venue LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    query += " ORDER BY e.event_date ASC, e.start_time ASC"
    events = db.execute(query, params).fetchall()

    categories = db.execute("SELECT DISTINCT category FROM events WHERE status != 'cancelled'").fetchall()

    return render_template(
        "user/explore.html",
        events=events,
        categories=[c["category"] for c in categories],
        selected_category=category,
        search=search
    )

# ==============================================================================
# 3. REGISTER FOR EVENT (CALLS SYNCHRONIZED MUTEX ROUTINE)
# ==============================================================================
@user_bp.route("/events/register/<int:event_id>", methods=["POST"])
def register_event(event_id):
    user_id = session.get("user_id")
    user_name = session.get("user_name", "User")
    ip_addr = request.remote_addr

    thread_name = f"User-{user_id}-WebReq"
    success, message = book_event_synchronized(
        user_id=user_id,
        event_id=event_id,
        thread_name=thread_name,
        user_name=user_name,
        ip_address=ip_addr
    )

    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({
            "success": success,
            "message": message
        })

    if success:
        flash(message, "success")
    else:
        flash(message, "danger")

    return redirect(request.referrer or url_for("user.explore"))

# ==============================================================================
# 4. MY REGISTRATIONS & CANCELLATION
# ==============================================================================
@user_bp.route("/my-registrations")
def my_registrations():
    user_id = session.get("user_id")
    db = get_db()
    
    registrations = db.execute("""
        SELECT r.id as reg_id, r.registered_at, r.registration_status,
               e.id as event_id, e.name as event_name, e.description, e.category,
               e.event_date, e.start_time, e.end_time, e.venue, e.status as event_status
        FROM registrations r
        JOIN events e ON r.event_id = e.id
        WHERE r.user_id = ?
        ORDER BY r.registered_at DESC
    """, (user_id,)).fetchall()

    return render_template("user/my_registrations.html", registrations=registrations)

@user_bp.route("/registrations/cancel/<int:reg_id>", methods=["POST"])
def cancel_registration(reg_id):
    user_id = session.get("user_id")
    success, message = cancel_event_registration(reg_id, user_id=user_id, is_admin=False)
    
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({
            "success": success,
            "message": message
        })

    if success:
        flash(message, "success")
    else:
        flash(message, "danger")

    return redirect(url_for("user.my_registrations"))

# ==============================================================================
# 5. USER PROFILE & PASSWORD
# ==============================================================================
@user_bp.route("/profile", methods=["GET", "POST"])
def profile():
    user_id = session.get("user_id")
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    if request.method == "POST":
        action = request.form.get("action")

        if action == "update_info":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()

            if not name or len(name) < 2:
                flash("Name must be at least 2 characters.", "danger")
            elif not phone:
                flash("Phone number is required.", "danger")
            else:
                db.execute("UPDATE users SET name = ?, phone = ? WHERE id = ?", (name, phone, user_id))
                db.commit()
                session["user_name"] = name
                flash("Profile updated successfully.", "success")
                return redirect(url_for("user.profile"))

        elif action == "change_password":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")

            if not check_password_hash(user["password_hash"], current_pw):
                flash("Current password incorrect.", "danger")
            elif len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
            elif new_pw != confirm_pw:
                flash("New passwords do not match.", "danger")
            else:
                new_hash = generate_password_hash(new_pw)
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user_id))
                db.commit()
                flash("Password updated successfully.", "success")
                return redirect(url_for("user.profile"))

    return render_template("user/profile.html", user=user)
