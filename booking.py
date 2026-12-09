import time
import sqlite3
from flask import has_app_context, current_app
from config import Config
from database import get_db_connection, log_activity
from synchronization import (
    booking_lock,
    update_thread_state,
    add_log_entry,
    record_lock_state
)

def resolve_db_path(db_path=None):
    if db_path is not None:
        return db_path
    if has_app_context() and "DATABASE" in current_app.config:
        return current_app.config["DATABASE"]
    return Config.DATABASE

def book_event_synchronized(user_id, event_id, thread_name="User-Request", user_name=None, ip_address=None, db_path=None):
    """
    ============================================================================
    SYNCHRONIZED EVENT REGISTRATION (WITH PYTHON MUTEX)
    ============================================================================
    This is the core synchronized booking routine.
    The entire critical section is strictly enclosed within:
        with booking_lock:
    
    Guarantees:
    1. Lock is acquired BEFORE any availability check.
    2. Exactly ONE thread executes inside the critical section.
    3. Even under heavy concurrency, no overbooking or negative slot count can occur.
    4. Per-thread independent SQLite connection prevents cross-thread DB corruption.
    ============================================================================
    """
    active_db_path = resolve_db_path(db_path)

    # 1. Thread created & requested mutex
    update_thread_state(thread_name, "RUNNING", "Requested mutex lock")
    add_log_entry(thread_name, f"[{thread_name}] requested mutex", "info", "WAITING")

    # 2. Acquire Mutex (Critical Section Begins)
    with booking_lock:
        record_lock_state(True, thread_name)
        update_thread_state(thread_name, "LOCK ACQUIRED", "Acquired mutex lock")
        add_log_entry(thread_name, f"[{thread_name}] acquired mutex", "lock", "LOCK ACQUIRED")

        update_thread_state(thread_name, "CRITICAL SECTION", "Evaluating slot availability")
        add_log_entry(thread_name, f"[{thread_name}] entered critical section", "info", "CRITICAL SECTION")

        # Independent SQLite connection per thread
        conn = get_db_connection(active_db_path)
        cursor = conn.cursor()

        try:
            # 3. Read current event details
            cursor.execute("SELECT id, name, max_slots, status, registration_deadline FROM events WHERE id = ?", (event_id,))
            event = cursor.fetchone()

            if not event:
                add_log_entry(thread_name, f"[{thread_name}] rejected: Event not found", "danger", "REJECTED")
                update_thread_state(thread_name, "REJECTED", "Event not found")
                return False, "Registration Failed: Event does not exist."

            if event["status"] != "active":
                add_log_entry(thread_name, f"[{thread_name}] rejected: Event is inactive", "danger", "REJECTED")
                update_thread_state(thread_name, "REJECTED", "Event is inactive")
                return False, f"Registration Failed: Event is {event['status']}."

            # 4. Check for existing active registration by this user
            cursor.execute("""
                SELECT id FROM registrations 
                WHERE user_id = ? AND event_id = ? AND registration_status = 'confirmed'
            """, (user_id, event_id))
            existing_booking = cursor.fetchone()

            if existing_booking:
                add_log_entry(thread_name, f"[{thread_name}] rejected: Duplicate registration attempt", "warning", "REJECTED")
                update_thread_state(thread_name, "REJECTED", "Duplicate registration")
                return False, "Registration Failed: You have already registered for this event."

            # 5. Check available slots
            cursor.execute("""
                SELECT COUNT(*) as confirmed_count 
                FROM registrations 
                WHERE event_id = ? AND registration_status = 'confirmed'
            """, (event_id,))
            confirmed_count = cursor.fetchone()["confirmed_count"]
            available_slots = event["max_slots"] - confirmed_count

            add_log_entry(thread_name, f"[{thread_name}] checked available slots: {available_slots} (Capacity: {event['max_slots']})", "info", "CRITICAL SECTION")

            if available_slots <= 0:
                add_log_entry(thread_name, f"[{thread_name}] rejected: No slots available", "danger", "REJECTED")
                update_thread_state(thread_name, "REJECTED", "No slots available")
                return False, "Registration Failed: Sorry, all available slots for this event have already been booked."

            # 6. Insert new confirmed registration
            cursor.execute("""
                INSERT INTO registrations (user_id, event_id, registration_status)
                VALUES (?, ?, 'confirmed')
            """, (user_id, event_id))
            reg_id = cursor.lastrowid
            conn.commit()

            new_slot_number = confirmed_count + 1
            add_log_entry(thread_name, f"[{thread_name}] booked successfully (Slot {new_slot_number}/{event['max_slots']})", "success", "SUCCESS")
            update_thread_state(thread_name, "SUCCESS", f"Booked slot {new_slot_number}/{event['max_slots']}")

            # Log system activity
            log_activity(
                action="REGISTRATION_SUCCESS",
                details=f"User {user_name or user_id} registered for event '{event['name']}' (ID: {event_id}, Slot {new_slot_number})",
                user_id=user_id,
                user_name=user_name,
                ip_address=ip_address,
                conn=conn
            )

            return True, f"Registration Successful! You have confirmed slot {new_slot_number} for {event['name']}."

        except sqlite3.IntegrityError as ie:
            conn.rollback()
            add_log_entry(thread_name, f"[{thread_name}] database integrity error: {ie}", "danger", "REJECTED")
            update_thread_state(thread_name, "REJECTED", "Integrity constraint violation")
            return False, "Registration Failed: Constraint violation (duplicate booking prevented)."
        except Exception as e:
            conn.rollback()
            add_log_entry(thread_name, f"[{thread_name}] unhandled exception: {e}", "danger", "REJECTED")
            update_thread_state(thread_name, "REJECTED", str(e))
            return False, f"Registration Failed: Internal server error ({str(e)})."
        finally:
            conn.close()
            # 7. Release Mutex (Critical Section Ends)
            record_lock_state(False, None)
            add_log_entry(thread_name, f"[{thread_name}] released mutex", "info", "LOCK RELEASED")
            update_thread_state(thread_name, "COMPLETED", "Execution completed")


