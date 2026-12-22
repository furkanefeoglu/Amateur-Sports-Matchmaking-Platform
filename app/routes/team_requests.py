"""Team requests: apply to a team, invite a player, accept / reject / withdraw (owner: Baturalp Taha Yılmaz).

Requirements: FR-13 (apply / invite), FR-14 (accept, reject, withdraw), NFR-03, NFR-07, NFR-09 (20 rows per page).
Tables: team_requests, teams, team_members, users, sports. Raw, parameterized SQL only.

Who may do what (checked here, the database cannot know who is logged in):
- a join request is sent by the player and answered by the team's current captain;
- an invitation is sent by the captain and answered by the invited player;
- only the receiver accepts or rejects, only the sender withdraws, and only while the request is pending.
"""
import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import login_required
from ..db import execute, get_db, query
from ..helpers import is_blank

bp = Blueprint("team_requests", __name__, url_prefix="/requests")
NAV = [{"label": "Requests", "endpoint": "team_requests.inbox", "show": "user", "order": 45}]
PAGE_SIZE = 20
MESSAGE_MAX = 300   # VARCHAR(300) in 10_team_requests.sql
INT_MAX = 2_147_483_647  # largest INTEGER / SERIAL value


def form_id(name):
    """A positive INTEGER from the form, or None (non-numeric or out of range values are not sent to the database)."""
    value = request.form.get(name, type=int)
    return value if value is not None and 1 <= value <= INT_MAX else None


def read_message():
    """Optional message: blank becomes NULL; returns (message, error)."""
    text = request.form.get("message", "").strip()
    if len(text) > MESSAGE_MAX:
        return None, f"The message can be at most {MESSAGE_MAX} characters."
    return None if is_blank(text) else text, None


def is_member(team_id, user_id):
    return query("SELECT 1 FROM team_members WHERE team_id = %s AND user_id = %s",
                 (team_id, user_id), one=True) is not None


def pending_between(team_id, user_id):
    return query("""SELECT request_type FROM team_requests
                    WHERE team_id = %s AND user_id = %s AND status = 'pending'""",
                 (team_id, user_id), one=True)


def back():
    return redirect(url_for("team_requests.inbox"))


# ---------- Read: inbox ----------

@bp.route("/")
@login_required
def inbox():
    return inbox_page(team_id=request.args.get("team_id", type=int), username=request.args.get("invite", ""))


def inbox_page(team_id=None, username="", invite_message="", apply_message=""):
    """The arguments fill in the two forms: from a link, or what the user typed when a form was refused."""
    uid = g.user["user_id"]
    # invitations I received and join requests I sent (idx_team_requests_user_pending)
    mine = query(
        """SELECT tr.request_id, tr.request_type, tr.message, tr.created_at,
                  t.team_id, t.name AS team, t.city, s.name AS sport, c.username AS captain,
                  c.is_active AS captain_active
           FROM team_requests tr
           JOIN teams t  ON t.team_id = tr.team_id
           JOIN sports s ON s.sport_id = t.sport_id
           JOIN users c  ON c.user_id = t.captain_id
           WHERE tr.user_id = %s AND tr.status = 'pending'
           ORDER BY tr.created_at DESC""", (uid,))
    # join requests to my teams and invitations my teams sent (uq_team_requests_one_pending)
    captain = query(
        """SELECT tr.request_id, tr.request_type, tr.message, tr.created_at,
                  t.team_id, t.name AS team, s.name AS sport, u.user_id, u.username, u.full_name, u.city, u.is_active,
                  (SELECT p.skill_level FROM user_sport_profiles p
                   WHERE p.user_id = u.user_id AND p.sport_id = t.sport_id) AS skill_level
           FROM team_requests tr
           JOIN teams t ON t.team_id = tr.team_id
           JOIN sports s ON s.sport_id = t.sport_id
           JOIN users u ON u.user_id = tr.user_id
           WHERE t.captain_id = %s AND tr.status = 'pending'
           ORDER BY t.name, tr.created_at""", (uid,))

    # history: answered and withdrawn requests where I am the player or the captain, 20 per page
    params = {"uid": uid}
    where = """FROM team_requests tr
               JOIN teams t ON t.team_id = tr.team_id
               JOIN sports s ON s.sport_id = t.sport_id
               JOIN users u ON u.user_id = tr.user_id
               WHERE tr.status <> 'pending' AND (tr.user_id = %(uid)s OR t.captain_id = %(uid)s)"""
    total = query(f"SELECT COUNT(*) AS n {where}", params, one=True)["n"]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    history = query(
        f"""SELECT tr.request_id, tr.request_type, tr.status, tr.created_at, tr.responded_at,
                   t.team_id, t.name AS team, s.name AS sport, u.username
            {where}
            ORDER BY tr.responded_at DESC, tr.request_id DESC
            LIMIT %(limit)s OFFSET %(offset)s""",
        {**params, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE})

    # forms: teams I can apply to (not a member, nothing pending) and teams I captain
    open_teams = query(
        """SELECT t.team_id, t.name, t.city, s.name AS sport
           FROM teams t JOIN sports s ON s.sport_id = t.sport_id
           JOIN users c ON c.user_id = t.captain_id AND c.is_active
           WHERE NOT EXISTS (SELECT 1 FROM team_members tm WHERE tm.team_id = t.team_id AND tm.user_id = %(uid)s)
             AND NOT EXISTS (SELECT 1 FROM team_requests tr
                             WHERE tr.team_id = t.team_id AND tr.user_id = %(uid)s AND tr.status = 'pending')
           ORDER BY s.name, t.name""", {"uid": uid})
    my_teams = query("""SELECT t.team_id, t.name, s.name AS sport FROM teams t JOIN sports s USING (sport_id)
                        WHERE t.captain_id = %s ORDER BY t.name""", (uid,))
    return render_template("team_requests/inbox.html", mine=mine, captain=captain, history=history,
                           page=page, pages=pages, total=total, open_teams=open_teams, my_teams=my_teams,
                           selected_team=team_id, invite_username=username,
                           invite_message=invite_message, apply_message=apply_message)


