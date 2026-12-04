"""Flask application factory."""
import os

from dotenv import load_dotenv
from flask import Flask


def create_app():
    load_dotenv()
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-secret")
    app.config["DATABASE_URL"] = os.environ.get("DATABASE_URL")
    if not app.config["DATABASE_URL"]:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    from . import db
    db.init_app(app)

    from .routes import main, users, reports
    app.register_blueprint(main.bp)
    app.register_blueprint(users.bp)
    app.register_blueprint(reports.bp)
    return app
