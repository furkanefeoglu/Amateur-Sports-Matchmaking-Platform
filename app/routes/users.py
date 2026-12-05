"""Users, sport profiles and account management (owner: Furkan Efeoğlu).

Requirements: FR-01 (register), FR-02 (view / edit profile, delete account), FR-03 (sport profiles),
FR-16 (admin suspends / reactivates users), NFR-01, NFR-09 (20 rows per page).
Tables: users, user_sport_profiles, sports, teams, matches, player_reviews. Raw, parameterized SQL only.
"""
import re

import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..auth import admin_required, login_required
from ..db import execute, get_db, query

bp = Blueprint("users", __name__)
NAV = [
    {"label": "Players", "endpoint": "users.list_users", "show": "all", "order": 10},
    {"label": "Users (admin)", "endpoint": "users.admin_users", "show": "admin", "order": 80},
]
PAGE_SIZE = 20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
POSITION_MAX = 30


# ---------- Read: player list and profile ----------

@bp.route("/users")
def list_users():
    search = request.args.get("q", "").strip()
    city = request.args.get("city", "")
    page = max(request.args.get("page", 1, type=int), 1)
    params = {"q": f"%{search}%", "city": city, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = """WHERE u.is_active
                 AND (u.username ILIKE %(q)s OR u.full_name ILIKE %(q)s)
                 AND (%(city)s = '' OR u.city = %(city)s)"""
    total = query(f"SELECT COUNT(*) AS n FROM users u {where}", params, one=True)["n"]
    rows = query(
        f"""SELECT u.user_id, u.username, u.full_name, u.city, u.role,
                   COUNT(p.sport_id) AS sport_count
            FROM users u
            LEFT JOIN user_sport_profiles p ON p.user_id = u.user_id
            {where}
            GROUP BY u.user_id
            ORDER BY u.username
            LIMIT %(limit)s OFFSET %(offset)s""", params)
    cities = [r["city"] for r in query("SELECT DISTINCT city FROM users ORDER BY city")]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    return render_template("users/list.html", users=rows, total=total, page=page, pages=pages,
                           search=search, city=city, cities=cities)


@bp.route("/users/<int:user_id>")
def detail(user_id):
    user = query(
        """SELECT user_id, username, email, full_name, city, birth_date, bio, role, is_active, created_at
           FROM users WHERE user_id = %s""", (user_id,), one=True)
    if user is None or (not user["is_active"] and not _is_admin()):
        abort(404)
    profiles = query(
        """SELECT s.sport_id, s.name AS sport, p.skill_level, p.preferred_position, p.updated_at
           FROM user_sport_profiles p
           JOIN sports s ON s.sport_id = p.sport_id
           WHERE p.user_id = %s
           ORDER BY s.name""", (user_id,))
    rating = query(
        """SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg
           FROM player_reviews WHERE reviewed_id = %s AND NOT is_hidden""", (user_id,), one=True)
    is_me = g.user is not None and g.user["user_id"] == user_id
    other_sports = []
    if is_me:
        other_sports = query(
            """SELECT sport_id, name FROM sports
               WHERE sport_id NOT IN (SELECT sport_id FROM user_sport_profiles WHERE user_id = %s)
               ORDER BY name""", (user_id,))
    return render_template("users/detail.html", user=user, profiles=profiles, rating=rating,
                           is_me=is_me, other_sports=other_sports)


@bp.route("/profile")
@login_required
def my_profile():
    return redirect(url_for("users.detail", user_id=g.user["user_id"]))


# ---------- Create: register ----------

def _validate(form, new_user):
    errors = []
    if new_user:
        if not re.fullmatch(r"[A-Za-z0-9_.]{3,30}", form.get("username", "")):
            errors.append("Username must be 3–30 characters: letters, digits, '.' or '_'.")
        if not EMAIL_RE.match(form.get("email", "")) or len(form.get("email", "")) > 100:
            errors.append("Enter a valid email address.")
        if len(form.get("password", "")) < 8:
            errors.append("Password must be at least 8 characters.")
    if not form.get("full_name", "").strip() or len(form.get("full_name", "")) > 100:
        errors.append("Full name is required (at most 100 characters).")
    if not form.get("city", "").strip() or len(form.get("city", "")) > 50:
        errors.append("City is required (at most 50 characters).")
    return errors


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("users.my_profile"))
    if request.method == "POST":
        f = request.form
        errors = _validate(f, new_user=True)
        if not errors:
            try:
                new_id = execute(
                    """INSERT INTO users (username, email, password_hash, full_name, city, birth_date)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       RETURNING user_id""",
                    (f["username"], f["email"].lower(), generate_password_hash(f["password"]),
                     f["full_name"].strip(), f["city"].strip(), f.get("birth_date") or None)).fetchone()["user_id"]
                get_db().commit()
                session.clear()
                session["user_id"] = new_id
                flash("Account created. Add the sports you play below.", "success")
                return redirect(url_for("users.detail", user_id=new_id))
            except psycopg.errors.UniqueViolation:
                get_db().rollback()
                errors.append("This username or email is already registered.")
        for e in errors:
            flash(e, "error")
    return render_template("users/register.html", form=request.form)


