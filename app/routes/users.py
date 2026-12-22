"""Users, sport profiles and account management (owner: Furkan Efeoğlu).

Requirements: FR-01 (register), FR-02 (view / edit profile, delete account), FR-03 (sport profiles),
FR-16 (admin suspends / reactivates users), NFR-01, NFR-09 (20 rows per page).
Tables: users, user_sport_profiles, sports, teams, matches, player_reviews. Raw, parameterized SQL only.
"""
import re
from datetime import date

import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..auth import admin_required, login_required
from ..cities import CITIES
from ..db import execute, fold, get_db, query
from ..helpers import is_blank
from .auth import safe_next
from .matches import add_display_status

bp = Blueprint("users", __name__)
NAV = [
    {"label": "Players", "endpoint": "users.list_users", "show": "all", "order": 10},
    {"label": "Users (admin)", "endpoint": "users.admin_users", "show": "admin", "order": 80},
]
PAGE_SIZE = 20
# name@site.tld: no spaces, and a dot only between two other characters
EMAIL_RE = re.compile(r"[^@\s.]+(\.[^@\s.]+)*@[^@\s.]+(\.[^@\s.]+)+")
USERNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.]{2,29}")  # same rule as the CHECK in 01_users.sql
POSITION_MAX = 30
BIO_MAX = 500
MIN_AGE, MAX_AGE = 13, 100


def _like(text):
    """Escape % and _ so that a search term is matched as plain text by LIKE."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---------- Read: player list and profile ----------

@bp.route("/users")
def list_users():
    search = request.args.get("q", "").strip()
    city = request.args.get("city", "")
    page = min(max(request.args.get("page", 1, type=int), 1), 100000)  # a huge page number cannot overflow OFFSET
    params = {"q": _like(search), "city": city, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = f"""WHERE u.is_active
                 AND ({fold("u.username")} LIKE {fold("%(q)s")} OR {fold("u.full_name")} LIKE {fold("%(q)s")})
                 AND (%(city)s = '' OR u.city = %(city)s)"""
    total = query(f"SELECT COUNT(*) AS n FROM users u {where}", params, one=True)["n"]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(page, pages)  # a page number after the last one shows the last page
    params["offset"] = (page - 1) * PAGE_SIZE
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
    return render_template("users/list.html", users=rows, total=total, page=page, pages=pages,
                           search=search, city=city, cities=cities)


@bp.route("/users/<int:user_id>")
def detail(user_id):
    user = query(
        """SELECT user_id, username, email, full_name, city, birth_date, bio, role, is_active, created_at,
                  EXTRACT(YEAR FROM AGE(CURRENT_DATE, birth_date))::int AS age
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
    teams = query(
        """SELECT t.team_id, t.name, s.name AS sport, tm.position, (t.captain_id = tm.user_id) AS is_captain
           FROM team_members tm
           JOIN teams t ON t.team_id = tm.team_id
           JOIN sports s ON s.sport_id = t.sport_id
           WHERE tm.user_id = %s
           ORDER BY t.name""", (user_id,))
    # upcoming matches the player joined, then the latest played ones (completed, 5 each; total: all of them)
    upcoming = query(
        """SELECT m.match_id, m.title, m.start_time, m.end_time, m.status, v.name AS venue, mp.side,
                  COUNT(*) OVER () AS total
           FROM match_participants mp
           JOIN matches m ON m.match_id = mp.match_id
           JOIN venues v ON v.venue_id = m.venue_id
           WHERE mp.user_id = %s AND m.status IN ('open', 'full') AND m.end_time > LOCALTIMESTAMP
           ORDER BY m.start_time
           LIMIT 5""", (user_id,))
    recent = query(
        """SELECT m.match_id, m.title, m.start_time, v.name AS venue, mp.side, mp.status AS attendance,
                  r.home_score, r.away_score, COUNT(*) OVER () AS total
           FROM match_participants mp
           JOIN matches m ON m.match_id = mp.match_id
           JOIN venues v ON v.venue_id = m.venue_id
           LEFT JOIN match_results r ON r.match_id = m.match_id
           WHERE mp.user_id = %s AND m.status = 'completed'
           ORDER BY m.start_time DESC
           LIMIT 5""", (user_id,))
    reviews = query(
        """SELECT pr.rating, pr.comment, pr.created_at, u.user_id AS reviewer_id, u.username AS reviewer,
                  u.is_active AS reviewer_active,
                  m.match_id, m.title
           FROM player_reviews pr
           JOIN users u ON u.user_id = pr.reviewer_id
           JOIN matches m ON m.match_id = pr.match_id
           WHERE pr.reviewed_id = %s AND NOT pr.is_hidden
           ORDER BY pr.created_at DESC
           LIMIT 3""", (user_id,))
    return render_template("users/detail.html", user=user, profiles=profiles, rating=rating,
                           is_me=is_me, other_sports=other_sports, teams=teams,
                           upcoming=add_display_status(upcoming), recent=recent, reviews=reviews)


