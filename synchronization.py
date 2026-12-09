import threading
import time
from datetime import datetime
from collections import deque

# ==============================================================================
# OS MUTEX AND CRITICAL SECTION SYNCHRONIZATION
# ==============================================================================
# The booking_lock is the primary mutex protecting the critical section where
# slot availability check, duplicate check, and slot allocation occur.
# Only ONE thread can execute inside this critical section at any given time.
# ==============================================================================
booking_lock = threading.Lock()

# Lock to protect the in-memory monitor telemetry state
_monitor_lock = threading.Lock()

# Thread execution logs buffer (stores up to 500 recent chronological entries)
_execution_logs = deque(maxlen=500)
_log_counter = 0

# Active/recent thread states dictionary
_thread_states = {}

# System concurrency statistics
_concurrency_stats = {
    "total_threads": 0,
    "active_threads": 0,
    "waiting_threads": 0,
    "completed_threads": 0,
    "successful_requests": 0,
    "rejected_requests": 0,
    "lock_acquired": False,
    "current_holder": None,
    "is_test_running": False,
    "test_mode": None # 'safe', 'unsafe', 'scenario'
}

def get_current_timestamp():
    """Returns formatted timestamp with milliseconds: HH:MM:SS.mmm"""
    now = datetime.now()
    return now.strftime("%H:%M:%S") + f".{now.microsecond // 1000:03d}"

def add_log_entry(thread_name, message, level="info", status=None):
    """
    Thread-safely adds an execution event to the live chronological log.
    Levels: 'info', 'success', 'warning', 'danger', 'lock'
    """
    global _log_counter
    timestamp = get_current_timestamp()
    with _monitor_lock:
        _log_counter += 1
        entry = {
            "id": _log_counter,
            "timestamp": timestamp,
            "thread_name": thread_name,
            "message": message,
            "level": level,
            "status": status
        }
        _execution_logs.append(entry)
    return entry

def update_thread_state(thread_name, status, details=None, role=None):
    """
    Updates the live thread execution status in the monitor.
    Statuses: CREATED, WAITING, RUNNING, LOCK ACQUIRED, CRITICAL SECTION,
              LOCK RELEASED, SUCCESS, REJECTED, COMPLETED
    """
    timestamp = get_current_timestamp()
    with _monitor_lock:
        if thread_name not in _thread_states:
            _thread_states[thread_name] = {
                "name": thread_name,
                "created_at": timestamp,
                "role": role or "User Request",
                "status": status,
                "history": [],
                "details": details or ""
            }
        _thread_states[thread_name]["status"] = status
        _thread_states[thread_name]["last_updated"] = timestamp
        if details:
            _thread_states[thread_name]["details"] = details
        _thread_states[thread_name]["history"].append({
            "status": status,
            "timestamp": timestamp,
            "details": details or ""
        })

        # Recalculate summary metrics
        active = 0
        waiting = 0
        completed = 0
        success = 0
        rejected = 0

        for t in _thread_states.values():
            st = t["status"]
            if st in ["WAITING"]:
                waiting += 1
            if st in ["RUNNING", "LOCK ACQUIRED", "CRITICAL SECTION"]:
                active += 1
            elif st in ["COMPLETED", "SUCCESS", "REJECTED"]:
                completed += 1
            
            if st == "SUCCESS" or any(h["status"] == "SUCCESS" for h in t["history"]):
                success += 1
            if st == "REJECTED" or any(h["status"] == "REJECTED" for h in t["history"]):
                rejected += 1

        _concurrency_stats["total_threads"] = len(_thread_states)
        _concurrency_stats["active_threads"] = active
        _concurrency_stats["waiting_threads"] = waiting
        _concurrency_stats["completed_threads"] = completed
        _concurrency_stats["successful_requests"] = success
        _concurrency_stats["rejected_requests"] = rejected

def record_lock_state(acquired, thread_name=None):
    """Updates whether the mutex is currently locked and by whom."""
    with _monitor_lock:
        _concurrency_stats["lock_acquired"] = acquired
        _concurrency_stats["current_holder"] = thread_name if acquired else None

def set_test_running(running, mode=None):
    """Marks whether an automated or manual concurrency test is executing."""
    with _monitor_lock:
        _concurrency_stats["is_test_running"] = running
        _concurrency_stats["test_mode"] = mode

def reset_concurrency_monitor():
    """Resets monitor state and logs for a clean new demonstration run."""
    global _log_counter
    with _monitor_lock:
        _execution_logs.clear()
        _thread_states.clear()
        _log_counter = 0
        _concurrency_stats["total_threads"] = 0
        _concurrency_stats["active_threads"] = 0
        _concurrency_stats["waiting_threads"] = 0
        _concurrency_stats["completed_threads"] = 0
        _concurrency_stats["successful_requests"] = 0
        _concurrency_stats["rejected_requests"] = 0
        _concurrency_stats["lock_acquired"] = False
        _concurrency_stats["current_holder"] = None
        _concurrency_stats["is_test_running"] = False
        _concurrency_stats["test_mode"] = None

def get_concurrency_snapshot(since_log_id=0):
    """
    Returns a thread-safe snapshot of the live monitor, metrics, lock status,
    and log entries since a given log ID (for efficient frontend polling).
    """
    with _monitor_lock:
        new_logs = [log for log in _execution_logs if log["id"] > since_log_id]
        snapshot = {
            "stats": dict(_concurrency_stats),
            "threads": list(_thread_states.values()),
            "logs": new_logs,
            "latest_log_id": _log_counter,
            "lock_indicator": {
                "is_locked": _concurrency_stats["lock_acquired"],
                "holder": _concurrency_stats["current_holder"],
                "waiting_count": _concurrency_stats["waiting_threads"]
            }
        }
        return snapshot