# ---------- Create: apply (player) and invite (captain) ----------

@bp.route("/apply", methods=["POST"])
@login_required
def apply():
    uid = g.user["user_id"]
    team_id = form_id("team_id")
    message, error = read_message()
    team = query("""SELECT t.team_id, t.name, u.is_active AS captain_active
                    FROM teams t JOIN users u ON u.user_id = t.captain_id
                    WHERE t.team_id = %s""", (team_id,), one=True) if team_id else None
    if error:
        flash(error, "error")
    elif team is None:
        flash("Choose a team from the list.", "error")
    elif is_member(team_id, uid):  # the captain is always a member, so this also covers the captain
        flash(f"You are already a member of {team['name']}.", "error")
    elif not team["captain_active"]:
        flash(f"{team['name']} cannot take new members now, because its captain's account is suspended.", "error")
    else:
        try:
            execute("""INSERT INTO team_requests (team_id, user_id, request_type, message)
                       VALUES (%s, %s, 'join', %s)""", (team_id, uid, message))
            get_db().commit()
            flash(f"Your request to join {team['name']} has been sent to the captain.", "success")
            return back()
        except psycopg.errors.UniqueViolation:  # uq_team_requests_one_pending
            get_db().rollback()
            flash(_pending_text(team_id, uid, team["name"]), "error")
        except psycopg.errors.ForeignKeyViolation:  # the team was deleted a moment ago
            get_db().rollback()
            flash("This team no longer exists.", "error")
    return inbox_page(team_id=team_id, apply_message=request.form.get("message", ""))


@bp.route("/invite", methods=["POST"])
@login_required
def invite():
    team_id = form_id("team_id")
    username = request.form.get("username", "").strip()
    message, error = read_message()
    team = query("SELECT team_id, name, captain_id FROM teams WHERE team_id = %s",
                 (team_id,), one=True) if team_id else None
    if team is None:
        flash("Choose one of your teams.", "error")
        return back()
    if team["captain_id"] != g.user["user_id"]:
        abort(403)  # only the captain invites
    player = query("SELECT user_id, username, is_active FROM users WHERE LOWER(username) = LOWER(%s)",
                   (username,), one=True) if username else None
    if error:
        flash(error, "error")
    elif player is None:
        flash("No player with this username.", "error")
    elif not player["is_active"]:
        flash(f"{player['username']}'s account is suspended.", "error")
    elif is_member(team_id, player["user_id"]):  # also covers inviting yourself
        flash(f"{player['username']} is already a member of {team['name']}.", "error")
    else:
        try:
            execute("""INSERT INTO team_requests (team_id, user_id, request_type, message)
                       VALUES (%s, %s, 'invite', %s)""", (team_id, player["user_id"], message))
            get_db().commit()
            flash(f"{player['username']} has been invited to {team['name']}.", "success")
            return back()
        except psycopg.errors.UniqueViolation:  # uq_team_requests_one_pending
            get_db().rollback()
            flash(_pending_text(team_id, player["user_id"], team["name"], player["username"]), "error")
        except psycopg.errors.ForeignKeyViolation:  # the team or the player's account was deleted a moment ago
            get_db().rollback()
            flash("This team or player no longer exists.", "error")
    return inbox_page(team_id=team_id, username=username, invite_message=request.form.get("message", ""))


