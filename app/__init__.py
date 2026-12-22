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
from urllib.parse import urlsplit

from dotenv import load_dotenv
from flask import Flask, abort, g, request

# values that were published in this repository or are too easy to guess
WEAK_SECRET_KEYS = {"change-me", "dev-only-secret", "dev", "secret", "changeme"}

# sent with every response (browser-side protection, see docs/milestone4/security_fixes.md)
SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; "
                                "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def create_app(database_url=None):
    """database_url: the connection of the web application (run.py passes APP_DATABASE_URL);
    without it DATABASE_URL is used (tests and scripts)."""
    load_dotenv()
    app = Flask(__name__)
    secret = os.environ.get("SECRET_KEY", "").strip()
    if len(secret) < 16 or secret.lower() in WEAK_SECRET_KEYS:
        # a known key lets anyone sign a session cookie for any user
        raise RuntimeError(
            "SECRET_KEY is missing or too weak. Put a random value in .env, for example the output of:\n"
            "    python -c \"import secrets; print(secrets.token_hex(32))\"")
    app.config["SECRET_KEY"] = secret
    app.config["DATABASE_URL"] = database_url or os.environ.get("DATABASE_URL")
    # the session cookie is not sent with POST requests coming from other sites (CSRF protection)
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"
    # no mail server: the reset link is shown on the page only when this is switched on explicitly
    app.config["SHOW_RESET_LINK"] = os.environ.get("SHOW_RESET_LINK") == "1"
    if not app.config["DATABASE_URL"]:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    @app.before_request
    def same_origin_only():
        """CSRF protection: a state-changing request must come from a page of this site.
        Browsers send Origin (or at least Referer) with form posts; a different host is refused."""
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            source = request.headers.get("Origin") or request.headers.get("Referer")
            if source and (source == "null" or urlsplit(source).netloc != request.host):
                g.user = None  # runs before the login hook; the error page is shown as to a guest
                abort(403)

    @app.after_request
    def security_headers(response):
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    from . import auth, db, helpers
    db.init_app(app)
    auth.init_app(app)
    app.add_template_filter(helpers.money)

    @app.before_request
    def no_zero_bytes():
        """PostgreSQL text cannot contain a zero byte, and no browser form sends one."""
        values = [v for data in (request.args, request.form) for _, v in data.items(multi=True)]
        if any("\0" in value for value in values):
            abort(400)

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
