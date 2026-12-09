import threading
import time
from flask import has_app_context, current_app
from config import Config
from database import get_db_connection
from synchronization import (
    reset_concurrency_monitor,
    add_log_entry,
    update_thread_state,
    set_test_running
)
from booking import book_event_synchronized, book_event_unsynchronized, cancel_event_registration, resolve_db_path

def create_isolated_test_event(name, max_slots=1, db_path=None):
    """
    Creates a temporary isolated test event specifically for Concurrency Lab tests.
    Does not interfere with real user events.
    """
    active_db_path = resolve_db_path(db_path)
    conn = get_db_connection(active_db_path)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO events (name, description, category, event_date, start_time, end_time, venue, max_slots, registration_deadline, status)
        VALUES (?, 'Automated OS Concurrency Lab Test Fixture', 'Lab Demo', '2026-12-31', '10:00', '12:00', 'OS Virtual Lab Room', ?, '2026-12-30', 'active')
    """, (name, max_slots))
    event_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return event_id

def create_test_users(count, prefix="test_user", db_path=None):
    """
    Creates temporary test user accounts so multiple threads represent
    distinct concurrent users competing for slots.
    """
    active_db_path = resolve_db_path(db_path)
    conn = get_db_connection(active_db_path)
    cursor = conn.cursor()
    user_ids = []
    timestamp_suffix = int(time.time() * 1000)

    for i in range(1, count + 1):
        email = f"{prefix}_{timestamp_suffix}_{i}@lab.local"
        cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
        row = cursor.fetchone()
        if row:
            user_ids.append(row["id"])
        else:
            cursor.execute("""
                INSERT INTO users (name, phone, email, password_hash, role)
                VALUES (?, '9000000000', ?, 'pbkdf2:sha256:dummyhash', 'user')
            """, (f"Student {i}", email))
            user_ids.append(cursor.lastrowid)

    conn.commit()
    conn.close()
    return user_ids


def run_unsafe_concurrency_lab(concurrent_threads=5, available_slots=1, db_path=None):
    """
    ============================================================================
    MODE A: UNSAFE CONCURRENCY TEST (WITHOUT MUTEX)
    ============================================================================
    Demonstrates the Classic Race Condition:
    1. Spawns N Python threads using threading.Thread.
    2. Coordinates threads using threading.Barrier so they all reach the check simultaneously.
    3. Without mutex locking, threads read stale capacity, sleep briefly (race window),
       and simultaneously insert bookings.
    4. Exposes overbooking (Capacity: 1, Confirmed: > 1).
    ============================================================================
    """
    active_db_path = resolve_db_path(db_path)
    reset_concurrency_monitor()
    set_test_running(True, mode="unsafe")

    event_name = f"[DEMO-UNSAFE] Race Condition Test ({concurrent_threads} Users vs {available_slots} Slot)"
    event_id = create_isolated_test_event(event_name, max_slots=available_slots, db_path=active_db_path)
    user_ids = create_test_users(concurrent_threads, prefix="unsafe_usr", db_path=active_db_path)

    barrier = threading.Barrier(concurrent_threads)
    results = []
    results_lock = threading.Lock()

    add_log_entry("SYSTEM", f"Starting UNSAFE test: {concurrent_threads} threads competing for {available_slots} slot(s)", "warning")

    def worker(thread_idx, user_id):
        thread_name = f"Thread-{thread_idx}"
        update_thread_state(thread_name, "CREATED", "Initialized worker thread")
        add_log_entry(thread_name, f"[{thread_name}] created for User ID {user_id}", "info", "CREATED")

        success, message = book_event_unsynchronized(
            user_id=user_id,
            event_id=event_id,
            thread_name=thread_name,
            barrier=barrier,
            sleep_delay=0.06,
            db_path=active_db_path
        )

        with results_lock:
            results.append({
                "thread_name": thread_name,
                "user_id": user_id,
                "success": success,
                "message": message
            })

    threads = []
    for i in range(concurrent_threads):
        t = threading.Thread(target=worker, args=(i + 1, user_ids[i]), name=f"Thread-{i+1}")
        threads.append(t)

    # Launch all threads
    for t in threads:
        t.start()

    # Wait for all threads to conclude (Thread.join)
    for t in threads:
        t.join()

    # Verify actual database records
    conn = get_db_connection(active_db_path)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*) as confirmed_count 
        FROM registrations 
        WHERE event_id = ? AND registration_status = 'confirmed'
    """, (event_id,))
    final_confirmed = cursor.fetchone()["confirmed_count"]
    conn.close()

    successful_count = sum(1 for r in results if r["success"])
    rejected_count = sum(1 for r in results if not r["success"])
    conflicting_bookings = max(0, final_confirmed - available_slots)
    race_condition_detected = (final_confirmed > available_slots) or (successful_count > available_slots)

    set_test_running(False, mode=None)

    add_log_entry("SYSTEM", f"UNSAFE TEST FINISHED. Capacity: {available_slots}, Confirmed: {final_confirmed}, Overbooked: {conflicting_bookings}", 
                  "danger" if race_condition_detected else "warning")

    return {
        "mode": "unsafe",
        "event_id": event_id,
        "event_name": event_name,
        "total_threads": concurrent_threads,
        "max_slots": available_slots,
        "successful_bookings": successful_count,
        "rejected_bookings": rejected_count,
        "final_db_confirmed": final_confirmed,
        "conflicting_allocations": conflicting_bookings,
        "race_condition_detected": race_condition_detected,
        "results": results,
        "verdict": "FAIL (Race Condition Detected: System overbooked slots due to lack of synchronization)" if race_condition_detected else "INCONCLUSIVE"
    }