# ---------- Update: edit own profile ----------

def _is_admin():
    return g.user is not None and g.user["role"] == "admin"


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
def edit(user_id):
    if g.user["user_id"] != user_id and not _is_admin():
        abort(403)
    user = query("SELECT user_id, username, full_name, city, bio FROM users WHERE user_id = %s",
                 (user_id,), one=True)
    if user is None:
        abort(404)
    if request.method == "POST":
        errors = _validate(request.form, new_user=False)
        if not errors:
            execute("UPDATE users SET full_name = %s, city = %s, bio = %s WHERE user_id = %s",
                    (request.form["full_name"].strip(), request.form["city"].strip(),
                     request.form.get("bio", "").strip() or None, user_id))
            get_db().commit()
            flash("Profile updated.", "success")
            return redirect(url_for("users.detail", user_id=user_id))
        for e in errors:
            flash(e, "error")
        user = {**user, **request.form}
    return render_template("users/edit.html", user=user)


# ---------- Sport profiles: create, update, delete (FR-03) ----------

def _read_profile_form():
    skill = request.form.get("skill_level", type=int)
    position = request.form.get("preferred_position", "").strip() or None
    if skill is None or not 1 <= skill <= 5:
        return None, None, "Skill level must be between 1 and 5."
    if position and len(position) > POSITION_MAX:
        return None, None, f"Position can be at most {POSITION_MAX} characters."
    return skill, position, None


@bp.route("/profile/sports", methods=["POST"])
@login_required
def add_sport():
    skill, position, error = _read_profile_form()
    sport_id = request.form.get("sport_id", type=int)
    if error or sport_id is None:
        flash(error or "Choose a sport.", "error")
    else:
        try:
            execute(
                """INSERT INTO user_sport_profiles (user_id, sport_id, skill_level, preferred_position)
                   VALUES (%s, %s, %s, %s)""", (g.user["user_id"], sport_id, skill, position))
            get_db().commit()
            flash("Sport added to your profile.", "success")
        except psycopg.errors.UniqueViolation:  # composite PK (user_id, sport_id)
            get_db().rollback()
            flash("This sport is already in your profile.", "error")
        except psycopg.errors.ForeignKeyViolation:
            get_db().rollback()
            flash("Unknown sport.", "error")
    return redirect(url_for("users.my_profile"))


@bp.route("/profile/sports/<int:sport_id>", methods=["POST"])
@login_required
def update_sport(sport_id):
    skill, position, error = _read_profile_form()
    if error:
        flash(error, "error")
    else:
        cur = execute(
            """UPDATE user_sport_profiles
               SET skill_level = %s, preferred_position = %s, updated_at = CURRENT_TIMESTAMP
               WHERE user_id = %s AND sport_id = %s""", (skill, position, g.user["user_id"], sport_id))
        get_db().commit()
        flash("Sport profile updated." if cur.rowcount else "Sport profile not found.",
              "success" if cur.rowcount else "error")
    return redirect(url_for("users.my_profile"))


