"""Log in, log out and password reset (owner: Furkan Efeoğlu; FR-01, FR-16, NFR-01, NFR-06).

Tables: users, password_reset_tokens. All SQL is raw and parameterized.
- 5 failed logins in a row lock the account for 15 minutes.
- Suspended users (is_active = FALSE) cannot log in.
- Reset links are random tokens; only their SHA-256 hash is stored. A link expires after
  30 minutes and works once. Without a mail server, the link is shown on screen in debug mode
  and written to the server log.
"""
import hashlib
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import execute, get_db, query

bp = Blueprint("auth", __name__)
NAV = [
    {"label": "Log in", "endpoint": "auth.login", "show": "guest", "order": 90},
    {"label": "Register", "endpoint": "users.register", "show": "guest", "order": 91},
]
MAX_FAILED_LOGINS = 5


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _safe_next(target):
    """Only allow redirects to a path on this site (blocks //evil.com, /\\evil.com, http://...)."""
    if not target or not target.startswith("/") or "\\" in target:
        return None
    parts = urlsplit(target)
    return target if not parts.scheme and not parts.netloc and not target.startswith("//") else None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("users.my_profile"))
    if request.method == "POST":
        login_name = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = query(
            """SELECT user_id, password_hash, is_active, locked_until,
                      locked_until > NOW() AS is_locked,
                      CEIL(EXTRACT(EPOCH FROM (locked_until - NOW())) / 60) AS minutes_left
               FROM users
               WHERE LOWER(username) = LOWER(%s) OR email = LOWER(%s)""", (login_name, login_name), one=True)
        if user and user["is_locked"]:
            flash(f"Too many failed attempts. Try again in {int(user['minutes_left'])} minute(s).", "error")
        elif user and check_password_hash(user["password_hash"], password):
            if not user["is_active"]:
                flash("This account has been suspended by an administrator.", "error")
            else:
                execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE user_id = %s",
                        (user["user_id"],))
                session.clear()
                session["user_id"] = user["user_id"]
                flash("Welcome back!", "success")
                return redirect(_safe_next(request.args.get("next")) or url_for("users.my_profile"))
        else:
            if user:
                # count the failure; the 5th one locks the account for 15 minutes and resets the counter
                row = execute(
                    """UPDATE users
                       SET failed_login_count = CASE WHEN failed_login_count + 1 >= %(max)s
                                                     THEN 0 ELSE failed_login_count + 1 END,
                           locked_until = CASE WHEN failed_login_count + 1 >= %(max)s
                                               THEN NOW() + INTERVAL '15 minutes' ELSE locked_until END
                       WHERE user_id = %(id)s
                       RETURNING locked_until > NOW() AS now_locked""",
                    {"max": MAX_FAILED_LOGINS, "id": user["user_id"]}).fetchone()
                if row["now_locked"]:
                    flash("Too many failed attempts. The account is locked for 15 minutes.", "error")
                    return render_template("auth/login.html", username=login_name)
            flash("Wrong username or password.", "error")
        return render_template("auth/login.html", username=login_name)
    return render_template("auth/login.html", username="")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("main.index"))


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = query(
            """SELECT u.user_id,
                      EXISTS (SELECT 1 FROM password_reset_tokens t
                              WHERE t.user_id = u.user_id AND t.created_at > NOW() - INTERVAL '1 minute') AS too_soon
               FROM users u WHERE u.email = %s AND u.is_active""", (email,), one=True)
        if user and not user["too_soon"]:  # at most one link per minute, so the table cannot be flooded
            token = secrets.token_urlsafe(32)
            # a new link replaces older unused ones
            execute("DELETE FROM password_reset_tokens WHERE user_id = %s AND used_at IS NULL", (user["user_id"],))
            execute(
                """INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
                   VALUES (%s, %s, NOW() + INTERVAL '30 minutes')""",
                (user["user_id"], _hash_token(token)))
            link = url_for("auth.reset_password", token=token, _external=True)
            current_app.logger.info("Password reset link for %s: %s", email, link)
            if current_app.debug:  # no mail server in development: show the link instead of e-mailing it
                flash(f"Development mode – reset link: {link}", "info")
        # same answer whether or not the e-mail exists, so accounts cannot be discovered
        flash("If this e-mail is registered, a reset link valid for 30 minutes has been sent.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html")


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    token_hash = _hash_token(token)
    valid = query(
        """SELECT token_id FROM password_reset_tokens
           WHERE token_hash = %s AND used_at IS NULL AND expires_at > NOW()""", (token_hash,), one=True)
    if valid is None:
        flash("This reset link is invalid, expired or already used.", "error")
        return redirect(url_for("auth.forgot_password"))
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
        elif password != request.form.get("confirm", ""):
            flash("The passwords do not match.", "error")
        else:
            conn = get_db()
            with conn.transaction():  # lock the token so two requests cannot use it twice
                row = execute(
                    """SELECT token_id, user_id FROM password_reset_tokens
                       WHERE token_hash = %s AND used_at IS NULL AND expires_at > NOW()
                       FOR UPDATE""", (token_hash,)).fetchone()
                if row:
                    execute("""UPDATE users SET password_hash = %s, failed_login_count = 0, locked_until = NULL
                               WHERE user_id = %s""", (generate_password_hash(password), row["user_id"]))
                    execute("UPDATE password_reset_tokens SET used_at = NOW() WHERE token_id = %s",
                            (row["token_id"],))
                    # any other unused link of this user stops working too
                    execute("DELETE FROM password_reset_tokens WHERE user_id = %s AND used_at IS NULL",
                            (row["user_id"],))
            conn.commit()
            if row:
                flash("Your password has been changed. You can log in now.", "success")
                return redirect(url_for("auth.login"))
            flash("This reset link is invalid, expired or already used.", "error")
            return redirect(url_for("auth.forgot_password"))
    return render_template("auth/reset_password.html", token=token)
