import os
from flask import Flask, redirect, url_for, session, render_template
from config import Config
from database import close_db, init_db
from auth import auth_bp
from admin import admin_bp
from user import user_bp

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    # Ensure instance folder exists
    os.makedirs(app.instance_path, exist_ok=True)

    # Initialize database tables and ensure default admin exists
    with app.app_context():
        init_db()

    # Register database teardown
    app.teardown_appcontext(close_db)

    # Register blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(user_bp)

    @app.context_processor
    def inject_global_vars():
        return {
            "APP_NAME": Config.APP_NAME,
            "session_user_name": session.get("user_name"),
            "session_user_role": session.get("user_role"),
            "session_user_email": session.get("user_email")
        }

    @app.route("/")
    def index():
        if "user_id" in session:
            if session.get("user_role") == "admin":
                return redirect(url_for("admin.dashboard"))
            return redirect(url_for("user.dashboard"))
        return redirect(url_for("auth.login"))

    @app.errorhandler(404)
    def page_not_found(e):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def internal_server_error(e):
        return render_template("500.html"), 500

    return app

if __name__ == "__main__":
    app = create_app()
    app.run(host="127.0.0.1", port=5000, debug=True)
