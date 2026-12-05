"""Flask application factory.

Every module in app/routes that defines a blueprint called `bp` is registered automatically,
so a new page module only needs its own file (see docs/developer_guide.md).
A module can also define NAV, a list of menu links:
    NAV = [{"label": "Teams", "endpoint": "teams.list_teams", "show": "all", "order": 30}]
where show is "all", "guest" (logged out), "user" (logged in) or "admin".
"""
import importlib
import os
import pkgutil

from dotenv import load_dotenv
from flask import Flask, g


def create_app():
    load_dotenv()
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-secret")
    app.config["DATABASE_URL"] = os.environ.get("DATABASE_URL")
    # the session cookie is not sent with POST requests coming from other sites (CSRF protection)
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    if not app.config["DATABASE_URL"]:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    from . import auth, db
    db.init_app(app)
    auth.init_app(app)

    from . import routes
    nav = []
    for info in sorted(pkgutil.iter_modules(routes.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{routes.__name__}.{info.name}")
        if hasattr(module, "bp"):
            app.register_blueprint(module.bp)
            nav.extend(getattr(module, "NAV", []))
    nav.sort(key=lambda item: item.get("order", 50))

    @app.context_processor
    def menu():
        def visible(item):
            show = item.get("show", "all")
            if show == "guest":
                return g.user is None
            if show == "user":
                return g.user is not None
            if show == "admin":
                return g.user is not None and g.user["role"] == "admin"
            return True
        return {"nav_items": [item for item in nav if visible(item)]}

    return app
