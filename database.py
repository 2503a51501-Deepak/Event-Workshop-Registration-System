import sqlite3
import os
from flask import g, has_app_context, current_app
from werkzeug.security import generate_password_hash
from config import Config

def get_current_db_path():
    if has_app_context() and "DATABASE" in current_app.config:
        return current_app.config["DATABASE"]
    return Config.DATABASE

def get_db_connection(db_path=None):
    """
    Creates a new independent SQLite connection.
    CRITICAL: Never share SQLite connections across threads!
    Each thread MUST call get_db_connection() to obtain its own connection.
    """
    if db_path is None:
        db_path = get_current_db_path()
    
    # Ensure directory exists
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    
    conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Enable WAL mode for concurrent readers & busy timeout
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def get_db():
    """Request-scoped connection stored in Flask g context."""
    if 'db' not in g:
        g.db = get_db_connection()
    return g.db

def close_db(e=None):
    """Closes request-scoped database connection."""
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db(reset=False, db_path=None):
    """
    Initializes database tables.
    Per requirement: By default no data should be present in the database,
    EXCEPT the default administrator account for system access.
    """
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    if reset:
        cursor.execute("DROP TABLE IF EXISTS activity_logs;")
        cursor.execute("DROP TABLE IF EXISTS registrations;")
        cursor.execute("DROP TABLE IF EXISTS events;")
        cursor.execute("DROP TABLE IF EXISTS users;")
        conn.commit()

    # 1. Users Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 2. Events Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            category TEXT NOT NULL DEFAULT 'Workshop',
            event_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            venue TEXT NOT NULL,
            max_slots INTEGER NOT NULL,
            image_url TEXT,
            registration_deadline TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 3. Registrations Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS registrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            registration_status TEXT NOT NULL DEFAULT 'confirmed',
            registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (event_id) REFERENCES events (id) ON DELETE CASCADE
        );
    """)

    # Partial unique index: prevents duplicate active registrations for the same user and event
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_active_user_event 
        ON registrations (user_id, event_id) 
        WHERE registration_status = 'confirmed';
    """)

    # 4. Activity Logs Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            user_name TEXT,
            action TEXT NOT NULL,
            details TEXT,
            ip_address TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # Ensure Default Administrator exists (and only default admin; no dummy events or dummy users)
    cursor.execute("SELECT id FROM users WHERE email = ?", (Config.DEFAULT_ADMIN_EMAIL,))
    admin = cursor.fetchone()
    if not admin:
        hashed_pw = generate_password_hash(Config.DEFAULT_ADMIN_PASSWORD)
        cursor.execute("""
            INSERT INTO users (name, phone, email, password_hash, role)
            VALUES (?, ?, ?, ?, 'admin');
        """, (Config.DEFAULT_ADMIN_NAME, Config.DEFAULT_ADMIN_PHONE, Config.DEFAULT_ADMIN_EMAIL, hashed_pw))
        
        cursor.execute("""
            INSERT INTO activity_logs (user_id, user_name, action, details)
            VALUES (1, 'System', 'SYSTEM_INIT', 'Initialized system with default administrator account.');
        """)

    conn.commit()
    conn.close()

def log_activity(action, details=None, user_id=None, user_name=None, ip_address=None, conn=None):
    """Utility to record activity logs."""
    close_after = False
    if conn is None:
        conn = get_db_connection()
        close_after = True
    try:
        conn.execute("""
            INSERT INTO activity_logs (user_id, user_name, action, details, ip_address)
            VALUES (?, ?, ?, ?, ?);
        """, (user_id, user_name, action, details, ip_address))
        conn.commit()
    except Exception as e:
        print(f"Error logging activity: {e}")
    finally:
        if close_after:
            conn.close()