def book_event_unsynchronized(user_id, event_id, thread_name="Unsafe-Thread", barrier=None, sleep_delay=0.08, db_path=None):
    """
    ============================================================================
    UNSAFE EVENT REGISTRATION (WITHOUT MUTEX) - FOR CONCURRENCY LAB DEMO ONLY
    ============================================================================
    This function intentionally OMITS the mutex lock and introduces a slight
    time window (sleep) between checking availability and writing the registration.
    
    When multiple threads run simultaneously (synchronized by a barrier),
    they all observe the slot as 'available' before any thread commits,
    causing multiple threads to book the same single slot (overbooking/race condition).
    ============================================================================
    """
    active_db_path = resolve_db_path(db_path)

    update_thread_state(thread_name, "RUNNING", "Started without mutex protection")
    add_log_entry(thread_name, f"[{thread_name}] started (NO MUTEX ACQUIRED)", "warning", "RUNNING")

    # If barrier provided, wait so all concurrent test threads reach check simultaneously
    if barrier:
        update_thread_state(thread_name, "WAITING", "Waiting at test barrier")
        barrier.wait()

    conn = get_db_connection(active_db_path)
    cursor = conn.cursor()

    try:
        cursor.execute("SELECT id, name, max_slots, status FROM events WHERE id = ?", (event_id,))
        event = cursor.fetchone()

        if not event:
            update_thread_state(thread_name, "REJECTED", "Event not found")
            return False, "Event does not exist."

        # Read confirmed count
        cursor.execute("""
            SELECT COUNT(*) as confirmed_count 
            FROM registrations 
            WHERE event_id = ? AND registration_status = 'confirmed'
        """, (event_id,))
        confirmed_count = cursor.fetchone()["confirmed_count"]
        available_slots = event["max_slots"] - confirmed_count

        add_log_entry(thread_name, f"[{thread_name}] checked available slots: {available_slots} (RACE WINDOW OPEN)", "warning", "RUNNING")

        if available_slots <= 0:
            add_log_entry(thread_name, f"[{thread_name}] rejected: No slots available", "danger", "REJECTED")
            update_thread_state(thread_name, "REJECTED", "No slots available")
            return False, "Registration Failed: No slots available."

        # INTENTIONAL RACE CONDITION WINDOW:
        # Without a lock, thread sleeps briefly, allowing peer threads to also check and see available slots!
        time.sleep(sleep_delay)

        # Thread proceeds to insert based on stale availability data
        cursor.execute("""
            INSERT INTO registrations (user_id, event_id, registration_status)
            VALUES (?, ?, 'confirmed')
        """, (user_id, event_id))
        conn.commit()

        add_log_entry(thread_name, f"[{thread_name}] UNSAFE BOOKING COMMITTED! Confirmed registration without mutex.", "danger", "SUCCESS")
        update_thread_state(thread_name, "SUCCESS", "Unsafely booked slot")
        return True, "Registration succeeded (Unsafe race condition)."

    except sqlite3.IntegrityError:
        conn.rollback()
        add_log_entry(thread_name, f"[{thread_name}] duplicate prevented by DB index", "warning", "REJECTED")
        update_thread_state(thread_name, "REJECTED", "DB index prevented duplicate")
        return False, "Duplicate user registration prevented."
    except Exception as e:
        conn.rollback()
        add_log_entry(thread_name, f"[{thread_name}] error: {e}", "danger", "REJECTED")
        update_thread_state(thread_name, "REJECTED", str(e))
        return False, str(e)
    finally:
        conn.close()
        update_thread_state(thread_name, "COMPLETED", "Finished")


