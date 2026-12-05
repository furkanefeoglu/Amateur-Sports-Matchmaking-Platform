# Developer guide – adding your pages (Milestone 3)

This guide shows how to add your own routes without touching anyone else's files.

## 1. Get the latest code

```
git checkout main
git pull
python scripts/setup_db.py      # rebuild the database with the latest sample data
git checkout -b m3/<your-name>-routes
```

Demo accounts (password for all: `password123`): **admin** (administrator), **demo** (regular player).
Every other sample user also uses `password123`.

## 2. Create your blueprint file

Create **one file** in `app/routes/`, e.g. `app/routes/teams.py`. It is registered automatically:
`app/__init__.py` registers every module in `app/routes` that defines `bp`. You do not need to edit
`app/__init__.py` or `base.html`.

```python
"""Teams (owner: Abdullah Eren Erentürk; FR-07, FR-08, FR-09, FR-19, FR-20)."""
import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import admin_required, login_required
from ..db import execute, get_db, load_query, query

bp = Blueprint("teams", __name__, url_prefix="/teams")

# menu links: show = "all" | "user" (logged in) | "guest" | "admin"; order decides the position
NAV = [{"label": "Teams", "endpoint": "teams.list_teams", "show": "all", "order": 30}]


@bp.route("/")
def list_teams():
    rows = query(
        """SELECT t.team_id, t.name, t.city, s.name AS sport
           FROM teams t JOIN sports s ON s.sport_id = t.sport_id
           WHERE (%(city)s = '' OR t.city = %(city)s)
           ORDER BY t.name
           LIMIT 20 OFFSET %(offset)s""",
        {"city": request.args.get("city", ""), "offset": 0})
    return render_template("teams/list.html", teams=rows)
```

Suggested menu order: Venues 20, Teams 30, Matches 40, Requests 45, Messages 50, admin pages 80+.

Templates go in your own folder, e.g. `app/templates/teams/list.html`, and start with:

```html
{% extends "base.html" %}
{% block title %}Teams{% endblock %}
{% block content %}
<h1>Teams</h1>
...
{% endblock %}
```

Ready-made CSS classes: `card`, `table`, `form.inline`, `form.stack`, `button`, `button.danger`,
`.button.secondary`, `.badge`, `.muted`, `.pager` (see `app/static/style.css`).

## 3. Database helpers (`app/db.py`)

| Helper | Use |
|---|---|
| `query(sql, params)` | SELECT, returns a list of dicts (`row["name"]`) |
| `query(sql, params, one=True)` | SELECT one row (or `None`) |
| `execute(sql, params)` | INSERT / UPDATE / DELETE; returns the cursor (`.fetchone()` after RETURNING, `.rowcount`) |
| `get_db().commit()` | save the changes (also done automatically at the end of a request without errors) |
| `get_db().rollback()` | after a caught database error |
| `load_query("q3_team_statistics.sql")` | read your complex query from `sql/queries` |

**Rules (graded):**
- Raw SQL only, no ORM. Always pass user input as parameters: `%s` or `%(name)s`.
  Never build SQL with f-strings or `+` from user input.
- Validate form input on the server (required fields, lengths, numbers in range) and show errors with
  `flash("message", "error")`.
- Catch constraint errors and show a clear message, e.g.

```python
try:
    execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (team_id, g.user["user_id"]))
    get_db().commit()
except psycopg.errors.UniqueViolation:
    get_db().rollback()
    flash("You are already a member of this team.", "error")
```

- Several statements that must succeed together go in one transaction:

```python
conn = get_db()
with conn.transaction():
    match = execute("SELECT capacity FROM matches WHERE match_id = %s FOR UPDATE", (match_id,)).fetchone()
    ...
conn.commit()
```

## 4. Logged-in user and permissions (`app/auth.py`)

- `g.user` is the logged-in user (`user_id`, `username`, `full_name`, `city`, `role`) or `None`.
- `@login_required` on a view sends guests to the login page.
- `@admin_required` allows only admins (others get HTTP 403).
- Ownership checks are yours, e.g. only the captain may edit a team:
  `if team["captain_id"] != g.user["user_id"]: abort(403)`.
- Forms that change data use `method="post"`.

## 5. Test and open a pull request

```
python run.py                      # http://127.0.0.1:5000
git add app/routes/teams.py app/templates/teams
git commit -m "Add team list, team page and create team routes"
git push -u origin m3/<your-name>-routes
```

Open a pull request on GitHub. Commit from your own account, in several small commits with clear messages.

## 6. What to send to Furkan for the report (by 9 December)

1. A table of your routes: route, HTTP method, view function, FR IDs, SQL operation, status.
2. Two or three screenshots of your pages with sample data, and one that shows a change in the database
   (for example the list before and after creating a row).
3. One or two sentences on what is not finished yet (remaining work for Milestone 4).
