import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    APP_NAME = "Event and Workshop Registration System"
    SECRET_KEY = os.environ.get("SECRET_KEY", "os-lab-concurrency-token-secret-key-2026")
    DATABASE = os.path.join(BASE_DIR, "instance", "database.db")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = 86400  # 24 hours
    
    # Default Administrator Credentials
    DEFAULT_ADMIN_NAME = "System Administrator"
    DEFAULT_ADMIN_EMAIL = "admin@eventhub.com"
    DEFAULT_ADMIN_PHONE = "9876543210"
    DEFAULT_ADMIN_PASSWORD = "Admin@12345"
