"""
app/__init__.py — Flask application factory.
"""
import os
from flask import Flask, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from config import config

# ---------------------------------------------------------------------------
# Flask extensions (initialised without app here; bound in create_app)
# ---------------------------------------------------------------------------
db = SQLAlchemy()
login_manager = LoginManager()


def create_app():
    app = Flask(__name__)
    app.config.from_object(config)

    # -----------------------------------------------------------------------
    # Initialise extensions
    # -----------------------------------------------------------------------
    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "admin.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"

    # -----------------------------------------------------------------------
    # Register blueprints & sockets
    # -----------------------------------------------------------------------
    from app.routes import api_bp, admin_bp, professor_bp
    from app.voice_socket import register_voice_routes

    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(professor_bp)
    
    # Register WebSocket handler
    register_voice_routes(app)

    # Serve assets (e.g. background videos) from app/assets/
    @app.route("/assets/<path:filename>")
    def assets_file(filename: str):
        """Static helper so templates can load files from app/assets/."""
        assets_dir = os.path.join(app.root_path, "assets")
        return send_from_directory(assets_dir, filename)

    # -----------------------------------------------------------------------
    # Custom Jinja2 functions
    # -----------------------------------------------------------------------
    @app.template_global()
    def has_attr(obj, attr):
        """Check if an object has an attribute (for Jinja2 templates)."""
        import builtins
        return builtins.hasattr(obj, attr)

    return app
