"""Users and their sport profiles (owner: Furkan Efeoğlu, tables users and user_sport_profiles).

CRUD with raw, parameterized SQL:
  Create  - /register              INSERT INTO users
  Read    - /users, /users/<id>     SELECT with search, filter, paging; LEFT JOIN profiles
  Update  - /users/<id>/edit        UPDATE users
"""
import re

import psycopg
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from ..db import execute, get_db, query

bp = Blueprint("users", __name__)
PAGE_SIZE = 20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/users")
def list_users():
    search = request.args.get("q", "").strip()
    city = request.args.get("city", "")
    page = max(request.args.get("page", 1, type=int), 1)
    params = {"q": f"%{search}%", "city": city, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = """WHERE (u.username ILIKE %(q)s OR u.full_name ILIKE %(q)s)
                 AND (%(city)s = '' OR u.city = %(city)s)"""
    total = query(f"SELECT COUNT(*) AS n FROM users u {where}", params, one=True)["n"]
    rows = query(
        f"""SELECT u.user_id, u.username, u.full_name, u.city, u.role, u.is_active,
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
    if user is None:
        abort(404)
    profiles = query(
        """SELECT s.name AS sport, p.skill_level, p.preferred_position, p.updated_at
           FROM user_sport_profiles p
           JOIN sports s ON s.sport_id = p.sport_id
           WHERE p.user_id = %s
           ORDER BY s.name""", (user_id,))
    rating = query(
        """SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg
           FROM player_reviews WHERE reviewed_id = %s AND NOT is_hidden""", (user_id,), one=True)
    return render_template("users/detail.html", user=user, profiles=profiles, rating=rating)


def _validate(form, new_user):
    errors = []
    if new_user:
        if not re.fullmatch(r"[A-Za-z0-9_.]{3,30}", form.get("username", "")):
            errors.append("Username must be 3–30 characters: letters, digits, '.' or '_'.")
        if not EMAIL_RE.match(form.get("email", "")) or len(form.get("email", "")) > 100:
            errors.append("Enter a valid email address.")
        if len(form.get("password", "")) < 8:
            errors.append("Password must be at least 8 characters.")
    if not form.get("full_name", "").strip():
        errors.append("Full name is required.")
    if not form.get("city", "").strip():
        errors.append("City is required.")
    return errors


@bp.route("/register", methods=["GET", "POST"])
def register():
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
                flash("Account created.", "success")
                return redirect(url_for("users.detail", user_id=new_id))
            except psycopg.errors.UniqueViolation:
                get_db().rollback()
                errors.append("This username or email is already registered.")
        for e in errors:
            flash(e, "error")
    return render_template("users/register.html", form=request.form)


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
def edit(user_id):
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
