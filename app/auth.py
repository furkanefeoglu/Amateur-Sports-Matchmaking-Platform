"""Login helpers shared by every blueprint.

- g.user is the logged-in user (a dict with user_id, username, full_name, role) or None.
- @login_required sends guests to the login page.
- @admin_required also rejects users who are not admins (HTTP 403).
"""
from functools import wraps
from urllib.parse import urlsplit

from flask import abort, flash, g, redirect, request, session, url_for

from .db import query


def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if request.endpoint == "static":
        return
    if user_id is not None:
        user = query(
            """SELECT user_id, username, full_name, city, role, is_active, session_version
               FROM users WHERE user_id = %s""",
            (user_id,), one=True)
        # deleted or suspended since logging in, or the password changed after this session started
        if user is None or not user["is_active"] or session.get("sv", 0) != user["session_version"]:
            # messages waiting to be shown (such as "Your password has been changed") are kept
            session.pop("user_id", None)
            session.pop("sv", None)
        else:
            g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            # after login a GET page opens again; a form (POST) cannot, so its own page opens instead
            target = request.full_path.rstrip("?") if request.method == "GET" else urlsplit(request.referrer or "").path
            return redirect(url_for("auth.login", next=target or None))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def init_app(app):
    app.before_request(load_logged_in_user)