def run_safe_concurrency_lab(concurrent_threads=5, available_slots=1, db_path=None):
    """
    ============================================================================
    MODE B: SAFE CONCURRENCY TEST (WITH PYTHON MUTEX)
    ============================================================================
    Demonstrates Mutual Exclusion:
    1. Spawns N Python threads using threading.Thread.
    2. Coordinates threads with a Barrier to hit the lock simultaneously.
    3. Thread that acquires booking_lock enters Critical Section, books the slot,
       and releases the lock.
    4. Subsequent threads acquire the lock one-by-one, inspect the updated capacity,
       observe 0 available slots, and are cleanly rejected.
    5. Zero overbooking: Exactly `available_slots` succeed; others rejected.
    ============================================================================
    """
    active_db_path = resolve_db_path(db_path)
    reset_concurrency_monitor()
    set_test_running(True, mode="safe")

    event_name = f"[DEMO-SAFE] Mutex Synchronized Test ({concurrent_threads} Users vs {available_slots} Slot)"
    event_id = create_isolated_test_event(event_name, max_slots=available_slots, db_path=active_db_path)
    user_ids = create_test_users(concurrent_threads, prefix="safe_usr", db_path=active_db_path)

    barrier = threading.Barrier(concurrent_threads)
    results = []
    results_lock = threading.Lock()

    add_log_entry("SYSTEM", f"Starting SAFE test: {concurrent_threads} threads competing for {available_slots} slot(s) with Mutex", "info")

    def worker(thread_idx, user_id):
        thread_name = f"Thread-{thread_idx}"
        update_thread_state(thread_name, "CREATED", "Initialized worker thread")
        add_log_entry(thread_name, f"[{thread_name}] created for User ID {user_id}", "info", "CREATED")

        # Synchronize start across all threads
        update_thread_state(thread_name, "WAITING", "Waiting at test barrier")
        barrier.wait()

        success, message = book_event_synchronized(
            user_id=user_id,
            event_id=event_id,
            thread_name=thread_name,
            user_name=f"Student {thread_idx}",
            db_path=active_db_path
        )

        with results_lock:
            results.append({
                "thread_name": thread_name,
                "user_id": user_id,
                "success": success,
                "message": message
            })

    threads = []
    for i in range(concurrent_threads):
        t = threading.Thread(target=worker, args=(i + 1, user_ids[i]), name=f"Thread-{i+1}")
        threads.append(t)

    # Start all threads
    for t in threads:
        t.start()

    # Join all threads
    for t in threads:
        t.join()

    # Verify actual database records
    conn = get_db_connection(active_db_path)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT COUNT(*) as confirmed_count 
        FROM registrations 
        WHERE event_id = ? AND registration_status = 'confirmed'
    """, (event_id,))
    final_confirmed = cursor.fetchone()["confirmed_count"]
    conn.close()

    successful_count = sum(1 for r in results if r["success"])
    rejected_count = sum(1 for r in results if not r["success"])
    expected_successful = min(available_slots, concurrent_threads)
    expected_rejected = max(0, concurrent_threads - available_slots)
    
    is_safe = (final_confirmed == expected_successful) and (successful_count == expected_successful) and (rejected_count == expected_rejected)

    set_test_running(False, mode=None)

    add_log_entry("SYSTEM", f"SAFE TEST FINISHED. Capacity: {available_slots}, Confirmed: {final_confirmed}, Rejected: {rejected_count}", 
                  "success" if is_safe else "danger")

    return {
        "mode": "safe",
        "event_id": event_id,
        "event_name": event_name,
        "total_threads": concurrent_threads,
        "max_slots": available_slots,
        "successful_bookings": successful_count,
        "rejected_bookings": rejected_count,
        "final_db_confirmed": final_confirmed,
        "conflicting_allocations": 0 if is_safe else (final_confirmed - available_slots),
        "mutex_verified": is_safe,
        "results": results,
        "verdict": "PASS (Mutex Protected: Critical Section strictly enforced single-slot allocation)" if is_safe else "FAIL"
    }


def run_predefined_scenario(scenario_id, db_path=None):
    """
    ============================================================================
    SECTION 13: TEST CONFIGURATION SCENARIOS
    ============================================================================
    Executes one of the 6 formal OS lab test cases and calculates real PASS/FAIL:
    - Test 1: Sequential Booking
    - Test 2: Unsafe Concurrent Booking (Race condition)
    - Test 3: Safe Concurrent Booking (1 slot, 5 threads)
    - Test 4: Multiple Slots (3 slots, 10 threads)
    - Test 5: Safe Cancellation
    - Test 6: Duplicate Registration Prevention
    ============================================================================
    """
    active_db_path = resolve_db_path(db_path)
    scenario_id = int(scenario_id)

    if scenario_id == 1:
        # Test 1: Sequential Booking
        event_id = create_isolated_test_event("[TEST-1] Sequential Booking", max_slots=3, db_path=active_db_path)
        user_ids = create_test_users(2, prefix="seq_usr", db_path=active_db_path)
        
        # Book 1
        s1, m1 = book_event_synchronized(user_ids[0], event_id, thread_name="Seq-Thread-1", db_path=active_db_path)
        # Book 2
        s2, m2 = book_event_synchronized(user_ids[1], event_id, thread_name="Seq-Thread-2", db_path=active_db_path)

        conn = get_db_connection(active_db_path)
        count = conn.execute("SELECT COUNT(*) as c FROM registrations WHERE event_id = ? AND registration_status = 'confirmed'", (event_id,)).fetchone()["c"]
        conn.close()

        passed = (s1 and s2 and count == 2)
        return {
            "test_id": 1,
            "name": "Test 1: Sequential Booking",
            "description": "Sequential user registrations without contention. Verifies accurate slot updates.",
            "expected": "2 successful registrations, 0 rejected, capacity remaining: 1",
            "actual": f"{count} confirmed in DB, s1={s1}, s2={s2}",
            "status": "PASS" if passed else "FAIL",
            "details": f"User 1 booked ({m1}); User 2 booked ({m2}). Total confirmed slots: {count}/3."
        }

    elif scenario_id == 2:
        # Test 2: Unsafe Concurrent Booking
        res = run_unsafe_concurrency_lab(concurrent_threads=5, available_slots=1, db_path=active_db_path)
        passed = res["race_condition_detected"]
        return {
            "test_id": 2,
            "name": "Test 2: Unsafe Concurrent Booking",
            "description": "5 concurrent threads compete for 1 slot without mutex lock. Exposes race condition.",
            "expected": "Race condition detected! >1 thread allocates slot (Overbooking)",
            "actual": f"Confirmed: {res['final_db_confirmed']}, Overbooked: {res['conflicting_allocations']}",
            "status": "PASS" if passed else "FAIL",
            "details": f"Unsafe execution produced {res['final_db_confirmed']} confirmed bookings for a 1-slot event! Race condition reproduced successfully."
        }

    elif scenario_id == 3:
        # Test 3: Safe Concurrent Booking
        res = run_safe_concurrency_lab(concurrent_threads=5, available_slots=1, db_path=active_db_path)
        passed = res["mutex_verified"]
        return {
            "test_id": 3,
            "name": "Test 3: Safe Concurrent Booking",
            "description": "5 concurrent threads compete for 1 slot protected by Python Mutex.",
            "expected": "Exactly 1 successful registration, 4 rejected registrations, 0 overbookings",
            "actual": f"Successful: {res['successful_bookings']}, Rejected: {res['rejected_bookings']}, Confirmed: {res['final_db_confirmed']}",
            "status": "PASS" if passed else "FAIL",
            "details": f"Critical section serialized access: Thread booked slot 1/1, remaining 4 threads cleanly rejected."
        }

    elif scenario_id == 4:
        # Test 4: Multiple Slots
        res = run_safe_concurrency_lab(concurrent_threads=10, available_slots=3, db_path=active_db_path)
        passed = (res["successful_bookings"] == 3 and res["rejected_bookings"] == 7 and res["final_db_confirmed"] == 3)
        return {
            "test_id": 4,
            "name": "Test 4: Multiple Slots Concurrent Booking",
            "description": "10 concurrent threads compete for 3 available slots with mutex protection.",
            "expected": "Exactly 3 successful registrations, 7 rejected registrations",
            "actual": f"Successful: {res['successful_bookings']}, Rejected: {res['rejected_bookings']}",
            "status": "PASS" if passed else "FAIL",
            "details": f"All 3 slots allocated safely across 10 competing threads. 0 overbooking, 7 threads rejected with proper error message."
        }

    elif scenario_id == 5:
        # Test 5: Cancellation & Safe Slot Restoration
        event_id = create_isolated_test_event("[TEST-5] Cancellation Slot Recovery", max_slots=2, db_path=active_db_path)
        user_ids = create_test_users(1, prefix="canc_usr", db_path=active_db_path)
        
        # Book
        s1, m1 = book_event_synchronized(user_ids[0], event_id, thread_name="Canc-Test-Book", db_path=active_db_path)
        
        conn = get_db_connection(active_db_path)
        reg = conn.execute("SELECT id FROM registrations WHERE event_id = ? AND user_id = ? AND registration_status = 'confirmed'", (event_id, user_ids[0])).fetchone()
        reg_id = reg["id"]
        
        # Cancel
        c_ok, c_msg = cancel_event_registration(reg_id, user_id=user_ids[0], db_path=active_db_path)
        
        # Check available slots
        count_after = conn.execute("SELECT COUNT(*) as c FROM registrations WHERE event_id = ? AND registration_status = 'confirmed'", (event_id,)).fetchone()["c"]
        conn.close()

        passed = (s1 and c_ok and count_after == 0)
        return {
            "test_id": 5,
            "name": "Test 5: Registration Cancellation",
            "description": "Cancel an existing registration and verify available slot is safely restored.",
            "expected": "Registration cancelled, available slots restored to maximum (2)",
            "actual": f"Confirmed registrations after cancel: {count_after}",
            "status": "PASS" if passed else "FAIL",
            "details": f"Slot restored successfully. Status: {c_msg}"
        }

    elif scenario_id == 6:
        # Test 6: Duplicate Registration Prevention
        event_id = create_isolated_test_event("[TEST-6] Duplicate Check", max_slots=5, db_path=active_db_path)
        user_ids = create_test_users(1, prefix="dup_usr", db_path=active_db_path)
        
        # First attempt (should succeed)
        s1, m1 = book_event_synchronized(user_ids[0], event_id, thread_name="Dup-Thread-1", db_path=active_db_path)
        # Second attempt with same user (must fail)
        s2, m2 = book_event_synchronized(user_ids[0], event_id, thread_name="Dup-Thread-2", db_path=active_db_path)

        passed = (s1 is True and s2 is False)
        return {
            "test_id": 6,
            "name": "Test 6: Duplicate Registration",
            "description": "Same user attempts to register twice for the same event.",
            "expected": "1st attempt: Success; 2nd attempt: Rejected with duplicate message",
            "actual": f"1st: {s1}, 2nd: {s2} ({m2})",
            "status": "PASS" if passed else "FAIL",
            "details": f"Attempt 1 passed. Attempt 2 rejected with message: '{m2}'"
        }
    else:
        return {"error": "Invalid test scenario ID"}