def _pending_text(team_id, user_id, team_name, username=None):
    """The partial unique index allows one pending request per team and player, whichever side sent it."""
    existing = pending_between(team_id, user_id)
    who = username or "you"
    if existing and existing["request_type"] == "invite":
        return f"{team_name} has already invited {who}. That invitation is still waiting for an answer."
    return f"There is already a pending join request from {who} to {team_name}."


# ---------- Update: accept, reject (receiver) and withdraw (sender) ----------

def _load_for_update(request_id):
    """Lock the request row so two clicks (or the captain and the player) cannot answer it at the same time."""
    row = execute(
        """SELECT tr.request_id, tr.team_id, tr.user_id, tr.request_type, tr.status,
                  t.name AS team, t.captain_id, u.username, u.is_active,
                  (SELECT is_active FROM users WHERE user_id = t.captain_id) AS captain_active
           FROM team_requests tr
           JOIN teams t ON t.team_id = tr.team_id
           JOIN users u ON u.user_id = tr.user_id
           WHERE tr.request_id = %s
           FOR UPDATE OF tr""", (request_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def _receiver(req):
    return req["captain_id"] if req["request_type"] == "join" else req["user_id"]


def _sender(req):
    return req["user_id"] if req["request_type"] == "join" else req["captain_id"]


STATUS_TEXT = {"accepted": "already accepted", "rejected": "already rejected", "cancelled": "withdrawn"}


@bp.route("/<int:request_id>/accept", methods=["POST"])
@login_required
def accept(request_id):
    conn = get_db()
    with conn.transaction():
        req = _load_for_update(request_id)
        if _receiver(req) != g.user["user_id"]:
            abort(403)
        if req["status"] != "pending":
            flash(f"This request was {STATUS_TEXT[req['status']]}.", "error")
            return back()
        if not req["is_active"]:
            flash(f"{req['username']}'s account is suspended, so the request cannot be accepted.", "error")
            return back()
        if not req["captain_active"]:  # same rule as for applications
            flash(f"{req['team']} cannot take new members now, because its captain's account is suspended.", "error")
            return back()
        if is_member(req["team_id"], req["user_id"]):
            flash(f"{req['username']} is already a member of {req['team']}. You can reject this request.", "error")
            return back()
        # both statements succeed together or not at all (the transaction block rolls back on any error)
        execute("""UPDATE team_requests SET status = 'accepted', responded_at = CURRENT_TIMESTAMP
                   WHERE request_id = %s AND status = 'pending'""", (request_id,))
        execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (req["team_id"], req["user_id"]))
    conn.commit()
    if req["request_type"] == "join":
        flash(f"{req['username']} is now a member of {req['team']}.", "success")
    else:
        flash(f"You joined {req['team']}.", "success")
    return back()


def _close(request_id, new_status, allowed, done_text):
    """Reject or withdraw: only the allowed user, only while pending."""
    conn = get_db()
    with conn.transaction():
        req = _load_for_update(request_id)
        if allowed(req) != g.user["user_id"]:
            abort(403)
        if req["status"] != "pending":
            flash(f"This request was {STATUS_TEXT[req['status']]}.", "error")
            return back()
        execute("""UPDATE team_requests SET status = %s, responded_at = CURRENT_TIMESTAMP
                   WHERE request_id = %s AND status = 'pending'""", (new_status, request_id))
    conn.commit()
    flash(done_text.format(team=req["team"], user=req["username"]), "success")
    return back()


@bp.route("/<int:request_id>/reject", methods=["POST"])
@login_required
def reject(request_id):
    return _close(request_id, "rejected", _receiver, "Request rejected ({team}, {user}).")


@bp.route("/<int:request_id>/withdraw", methods=["POST"])
@login_required
def withdraw(request_id):
    return _close(request_id, "cancelled", _sender, "Request withdrawn ({team}, {user}).")