def cancel_event_registration(registration_id, user_id=None, is_admin=False, db_path=None):
    """
    Safely cancels a registration, automatically restoring the available slot.
    Protected by booking_lock to maintain synchronization consistency.
    """
    active_db_path = resolve_db_path(db_path)

    with booking_lock:
        conn = get_db_connection(active_db_path)
        cursor = conn.cursor()
        try:
            if is_admin:
                cursor.execute("""
                    SELECT r.id, r.user_id, r.event_id, r.registration_status, e.name as event_name, u.name as user_name
                    FROM registrations r
                    JOIN events e ON r.event_id = e.id
                    JOIN users u ON r.user_id = u.id
                    WHERE r.id = ?
                """, (registration_id,))
            else:
                cursor.execute("""
                    SELECT r.id, r.user_id, r.event_id, r.registration_status, e.name as event_name, u.name as user_name
                    FROM registrations r
                    JOIN events e ON r.event_id = e.id
                    JOIN users u ON r.user_id = u.id
                    WHERE r.id = ? AND r.user_id = ?
                """, (registration_id, user_id))

            reg = cursor.fetchone()
            if not reg:
                return False, "Registration record not found or access denied."

            if reg["registration_status"] == "cancelled":
                return False, "This registration is already cancelled."

            cursor.execute("""
                UPDATE registrations 
                SET registration_status = 'cancelled'
                WHERE id = ?
            """, (registration_id,))
            conn.commit()

            log_activity(
                action="REGISTRATION_CANCELLED",
                details=f"Registration #{registration_id} for '{reg['event_name']}' cancelled by {'Admin' if is_admin else reg['user_name']}",
                user_id=user_id or reg["user_id"],
                user_name="Admin" if is_admin else reg["user_name"],
                conn=conn
            )
            return True, f"Registration for '{reg['event_name']}' has been cancelled. The slot has been restored."
        except Exception as e:
            conn.rollback()
            return False, f"Cancellation failed: {str(e)}"
        finally:
            conn.close()