@bp.route("/profile")
@login_required
def my_profile():
    return redirect(url_for("users.detail", user_id=g.user["user_id"]))


# ---------- Create: register ----------

def _validate(form, new_user):
    """Server-side validation (NFR-02). Returns (clean values, list of errors)."""
    errors = []
    clean = {"full_name": form.get("full_name", "").strip(), "city": form.get("city", "").strip(),
             "bio": form.get("bio", "").replace("\r\n", "\n").strip() or None}
    if new_user:
        clean["username"] = form.get("username", "").strip()
        clean["email"] = form.get("email", "").strip().lower()
        if not USERNAME_RE.fullmatch(clean["username"]):
            errors.append("Username must be 3–30 characters (letters, digits, '.' or '_') "
                          "and start with a letter or digit.")
        if not EMAIL_RE.fullmatch(clean["email"]) or len(clean["email"]) > 100:
            errors.append("Enter a valid e-mail address.")
        if len(form.get("password", "")) < 8:
            errors.append("Password must be at least 8 characters.")
        clean["birth_date"] = None
        raw = form.get("birth_date", "").strip()
        if raw:
            try:
                born = date.fromisoformat(raw)
                today = date.today()
                age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
                if not MIN_AGE <= age <= MAX_AGE:
                    raise ValueError
                clean["birth_date"] = born
            except ValueError:
                errors.append(f"Birth date must be a real date; you must be {MIN_AGE}–{MAX_AGE} years old.")
    if is_blank(clean["full_name"]) or len(clean["full_name"]) > 100:
        errors.append("Full name is required (at most 100 characters).")
    if clean["city"] not in CITIES:
        errors.append("Choose your city from the list.")
    if clean["bio"] and len(clean["bio"]) > BIO_MAX:
        errors.append(f"Bio can be at most {BIO_MAX} characters.")
    return clean, errors


@bp.route("/register", methods=["GET", "POST"])
def register():
    wanted = safe_next(request.args.get("next"))  # the page that sent the visitor to the login page
    if g.user:
        return redirect(wanted or url_for("users.my_profile"))
    if request.method == "POST":
        f, errors = _validate(request.form, new_user=True)
        if not errors:
            try:
                new_id = execute(
                    """INSERT INTO users (username, email, password_hash, full_name, city, birth_date)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       RETURNING user_id""",
                    (f["username"], f["email"], generate_password_hash(request.form["password"]),
                     f["full_name"], f["city"], f["birth_date"])).fetchone()["user_id"]
                get_db().commit()
                session.clear()
                session["user_id"] = new_id
                flash("Account created. Add the sports you play " +
                      ("to your profile before you join a match." if wanted else "below."), "success")
                return redirect(wanted or url_for("users.detail", user_id=new_id))
            except psycopg.errors.UniqueViolation:  # UNIQUE email or LOWER(username) index
                get_db().rollback()
                errors.append("This username or e-mail is already registered.")
        for e in errors:
            flash(e, "error")
    return render_template("users/register.html", form=request.form, cities=CITIES)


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
        f, errors = _validate(request.form, new_user=False)
        if not errors:
            execute("UPDATE users SET full_name = %s, city = %s, bio = %s WHERE user_id = %s",
                    (f["full_name"], f["city"], f["bio"], user_id))
            get_db().commit()
            flash("Profile updated.", "success")
            return redirect(url_for("users.detail", user_id=user_id))
        for e in errors:
            flash(e, "error")
        user = {**user, **request.form}
    return render_template("users/edit.html", user=user, cities=CITIES)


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
    if sport_id is not None and not 1 <= sport_id <= 2_147_483_647:  # outside INTEGER: unknown sport, not a 500
        sport_id = None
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


def _upcoming_matches(user_id, sport_id):
    """Upcoming matches and proposals of this sport that the user has joined. Team matches count too:
    joining them needs the same sport profile and skill level."""
    return query(
        """SELECT m.match_id, m.title, m.min_skill, m.max_skill
           FROM match_participants mp
           JOIN matches m ON m.match_id = mp.match_id
           JOIN venues v  ON v.venue_id = m.venue_id
           WHERE mp.user_id = %s AND v.sport_id = %s
             AND m.start_time > NOW() AND m.status IN ('pending', 'open', 'full')""", (user_id, sport_id))


