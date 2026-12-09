import io
import csv
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, Response, session
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_db, log_activity
from auth import admin_required
from synchronization import get_concurrency_snapshot, reset_concurrency_monitor
from concurrency_lab import run_unsafe_concurrency_lab, run_safe_concurrency_lab, run_predefined_scenario
from booking import cancel_event_registration

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

@admin_bp.before_request
@admin_required
def before_admin_request():
    """Enforces admin authentication across all /admin routes."""
    pass

# ==============================================================================
# 1. ADMIN DASHBOARD OVERVIEW
# ==============================================================================
@admin_bp.route("/dashboard")
def dashboard():
    db = get_db()

    # 1. Total Events
    total_events = db.execute("SELECT COUNT(*) as c FROM events").fetchone()["c"]

    # 2. Total Registered Users (role='user')
    total_users = db.execute("SELECT COUNT(*) as c FROM users WHERE role = 'user'").fetchone()["c"]

    # 3. Total Registrations (confirmed)
    total_registrations = db.execute("SELECT COUNT(*) as c FROM registrations WHERE registration_status = 'confirmed'").fetchone()["c"]

    # 4. Total Capacity & Available Slots
    events = db.execute("""
        SELECT e.id, e.name, e.max_slots, e.status, e.event_date, e.venue,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count
        FROM events e
        ORDER BY e.created_at DESC
    """).fetchall()

    total_capacity = sum(e["max_slots"] for e in events)
    total_available_slots = sum(max(0, e["max_slots"] - e["registered_count"]) for e in events)
    total_fully_booked = sum(1 for e in events if e["registered_count"] >= e["max_slots"] and e["max_slots"] > 0)

    # 5. Recent Registrations
    recent_registrations = db.execute("""
        SELECT r.id, r.registered_at, r.registration_status,
               u.name as user_name, u.email as user_email,
               e.name as event_name, e.venue
        FROM registrations r
        JOIN users u ON r.user_id = u.id
        JOIN events e ON r.event_id = e.id
        ORDER BY r.registered_at DESC
        LIMIT 6
    """).fetchall()

    # Chart Data: registrations per event (top 6 active events)
    chart_events = []
    for ev in events[:8]:
        chart_events.append({
            "name": ev["name"],
            "registered": ev["registered_count"],
            "available": max(0, ev["max_slots"] - ev["registered_count"])
        })

    return render_template(
        "admin/dashboard.html",
        total_events=total_events,
        total_users=total_users,
        total_registrations=total_registrations,
        total_available_slots=total_available_slots,
        total_fully_booked=total_fully_booked,
        total_capacity=total_capacity,
        recent_registrations=recent_registrations,
        events=events,
        chart_events=chart_events
    )

# ==============================================================================
# 2. MANAGE EVENTS & ADD EVENT
# ==============================================================================
@admin_bp.route("/events")
def manage_events():
    db = get_db()
    events = db.execute("""
        SELECT e.*,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count
        FROM events e
        ORDER BY e.created_at DESC
    """).fetchall()

    return render_template("admin/events.html", events=events)

