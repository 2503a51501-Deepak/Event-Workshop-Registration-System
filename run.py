import sys
from app import create_app
from config import Config

def main():
    print("=" * 72)
    print("   EVENT AND WORKSHOP REGISTRATION SYSTEM")
    print("   Operating Systems & Concurrency Demonstration Lab Project")
    print("=" * 72)
    print(f" * Application Name   : {Config.APP_NAME}")
    print(f" * Database Storage   : {Config.DATABASE}")
    print(f" * Default Admin User : {Config.DEFAULT_ADMIN_EMAIL}")
    print(f" * Default Admin Pass : {Config.DEFAULT_ADMIN_PASSWORD}")
    print(" * Clean Database     : Zero sample events/users (only default admin)")
    print(" * Server URL         : http://127.0.0.1:5000")
    print("=" * 72)

    app = create_app()
    app.run(host="127.0.0.1", port=5000, debug=True, threaded=True)

if __name__ == "__main__":
    main()