@bp.route("/profile/sports/<int:sport_id>", methods=["POST"])
@login_required
def update_sport(sport_id):
    skill, position, error = _read_profile_form()
    conflicts = [m for m in _upcoming_matches(g.user["user_id"], sport_id)
                 if skill is not None and not m["min_skill"] <= skill <= m["max_skill"]]
    if error:
        flash(error, "error")
    elif conflicts:
        m = conflicts[0]
        flash(f"You joined \"{m['title']}\" (level {m['min_skill']}–{m['max_skill']}). "
              "Leave that match (or cancel it, if you organize it) before moving your level outside its range.", "error")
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
    joined = _upcoming_matches(g.user["user_id"], sport_id)
    if joined:
        flash(f"You have {len(joined)} upcoming match(es) in this sport. Leave them (or cancel the ones you organize) before removing the sport.",
              "error")
    else:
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
    last_admin = g.user["role"] == "admin" and query(
        "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND is_active", one=True)["n"] <= 1
    if request.method == "POST":
        user = query("SELECT password_hash FROM users WHERE user_id = %s", (uid,), one=True)
        if captain_of or last_admin:
            pass  # the page itself explains why the account cannot be deleted yet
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
                # full upcoming matches the user joined get a free spot, so they become open again
                execute(
                    """UPDATE matches SET status = 'open'
                       WHERE status = 'full' AND start_time > NOW()
                         AND match_id IN (SELECT match_id FROM match_participants WHERE user_id = %s)""", (uid,))
                # profiles, tokens, memberships, participations, reviews and requests: ON DELETE CASCADE;
                # messages are kept with sender_id / recipient_id set to NULL (messages table, Nurhan Aliyev)
                execute("DELETE FROM users WHERE user_id = %s", (uid,))
            conn.commit()
            session.clear()
            flash(f"Your account has been deleted ({cancelled} upcoming match(es) cancelled).", "success")
            return redirect(url_for("main.index"))
    organized = query(
        """SELECT COUNT(*) AS n FROM matches
           WHERE organizer_id = %s AND start_time > NOW() AND status IN ('pending', 'open', 'full')""",
        (uid,), one=True)["n"]
    return render_template("users/delete.html", captain_of=captain_of, organized=organized, last_admin=last_admin)


# ---------- Admin: suspend / reactivate users (FR-16) ----------

@bp.route("/admin/users")
@admin_required
def admin_users():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    status = status if status in ("active", "suspended") else ""
    page = min(max(request.args.get("page", 1, type=int), 1), 100000)  # a huge page number cannot overflow OFFSET
    params = {"q": _like(search), "status": status, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = f"""WHERE ({fold("username")} LIKE {fold("%(q)s")} OR {fold("full_name")} LIKE {fold("%(q)s")}
                        OR {fold("email")} LIKE {fold("%(q)s")})
                 AND (%(status)s = '' OR (%(status)s = 'active') = is_active)"""
    total = query(f"SELECT COUNT(*) AS n FROM users {where}", params, one=True)["n"]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(page, pages)  # a page number after the last one shows the last page
    params["offset"] = (page - 1) * PAGE_SIZE
    rows = query(
        f"""SELECT user_id, username, full_name, email, city, role, is_active,
                   EXISTS (SELECT 1 FROM login_attempts a
                           WHERE a.account_key = 'user:' || users.user_id
                             AND a.locked_until > LOCALTIMESTAMP) AS is_locked,
                   created_at
            FROM users {where}
            ORDER BY is_active, username
            LIMIT %(limit)s OFFSET %(offset)s""", params)
    return render_template("users/admin.html", users=rows, total=total, page=page, pages=pages,
                           search=search, status=status)


@bp.route("/admin/users/<int:user_id>/status", methods=["POST"])
@admin_required
def set_status(user_id):
    value = request.form.get("active")
    target = query("SELECT username, role FROM users WHERE user_id = %s", (user_id,), one=True)
    if value not in ("0", "1"):
        flash("Invalid status.", "error")
    elif target is None:
        flash("User not found.", "error")
    elif user_id == g.user["user_id"] or target["role"] == "admin":
        flash("Admin accounts cannot be suspended.", "error")
    else:
        active = value == "1"
        execute("UPDATE users SET is_active = %s WHERE user_id = %s", (active, user_id))
        get_db().commit()
        flash(f"{target['username']} has been {'reactivated' if active else 'suspended'}.", "success")
    # back to the same search, filter and page
    return redirect(url_for("users.admin_users", q=request.form.get("q") or None,
                            status=request.form.get("status") or None,
                            page=request.form.get("page", type=int)))
