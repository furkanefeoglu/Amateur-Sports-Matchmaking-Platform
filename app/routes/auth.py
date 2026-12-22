"""Log in, log out and password reset (owner: Furkan Efeoğlu; FR-01, FR-16, NFR-01, NFR-06).

Tables: users, password_reset_tokens, login_attempts. All SQL is raw and parameterized.
- 5 failed logins in a row from one IP address lock that account for 15 minutes for that IP address
  (login_attempts), so a stranger cannot lock the owner out. Unknown names are counted the same way
  and their password is checked against a dummy hash, so neither the message nor the response time
  shows whether an account exists.
- Suspended users (is_active = FALSE) cannot log in.
- Reset links are random tokens; only their SHA-256 hash is stored. A link expires after
  30 minutes and works once. Without a mail server, the link is shown on the page and logged only
  when SHOW_RESET_LINK=1 (local demo). A new password ends all older sessions (session_version).
"""
import hashlib
import secrets
from datetime import timedelta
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
LOCK_MINUTES = 15
# compared when the login name does not exist, so that answer takes as long as a wrong password
DUMMY_HASH = generate_password_hash("not-a-real-password")


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def safe_next(target):
    """Only allow redirects to a path on this site (blocks //evil.com, /\\evil.com, http://...)."""
    if not target or not target.startswith("/") or "\\" in target:
        return None
    parts = urlsplit(target)
    return target if not parts.scheme and not parts.netloc and not target.startswith("//") else None


def _client_ip():
    return (request.remote_addr or "unknown")[:45]


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(safe_next(request.args.get("next")) or url_for("users.my_profile"))
    if request.method == "POST":
        login_name = request.form.get("username", "").strip()[:100]
        password = request.form.get("password", "")
        user = query(
            """SELECT user_id, password_hash, is_active, session_version
               FROM users
               WHERE LOWER(username) = LOWER(%s) OR email = LOWER(%s)""", (login_name, login_name), one=True)
        key = f"user:{user['user_id']}" if user else f"name:{login_name.lower()}"
        ip = _client_ip()
        lock = query(
            """SELECT CEIL(EXTRACT(EPOCH FROM (locked_until - LOCALTIMESTAMP)) / 60) AS minutes_left
               FROM login_attempts
               WHERE account_key = %s AND ip_address = %s AND locked_until > LOCALTIMESTAMP""",
            (key, ip), one=True)
        if lock:
            flash(f"Too many failed attempts. Try again in {int(lock['minutes_left'])} minute(s).", "error")
            return render_template("auth/login.html", username=login_name)
        # always run one hash check, also for unknown names (same response time)
        password_ok = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password) and user is not None
        if password_ok and not user["is_active"]:
            flash("This account has been suspended by an administrator.", "error")
        elif password_ok:
            execute("DELETE FROM login_attempts WHERE account_key = %s AND ip_address = %s", (key, ip))
            session.clear()
            session["user_id"] = user["user_id"]
            session["sv"] = user["session_version"]
            flash("Welcome back!", "success")
            return redirect(safe_next(request.args.get("next")) or url_for("users.my_profile"))
        else:
            # count the failure for this account and IP address; the 5th one locks them for 15 minutes.
            # A failure more than 15 minutes after the previous one starts counting again.
            row = execute(
                """INSERT INTO login_attempts AS a (account_key, ip_address, failed_count, last_failed_at)
                   VALUES (%(key)s, %(ip)s, 1, LOCALTIMESTAMP)
                   ON CONFLICT (account_key, ip_address) DO UPDATE
                   SET failed_count = CASE
                           WHEN a.last_failed_at < LOCALTIMESTAMP - %(window)s THEN 1
                           WHEN a.failed_count + 1 >= %(max)s THEN 0
                           ELSE a.failed_count + 1 END,
                       locked_until = CASE
                           WHEN a.last_failed_at >= LOCALTIMESTAMP - %(window)s AND a.failed_count + 1 >= %(max)s
                           THEN LOCALTIMESTAMP + %(window)s ELSE a.locked_until END,
                       last_failed_at = LOCALTIMESTAMP
                   RETURNING locked_until > LOCALTIMESTAMP AS now_locked""",
                {"key": key, "ip": ip, "max": MAX_FAILED_LOGINS,
                 "window": timedelta(minutes=LOCK_MINUTES)}).fetchone()
            # forget old failures so the table stays small
            execute("""DELETE FROM login_attempts
                       WHERE last_failed_at < LOCALTIMESTAMP - INTERVAL '1 day'
                         AND (locked_until IS NULL OR locked_until < LOCALTIMESTAMP)""")
            if row["now_locked"]:
                flash(f"Too many failed attempts. Try again in {LOCK_MINUTES} minute(s).", "error")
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
            if current_app.config["SHOW_RESET_LINK"]:
                # local demo without a mail server: show the link instead of e-mailing it
                link = url_for("auth.reset_password", token=token, _external=True)
                current_app.logger.info("Password reset link for user %s: %s", user["user_id"], link)
                flash(f"Demo mode – reset link: {link}", "info")
            else:
                current_app.logger.info("Password reset link created for user %s", user["user_id"])
        # same answer whether or not the e-mail exists, so accounts cannot be discovered
        flash("If this e-mail is registered, a reset link valid for 30 minutes has been sent.", "success")
        return redirect(url_for("auth.login", next=request.args.get("next")))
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
                    # session_version + 1 logs out every session that was started with the old password
                    execute("""UPDATE users SET password_hash = %s, session_version = session_version + 1
                               WHERE user_id = %s""", (generate_password_hash(password), row["user_id"]))
                    execute("DELETE FROM login_attempts WHERE account_key = %s", (f"user:{row['user_id']}",))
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
