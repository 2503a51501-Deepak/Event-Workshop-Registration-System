# Event and Workshop Registration System
### Operating Systems & Computer Networks Concurrency & Synchronization Demonstration Laboratory Project (2nd-Year B.Tech CSE)

---

## 1. Project Overview

The **Event and Workshop Registration System** is a complete, production-grade web application built in Python and Flask designed to demonstrate core Operating Systems synchronization principles. The system models a real-world scenario where high-demand workshops with limited capacity experience simultaneous booking attempts by hundreds of students.

Without proper concurrency controls, concurrent requests produce **race conditions**, stale reads, and **overbooking**. This project implements and demonstrates **Mutual Exclusion (Mutex)** using Python's native `threading.Lock()` to protect the critical section where slot availability is evaluated and allocated.

The application includes:
- **Role-Based Portals**: Dedicated **Administrator Dashboard** and **Student/User Dashboard**.
- **Modern Corporate UI**: SaaS dashboard styling with clean white background, precision blue accents, compact fixed left sidebar, Lucide icons, responsive tables, real-time toasts, and confirmation dialogs.
- **Operating Systems Concurrency Lab**: An interactive laboratory demonstration suite with live thread monitors, a visual animated mutex indicator, execution log terminal, and an automated OS test scenario runner (Tests 1 to 6).
- **Clean Database**: By default, no sample data exists in the database—only the primary default administrator account is initialized.

---

## 2. Technology Stack

- **Backend**: Python 3.12, Flask 3.1, Werkzeug 3.1
- **Concurrency & Multithreading**:
  - `threading.Lock()` (Mutual Exclusion Primitive)
  - `threading.Thread()` (Concurrent thread generation)
  - `threading.Barrier()` (Simultaneous thread coordination)
  - `time` module (Simulated processing windows)
- **Database**:
  - SQLite 3 (Persistent storage with WAL Mode)
  - Independent database connections per thread (`check_same_thread=False`)
  - Unique partial indexes and foreign key integrity
- **Frontend**:
  - HTML5 & CSS3 (Custom CSS variables, cards, progress bars, terminal styling)
  - Vanilla JavaScript (ES6+ async/await, DOM updates, real-time telemetry polling)
  - Lucide Icons (CDN + vector rendering)
  - Chart.js (Capacity ratios and event registration distributions)

---

## 3. Architecture & Synchronization Flow

When a user requests a registration slot, the application executes inside a strictly protected critical section:

```
Multiple User Requests (Concurrent Web Clients / HTTP Threads)
                         │
                         ▼
             Python Worker Threads (threading.Thread)
                         │
                         ▼
             booking_lock.acquire() (Python Mutex Lock)
      ┌──────────────────┴──────────────────┐
      │                                     │
[Thread 1: Lock Acquired]          [Threads 2-N: Blocked / Waiting]
      │                                     │
      ▼                                     ▼
CRITICAL SECTION:                           │
1. Open thread-isolated DB connection       │
2. Query event status & max capacity        │
3. Check user duplicate registration        │
4. Compute available slots = Max - Confirmed│
5. If available <= 0: REJECT                │
6. If available > 0: INSERT Confirmed       │
7. Commit DB transaction                    │
      │                                     │
      ▼                                     │
booking_lock.release() (Release Mutex)      │
      │                                     │
      └─────────────────────────────────────┘
                         │
                         ▼
            Next Thread Acquires Lock
            (Reads updated slot count: 0)
                         │
                         ▼
              Cleanly Rejected (No Overbooking)
```

---

## 4. Default Administrator Credentials

As required, the database initializes with zero dummy events or sample users, providing only the required default administrator account:

| Attribute | Credential |
|---|---|
| **Portal** | Administrator Dashboard |
| **Email Address** | `admin@eventhub.com` |
| **Password** | `Admin@12345` |
| **Role** | `admin` |
| **Access URL** | `http://127.0.0.1:5000/login` |

> **Password Change**: Administrators can change this default password at any time via **Settings -> Security & Password Change** in the Admin sidebar.

