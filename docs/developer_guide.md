# Developer guide – adding your pages (Milestone 3)

This guide shows how to add your own routes without touching anyone else's files.

## 1. Get the latest code

```
git checkout main
git pull
python scripts/setup_db.py      # rebuild the database with the latest sample data (needs DATABASE_URL,
                                # APP_DATABASE_URL and SECRET_KEY in .env, see README step 3)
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

## 7. Edge cases the TA asks about – check yours before opening the PR

At the TA meeting we were asked many "what happens if…" questions. Handle these in your routes (and test them):

**Matches (Ege)**
- Raising the capacity of a full match makes it `open`; lowering it below the number of joined players is refused.
- Two players joining the last spot at the same time: lock the match row (`SELECT … FOR UPDATE`) before counting.
- A player leaving a full match makes it `open` again; the organizer cannot leave, only cancel.
- Joining a cancelled, completed, past or full match is refused; joining twice is refused (PK).
- Skill level outside the match range or no profile for the sport → refused.
- Venue / time change after another player joined → refused; end time before start time → refused.
- Booking a venue at a time that overlaps another match → the EXCLUDE constraint error is shown as a message.
- Results only after the end time, only by the organizer, only until 48 hours after the end; scores ≥ 0.

**Teams (Abdullah)**
- Captain leaving without transferring captaincy → refused; last member leaving → team deleted.
- Transfer captaincy only to a current member; removing yourself as captain → refused.
- Same team name in the same sport with different case → refused.
- Proposing a team match against your own team or a team of another sport → refused.

**Requests and reviews (Baturalp)**
- A second pending request for the same team and player → refused (partial unique index).
- Inviting / accepting a user who is already a member → refused; accepting a withdrawn request → refused.
- Only the receiver can accept / reject, only the sender can withdraw.
- Reviewing yourself, reviewing someone who was not in the match, reviewing after 7 days, or twice → refused.
- Hidden reviews are not shown and not counted in averages.

**Venues and messages (Nurhan)**
- Deleting a sport or venue that is in use → refused with a clear message (FK RESTRICT).
- Negative or non-numeric price, blank name → refused.
- Posting on a board of a match / team you are not part of → refused; empty or > 2000-character message → refused.
- Direct message only to an organizer or captain, or as a reply; hidden messages are not shown.

**Everyone**
- Pages that change data need `@login_required` and an ownership check; guests and other users get 403 / redirect.
- Invalid IDs in the URL → 404, not a server error. Non-numeric form values → a message, not a crash.
- Every list is paginated (20 rows); search terms with `%` or `_` do not break the query.

Example test file: `tests/test_users_auth.py` (116 checks for Furkan's part; run `python tests/test_users_auth.py`).
Security tests for the whole site: `python tests/test_security.py` (see `docs/milestone4/security_fixes.md`).
It builds a separate `_test` database, so your own data is not changed. You can copy its helpers for your own tests.