@bp.route("/profile/sports/<int:sport_id>/delete", methods=["POST"])
@login_required
def delete_sport(sport_id):
    execute("DELETE FROM user_sport_profiles WHERE user_id = %s AND sport_id = %s",
            (g.user["user_id"], sport_id))
    get_db().commit()
    flash("Sport removed from your profile.", "success")
    return redirect(url_for("users.my_profile"))


# ---------- Delete account (FR-02) ----------

@bp.route("/profile/delete", methods=["GET", "POST"])
@login_required
def delete_account():
    uid = g.user["user_id"]
    captain_of = query("SELECT team_id, name FROM teams WHERE captain_id = %s ORDER BY name", (uid,))
    if request.method == "POST":
        user = query("SELECT password_hash FROM users WHERE user_id = %s", (uid,), one=True)
        if captain_of:
            pass  # the page itself explains that captaincy must be transferred first
        elif not check_password_hash(user["password_hash"], request.form.get("password", "")):
            flash("Wrong password.", "error")
        else:
            conn = get_db()
            with conn.transaction():
                # upcoming matches this user organizes are cancelled; past ones keep organizer_id = NULL
                cancelled = execute(
                    """UPDATE matches SET status = 'cancelled'
                       WHERE organizer_id = %s AND start_time > NOW()
                         AND status IN ('pending', 'open', 'full')""", (uid,)).rowcount
                # profiles, tokens, memberships, participations, reviews, requests and messages: ON DELETE CASCADE
                execute("DELETE FROM users WHERE user_id = %s", (uid,))
            conn.commit()
            session.clear()
            flash(f"Your account has been deleted ({cancelled} upcoming match(es) cancelled).", "success")
            return redirect(url_for("main.index"))
    organized = query(
        """SELECT COUNT(*) AS n FROM matches
           WHERE organizer_id = %s AND start_time > NOW() AND status IN ('pending', 'open', 'full')""",
        (uid,), one=True)["n"]
    return render_template("users/delete.html", captain_of=captain_of, organized=organized)


# ---------- Admin: suspend / reactivate users (FR-16) ----------

@bp.route("/admin/users")
@admin_required
def admin_users():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    page = max(request.args.get("page", 1, type=int), 1)
    params = {"q": f"%{search}%", "status": status, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = """WHERE (username ILIKE %(q)s OR full_name ILIKE %(q)s OR email ILIKE %(q)s)
                 AND (%(status)s = '' OR (%(status)s = 'active') = is_active)"""
    total = query(f"SELECT COUNT(*) AS n FROM users {where}", params, one=True)["n"]
    rows = query(
        f"""SELECT user_id, username, full_name, email, city, role, is_active, failed_login_count,
                   locked_until > NOW() AS is_locked, created_at
            FROM users {where}
            ORDER BY is_active, username
            LIMIT %(limit)s OFFSET %(offset)s""", params)
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    return render_template("users/admin.html", users=rows, total=total, page=page, pages=pages,
                           search=search, status=status)


@bp.route("/admin/users/<int:user_id>/status", methods=["POST"])
@admin_required
def set_status(user_id):
    if user_id == g.user["user_id"]:
        flash("You cannot suspend your own account.", "error")
    else:
        active = request.form.get("active") == "1"
        row = execute("UPDATE users SET is_active = %s WHERE user_id = %s AND role <> 'admin' RETURNING username",
                      (active, user_id)).fetchone()
        get_db().commit()
        if row:
            flash(f"{row['username']} has been {'reactivated' if active else 'suspended'}.", "success")
        else:
            flash("Admin accounts cannot be suspended here.", "error")
    return redirect(request.referrer or url_for("users.admin_users"))