---

## 5. Installation & Setup Instructions

### Prerequisites
- Python 3.10, 3.11, or 3.12 installed
- `pip` package manager

### Step 1: Open the Project Directory
```powershell
cd "C:\Users\SAI SHIVA REDDY\.gemini\antigravity\scratch\event-workshop-registration-system"
```

### Step 2: Install Dependencies
```powershell
pip install -r requirements.txt
```

### Step 3: Start the Application
Run the startup script:
```powershell
python run.py
```
Or run directly via Flask:
```powershell
python app.py
```

### Step 4: Open in Browser
Navigate to:
```
http://127.0.0.1:5000
```
- Sign in with `admin@eventhub.com` / `Admin@12345` for the Administrator portal.
- Or click **Create an Account** to register as a student.

---

## 6. Concurrency Lab & OS Demonstration Guide

The **Concurrency Lab** is located in the Admin Sidebar under **OS Laboratory -> Concurrency Lab** (`/admin/concurrency-lab`).

### A. How to Demonstrate the Race Condition (Mode A: Unsafe Booking)
1. In the Admin Dashboard, go to **Concurrency Lab**.
2. Locate the **MODE A: Unsafe Booking (Without Mutex)** card.
3. Configure:
   - **Concurrent Threads**: `5`
   - **Available Slots**: `1`
4. Click **RUN UNSAFE CONCURRENCY TEST**.
5. **Observation**:
   - The system coordinates 5 Python threads using `threading.Barrier`.
   - Without `booking_lock`, each thread reads `available_slots = 1` before any other thread has committed.
   - An intentional 60ms time window allows all threads to enter the booking logic before the database update.
   - **Result**: Multiple threads falsely succeed, overbooking the isolated event (Confirmed registrations: 2 to 5 for a 1-slot event).
   - The result panel flags **FAIL (Race Condition Detected)** and the chronological terminal log displays conflicting thread writes.

### B. How to Demonstrate Mutual Exclusion (Mode B: Safe Booking)
1. Locate the **MODE B: Safe Booking (With Mutex)** card.
2. Configure:
   - **Concurrent Threads**: `5`
   - **Available Slots**: `1`
3. Click **RUN SAFE CONCURRENCY TEST**.
4. **Observation**:
   - 5 threads hit the barrier simultaneously and compete for the mutex.
   - Exactly **1 thread** acquires `booking_lock`, enters the Critical Section, verifies slot availability, commits the registration, and releases the lock.
   - The remaining 4 threads acquire the lock sequentially, read `available_slots = 0`, and are cleanly rejected with:
     `"Registration Failed: Sorry, all available slots for this event have already been booked."`
   - **Result**: Exactly 1 booking succeeds; 4 are rejected; Confirmed = 1; Overbooked = 0.
   - The result panel marks **PASS (Mutex Protected)**.

### C. Live Thread Monitor & Chronological Log
- **Mutex Indicator**:
  - **Green**: Lock Available (free)
  - **Red**: Lock Acquired (held by active thread)
  - **Yellow**: Threads waiting in queue
- **State Transitions**: CREATED $\rightarrow$ WAITING $\rightarrow$ RUNNING $\rightarrow$ LOCK ACQUIRED $\rightarrow$ CRITICAL SECTION $\rightarrow$ LOCK RELEASED $\rightarrow$ SUCCESS/REJECTED $\rightarrow$ COMPLETED.
- **Log Controls**: Live terminal box with microsecond timestamps, auto-scroll toggle, "Clear Logs", and "Export Logs".

---

## 7. OS Lab Test Suite (Section 13)

Under the Concurrency Lab page, the automated test table verifies 6 core operating system scenarios with real computed assertions:

| Test ID | Scenario | Expected Behavior | Assertion Result |
|---|---|---|---|
| **Test 1** | **Sequential Booking** | 2 users register sequentially for 3 slots; Capacity remaining: 1 | **PASS** |
| **Test 2** | **Unsafe Concurrent Booking** | 5 threads compete for 1 slot without mutex; Overbooking detected | **PASS** (Race condition proved) |
| **Test 3** | **Safe Concurrent Booking** | 5 threads compete for 1 slot with mutex; Exactly 1 succeeds, 4 rejected | **PASS** |
| **Test 4** | **Multiple Slots Allocation** | 10 threads compete for 3 slots with mutex; Exactly 3 succeed, 7 rejected | **PASS** |
| **Test 5** | **Safe Cancellation** | User cancels booking; Slot restored to event availability count | **PASS** |
| **Test 6** | **Duplicate Registration** | Same user attempts to register twice; 2nd attempt rejected | **PASS** |

> Run all 6 tests sequentially by clicking **Run Complete OS Lab Suite (Tests 1-6)** on the Concurrency Lab page.

---

## 8. Running Automated Unit & Concurrency Tests

To run the complete automated test suite via command line:
```powershell
python -m pytest tests -v
```

All 6 test modules will execute and report passing status:
```
tests/test_auth.py::test_default_admin_account_exists PASSED
tests/test_auth.py::test_user_registration_and_login PASSED
tests/test_booking.py::test_booking_workflow PASSED
tests/test_concurrency.py::test_safe_concurrency_mutex PASSED
tests/test_concurrency.py::test_unsafe_concurrency_race_condition PASSED
tests/test_concurrency.py::test_predefined_scenarios PASSED
============================== 6 passed ==============================
```

To run the end-to-end workflow verification script:
```powershell
python verify_e2e.py
```

---

## 9. Important Python Source Files for Viva Voce

During your college laboratory viva examination, refer to these source files:

1. **`booking.py`**:
   - Contains `book_event_synchronized()` with the `with booking_lock:` critical section.
   - Contains `book_event_unsynchronized()` demonstrating how omitting the mutex creates the race window.
   - Contains `cancel_event_registration()` demonstrating safe slot restoration.
2. **`synchronization.py`**:
   - Contains the global mutex `booking_lock = threading.Lock()`.
   - Thread telemetry structures, state transition loggers, and snapshot generators.
3. **`concurrency_lab.py`**:
   - Contains `run_unsafe_concurrency_lab()` and `run_safe_concurrency_lab()`.
   - Demonstrates the use of `threading.Thread` and `threading.Barrier`.
   - Contains the implementation of the 6 OS test scenarios.
4. **`database.py`**:
   - Thread-safe SQLite connection factory (`check_same_thread=False`, WAL journal mode, busy timeouts).
   - Database schema and default administrator seeding.

---

## 10. Viva Voce Questions & Answers

**Q1: What is a Critical Section in this project?**  
*Answer*: The critical section is the sequence of instructions that queries current event registrations, checks remaining capacity against maximum slots, verifies duplicate bookings, and commits the new registration record. Because this sequence relies on shared mutable state (the slot count), it must execute atomically.

**Q2: What happens if two threads execute this critical section without a Mutex?**  
*Answer*: If Thread A reads 1 available slot and pauses (simulated by `time.sleep()`), Thread B also reads 1 available slot. Both threads assume a slot is available and both execute `INSERT INTO registrations`. As a result, 2 users are booked for an event that only had 1 remaining seat (overbooking/race condition).

**Q3: How does `threading.Lock()` prevent this?**  
*Answer*: `threading.Lock()` provides mutual exclusion. When Thread A enters `with booking_lock:`, Thread B is blocked at `acquire()` until Thread A finishes its database transaction and releases the lock. When Thread B finally enters, it queries the database and sees that available slots = 0, properly rejecting the request.

**Q4: Why can't SQLite connections be shared across threads?**  
*Answer*: SQLite connections are not thread-safe by default. Sharing a single connection object across concurrent threads causes internal state corruption, cursor errors, and database locks. In this application, every thread calls `get_db_connection()` to obtain its own dedicated connection, with WAL mode enabled to allow concurrent readers.