@admin_bp.route("/events/add", methods=["GET", "POST"])
def add_event():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "Workshop").strip()
        event_date = request.form.get("event_date", "").strip()
        start_time = request.form.get("start_time", "").strip()
        end_time = request.form.get("end_time", "").strip()
        venue = request.form.get("venue", "").strip()
        max_slots_raw = request.form.get("max_slots", "0").strip()
        image_url = request.form.get("image_url", "").strip()
        registration_deadline = request.form.get("registration_deadline", "").strip()
        status = request.form.get("status", "active").strip()

        errors = []
        if not name:
            errors.append("Event name is required.")
        if not event_date:
            errors.append("Event date is required.")
        if not venue:
            errors.append("Venue is required.")
        
        try:
            max_slots = int(max_slots_raw)
            if max_slots <= 0:
                errors.append("Maximum slots must be at least 1.")
        except ValueError:
            errors.append("Maximum slots must be a valid positive integer.")

        if not registration_deadline:
            registration_deadline = event_date

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("admin/add_event.html", form=request.form)

        db = get_db()
        try:
            cursor = db.cursor()
            cursor.execute("""
                INSERT INTO events (name, description, category, event_date, start_time, end_time, venue, max_slots, image_url, registration_deadline, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, description, category, event_date, start_time, end_time, venue, max_slots, image_url, registration_deadline, status))
            db.commit()

            log_activity(
                action="EVENT_CREATED",
                details=f"Admin created event '{name}' (Capacity: {max_slots})",
                user_id=session.get("user_id"),
                user_name=session.get("user_name"),
                conn=db
            )

            flash(f"Event '{name}' created successfully!", "success")
            return redirect(url_for("admin.manage_events"))
        except Exception as e:
            db.rollback()
            flash(f"Failed to create event: {str(e)}", "danger")
            return render_template("admin/add_event.html", form=request.form)

    return render_template("admin/add_event.html", form={})

@admin_bp.route("/events/edit/<int:event_id>", methods=["GET", "POST"])
def edit_event(event_id):
    db = get_db()
    event = db.execute("""
        SELECT e.*,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count
        FROM events e WHERE e.id = ?
    """, (event_id,)).fetchone()

    if not event:
        flash("Event not found.", "danger")
        return redirect(url_for("admin.manage_events"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "Workshop").strip()
        event_date = request.form.get("event_date", "").strip()
        start_time = request.form.get("start_time", "").strip()
        end_time = request.form.get("end_time", "").strip()
        venue = request.form.get("venue", "").strip()
        max_slots_raw = request.form.get("max_slots", "0").strip()
        image_url = request.form.get("image_url", "").strip()
        registration_deadline = request.form.get("registration_deadline", "").strip()
        status = request.form.get("status", "active").strip()

        try:
            new_max_slots = int(max_slots_raw)
        except ValueError:
            flash("Invalid slot capacity.", "danger")
            return render_template("admin/edit_event.html", event=event)

        # CRITICAL VALIDATION: Cannot reduce capacity below already confirmed registrations!
        confirmed_count = event["registered_count"]
        if new_max_slots < confirmed_count:
            flash(f"Cannot reduce capacity to {new_max_slots}. There are already {confirmed_count} confirmed registrations.", "danger")
            return render_template("admin/edit_event.html", event=event)

        try:
            db.execute("""
                UPDATE events 
                SET name = ?, description = ?, category = ?, event_date = ?,
                    start_time = ?, end_time = ?, venue = ?, max_slots = ?,
                    image_url = ?, registration_deadline = ?, status = ?
                WHERE id = ?
            """, (name, description, category, event_date, start_time, end_time, venue, new_max_slots, image_url, registration_deadline, status, event_id))
            db.commit()

            log_activity(
                action="EVENT_UPDATED",
                details=f"Admin updated event #{event_id} '{name}'. Max slots: {new_max_slots}",
                user_id=session.get("user_id"),
                user_name=session.get("user_name"),
                conn=db
            )

            flash(f"Event '{name}' updated successfully.", "success")
            return redirect(url_for("admin.manage_events"))
        except Exception as e:
            db.rollback()
            flash(f"Failed to update event: {str(e)}", "danger")

    return render_template("admin/edit_event.html", event=event)

@admin_bp.route("/events/delete/<int:event_id>", methods=["POST"])
def delete_event(event_id):
    db = get_db()
    event = db.execute("""
        SELECT e.*,
               (SELECT COUNT(*) FROM registrations r WHERE r.event_id = e.id AND r.registration_status = 'confirmed') as registered_count
        FROM events e WHERE e.id = ?
    """, (event_id,)).fetchone()

    if not event:
        flash("Event not found.", "danger")
        return redirect(url_for("admin.manage_events"))

    if event["registered_count"] > 0:
        flash(f"Cannot delete '{event['name']}' because it has {event['registered_count']} confirmed registrations. Change status to 'cancelled' instead.", "warning")
        return redirect(url_for("admin.manage_events"))

    try:
        db.execute("DELETE FROM events WHERE id = ?", (event_id,))
        db.commit()
        log_activity(
            action="EVENT_DELETED",
            details=f"Admin deleted event #{event_id} '{event['name']}'",
            user_id=session.get("user_id"),
            user_name=session.get("user_name"),
            conn=db
        )
        flash(f"Event '{event['name']}' deleted.", "success")
    except Exception as e:
        db.rollback()
        flash(f"Error deleting event: {str(e)}", "danger")

    return redirect(url_for("admin.manage_events"))

# ==============================================================================
# 3. REGISTRATIONS & CSV EXPORT
# ==============================================================================
@admin_bp.route("/registrations")
def registrations():
    db = get_db()
    search = request.args.get("search", "").strip()
    event_filter = request.args.get("event_id", "").strip()

    query = """
        SELECT r.id, r.registered_at, r.registration_status,
               u.id as user_id, u.name as user_name, u.email as user_email, u.phone as user_phone,
               e.id as event_id, e.name as event_name, e.venue, e.event_date
        FROM registrations r
        JOIN users u ON r.user_id = u.id
        JOIN events e ON r.event_id = e.id
        WHERE 1=1
    """
    params = []

    if search:
        query += " AND (u.name LIKE ? OR u.email LIKE ? OR e.name LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    if event_filter:
        query += " AND r.event_id = ?"
        params.append(event_filter)

    query += " ORDER BY r.registered_at DESC"
    reg_list = db.execute(query, params).fetchall()

    all_events = db.execute("SELECT id, name FROM events ORDER BY name ASC").fetchall()

    return render_template(
        "admin/registrations.html",
        registrations=reg_list,
        events=all_events,
        search=search,
        selected_event=event_filter
    )

@admin_bp.route("/registrations/cancel/<int:reg_id>", methods=["POST"])
def cancel_registration(reg_id):
    success, message = cancel_event_registration(reg_id, is_admin=True)
    if success:
        flash(message, "success")
    else:
        flash(message, "danger")
    return redirect(url_for("admin.registrations"))

@admin_bp.route("/registrations/export/csv")
def export_registrations_csv():
    db = get_db()
    rows = db.execute("""
        SELECT r.id, u.name as user_name, u.email as user_email, u.phone as user_phone,
               e.name as event_name, e.venue, e.event_date,
               r.registration_status, r.registered_at
        FROM registrations r
        JOIN users u ON r.user_id = u.id
        JOIN events e ON r.event_id = e.id
        ORDER BY r.registered_at DESC
    """).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Registration ID", "User Name", "User Email", "User Phone", "Event Name", "Venue", "Event Date", "Status", "Registered At"])

    for r in rows:
        writer.writerow([
            r["id"], r["user_name"], r["user_email"], r["user_phone"],
            r["event_name"], r["venue"], r["event_date"], r["registration_status"], r["registered_at"]
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=event_registrations_export.csv"}
    )

# ==============================================================================
# 4. USERS DIRECTORY
# ==============================================================================
@admin_bp.route("/users")
def users_list():
    db = get_db()
    users = db.execute("""
        SELECT u.id, u.name, u.phone, u.email, u.role, u.created_at,
               (SELECT COUNT(*) FROM registrations r WHERE r.user_id = u.id AND r.registration_status = 'confirmed') as total_events_registered
        FROM users u
        ORDER BY u.created_at DESC
    """).fetchall()

    return render_template("admin/users.html", users=users)

# ==============================================================================
# 5. CONCURRENCY LAB PAGE & LAB APIs
# ==============================================================================
@admin_bp.route("/concurrency-lab")
def concurrency_lab():
    return render_template("admin/concurrency_lab.html")

@admin_bp.route("/api/concurrency/snapshot")
def api_concurrency_snapshot():
    since_id = request.args.get("since_id", 0, type=int)
    return jsonify(get_concurrency_snapshot(since_id))

@admin_bp.route("/api/concurrency/run-unsafe", methods=["POST"])
def api_run_unsafe():
    data = request.get_json(silent=True) or {}
    threads = int(data.get("threads", 5))
    slots = int(data.get("slots", 1))
    
    # Run in isolated test harness
    result = run_unsafe_concurrency_lab(concurrent_threads=threads, available_slots=slots)
    return jsonify(result)

@admin_bp.route("/api/concurrency/run-safe", methods=["POST"])
def api_run_safe():
    data = request.get_json(silent=True) or {}
    threads = int(data.get("threads", 5))
    slots = int(data.get("slots", 1))

    # Run in isolated test harness
    result = run_safe_concurrency_lab(concurrent_threads=threads, available_slots=slots)
    return jsonify(result)

@admin_bp.route("/api/concurrency/run-scenario/<int:scenario_id>", methods=["POST"])
def api_run_scenario(scenario_id):
    result = run_predefined_scenario(scenario_id)
    return jsonify(result)

@admin_bp.route("/api/concurrency/clear-logs", methods=["POST"])
def api_clear_logs():
    reset_concurrency_monitor()
    return jsonify({"status": "success", "message": "Concurrency lab logs and monitor state cleared."})

# ==============================================================================
# 6. ACTIVITY LOGS
# ==============================================================================
@admin_bp.route("/logs")
def activity_logs():
    db = get_db()
    logs = db.execute("SELECT * FROM activity_logs ORDER BY timestamp DESC LIMIT 150").fetchall()
    return render_template("admin/logs.html", logs=logs)

# ==============================================================================
# 7. SETTINGS & PASSWORD CHANGE
# ==============================================================================
@admin_bp.route("/settings", methods=["GET", "POST"])
def settings():
    db = get_db()
    admin_user = db.execute("SELECT * FROM users WHERE id = ?", (session.get("user_id"),)).fetchone()

    if request.method == "POST":
        action = request.form.get("action")
        if action == "change_password":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")

            if not check_password_hash(admin_user["password_hash"], current_pw):
                flash("Current password incorrect.", "danger")
            elif len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
            elif new_pw != confirm_pw:
                flash("New passwords do not match.", "danger")
            else:
                new_hash = generate_password_hash(new_pw)
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, admin_user["id"]))
                db.commit()
                flash("Administrator password changed successfully!", "success")

        elif action == "purge_test_events":
            # Deletes isolated lab test events
            db.execute("DELETE FROM events WHERE name LIKE '[%-%]'")
            db.commit()
            flash("Cleaned up isolated lab demonstration test records.", "info")

    return render_template("admin/settings.html", admin=admin_user)
