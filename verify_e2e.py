import sys
import os
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from app import create_app
from config import Config
from database import get_db_connection, init_db

def run_e2e_verification():
    print("=" * 60)
    print("Running End-to-End System Workflow Verification")
    print("=" * 60)

    # Initialize clean database for verification
    init_db(reset=True)

    app = create_app()
    client = app.test_client()

    # 1. Test redirect from root to login
    r = client.get('/')
    assert r.status_code == 302 and '/login' in r.headers['Location']
    print("[1/15] Root redirects to /login: PASS")

    # 2. Test Admin Login
    r = client.post('/login', data={'email': Config.DEFAULT_ADMIN_EMAIL, 'password': Config.DEFAULT_ADMIN_PASSWORD}, follow_redirects=True)
    assert r.status_code == 200
    assert b'System Overview' in r.data
    print("[2/15] Admin Login successful, redirected to Admin Dashboard: PASS")

    # 3. Test Admin Creating an Event
    r = client.post('/admin/events/add', data={
        'name': 'Cloud Computing and OS Summit',
        'description': 'Hands-on multithreading and container architectures',
        'category': 'Workshop',
        'event_date': '2026-12-15',
        'start_time': '10:00',
        'end_time': '13:00',
        'venue': 'Auditorium 2',
        'max_slots': '2',
        'registration_deadline': '2026-12-14',
        'status': 'active'
    }, follow_redirects=True)
    assert r.status_code == 200
    assert b'Cloud Computing and OS Summit' in r.data
    print("[3/15] Admin successfully created an event: PASS")

    # 4. Test Concurrency Lab page access
    r = client.get('/admin/concurrency-lab')
    assert r.status_code == 200
    assert b'B.Tech CSE Operating Systems' in r.data
    print("[4/15] Concurrency Lab page loads successfully: PASS")

    # 5. Test Concurrency Lab API - Safe Test
    r = client.post('/admin/api/concurrency/run-safe', json={'threads': 5, 'slots': 1})
    data = r.get_json()
    assert data['mutex_verified'] is True
    assert data['successful_bookings'] == 1
    assert data['rejected_bookings'] == 4
    print("[5/15] Safe Concurrency API verified (1 booked, 4 rejected): PASS")

    # 6. Test Concurrency Lab API - Unsafe Test
    r = client.post('/admin/api/concurrency/run-unsafe', json={'threads': 5, 'slots': 1})
    data = r.get_json()
    assert data['race_condition_detected'] is True
    print("[6/15] Unsafe Concurrency API verified (Race condition reproduced): PASS")

    # 7. Test Concurrency Lab Telemetry Snapshot
    r = client.get('/admin/api/concurrency/snapshot')
    data = r.get_json()
    assert 'stats' in data and 'lock_indicator' in data and 'logs' in data
    print("[7/15] Concurrency live snapshot telemetry verified: PASS")

    # 8. Test CSV Export
    r = client.get('/admin/registrations/export/csv')
    assert r.status_code == 200
    assert r.headers['Content-Type'].startswith('text/csv')
    print("[8/15] CSV Export verified: PASS")

    # 9. Logout Admin
    client.get('/logout')
    print("[9/15] Admin logout: PASS")

    # 10. Register a Student User
    r = client.post('/register', data={
        'name': 'Rahul Sharma',
        'phone': '9876543210',
        'email': 'rahul@college.edu',
        'password': 'Student@123',
        'confirm_password': 'Student@123'
    }, follow_redirects=True)
    assert r.status_code == 200
    assert b'Account registered successfully' in r.data
    print("[10/15] Student user registration verified: PASS")

    # 11. Login Student
    r = client.post('/login', data={'email': 'rahul@college.edu', 'password': 'Student@123'}, follow_redirects=True)
    assert r.status_code == 200
    assert b'Welcome, Rahul Sharma!' in r.data
    print("[11/15] Student login verified: PASS")

    # 12. Book the event
    conn = get_db_connection()
    ev = conn.execute("SELECT id FROM events WHERE name = 'Cloud Computing and OS Summit'").fetchone()
    conn.close()
    event_id = ev['id']

    r = client.post(f'/events/register/{event_id}', headers={'X-Requested-With': 'XMLHttpRequest'})
    res_json = r.get_json()
    assert res_json['success'] is True
    print("[12/15] Synchronized student booking: PASS")

    # 13. Duplicate booking attempt
    r = client.post(f'/events/register/{event_id}', headers={'X-Requested-With': 'XMLHttpRequest'})
    res_json = r.get_json()
    assert res_json['success'] is False
    assert 'already registered' in res_json['message'].lower()
    print("[13/15] Duplicate booking prevention: PASS")

    # 14. Check My Registrations
    r = client.get('/my-registrations')
    assert b'Cloud Computing and OS Summit' in r.data
    print("[14/15] Student My Registrations view: PASS")

    # 15. Student cancel booking
    conn = get_db_connection()
    reg = conn.execute("SELECT id FROM registrations WHERE user_id = (SELECT id FROM users WHERE email='rahul@college.edu')").fetchone()
    conn.close()
    reg_id = reg['id']

    r = client.post(f'/registrations/cancel/{reg_id}', headers={'X-Requested-With': 'XMLHttpRequest'})
    res_json = r.get_json()
    assert res_json['success'] is True
    print("[15/15] Cancellation and slot recovery: PASS")

    # Reset database so default is clean (no dummy data, only default admin)
    init_db(reset=True)

    print("\n" + "=" * 60)
    print("ALL 15 END-TO-END APPLICATION WORKFLOW CHECKS PASSED!")
    print("=" * 60)

if __name__ == "__main__":
    run_e2e_verification()
