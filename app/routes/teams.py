"""Teams, membership, captaincy and team matches (owner: Abdullah Eren Erentürk).

Requirements: FR-07 (create), FR-08 (edit / remove / leave / delete), FR-09 (browse and statistics),
FR-19 (transfer captaincy), FR-20 (propose / accept / reject a team match), NFR-03, NFR-08, NFR-09.
Tables: teams, team_members, matches, match_participants, match_results, player_reviews, sports, venues.
Raw, parameterized SQL only.
"""
from datetime import datetime, timedelta

import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import login_required
from ..cities import CITIES
from ..db import execute, fold, get_db, load_query, query
from ..helpers import is_blank
from .matches import (ANSWER_HOURS_BEFORE_START, MAX_CAPACITY, MAX_MATCH_HOURS, MAX_YEARS_AHEAD, MatchError,
                      add_display_status, available, eligible, release_expired_proposals, too_far_ahead)

bp = Blueprint("teams", __name__, url_prefix="/teams")
NAV = [
    {"label": "Teams", "endpoint": "teams.list_teams", "show": "all", "order": 30},
    {"label": "Team statistics (Q-03)", "endpoint": "teams.statistics", "show": "all", "order": 62},
]
PAGE_SIZE = 20
NAME_MAX = 80
DESC_MAX = 2000
POSITION_MAX = 30
TITLE_MAX = 120
INT_MAX = 2_147_483_647

TEAM_STATS_SQL = """
WITH member_counts AS (
    SELECT team_id, COUNT(*) AS member_count
    FROM team_members
    GROUP BY team_id
),
match_stats AS (
    SELECT t.team_id,
           COUNT(*) AS matches_played,
           COALESCE(SUM(CASE
               WHEN (m.home_team_id = t.team_id AND mr.home_score > mr.away_score)
                 OR (m.away_team_id = t.team_id AND mr.away_score > mr.home_score)
               THEN 1 ELSE 0 END), 0) AS wins,
           COALESCE(SUM(CASE
               WHEN mr.home_score = mr.away_score THEN 1 ELSE 0 END), 0) AS draws,
           COALESCE(SUM(CASE
               WHEN (m.home_team_id = t.team_id AND mr.home_score < mr.away_score)
                 OR (m.away_team_id = t.team_id AND mr.away_score < mr.home_score)
               THEN 1 ELSE 0 END), 0) AS losses,
           COALESCE(SUM(CASE
               WHEN m.home_team_id = t.team_id THEN mr.home_score
               WHEN m.away_team_id = t.team_id THEN mr.away_score
               ELSE 0 END), 0) AS goals_scored,
           COALESCE(SUM(CASE
               WHEN m.home_team_id = t.team_id THEN mr.away_score
               WHEN m.away_team_id = t.team_id THEN mr.home_score
               ELSE 0 END), 0) AS goals_conceded
    FROM teams t
    JOIN matches m ON m.status = 'completed'
                  AND t.team_id IN (m.home_team_id, m.away_team_id)
    JOIN match_results mr ON mr.match_id = m.match_id
    WHERE t.team_id = %(team_id)s
    GROUP BY t.team_id
)
SELECT t.team_id,
       COALESCE(mc.member_count, 0) AS member_count,
       COALESCE(ms.matches_played, 0) AS matches_played,
       COALESCE(ms.wins, 0) AS wins,
       COALESCE(ms.draws, 0) AS draws,
       COALESCE(ms.losses, 0) AS losses,
       COALESCE(ms.goals_scored, 0) AS goals_scored,
       COALESCE(ms.goals_conceded, 0) AS goals_conceded,
       ROUND((
           SELECT AVG(r.rating)
           FROM player_reviews r
           WHERE NOT r.is_hidden
             AND r.reviewed_id IN (
                 SELECT tm_sub.user_id FROM team_members tm_sub
                 WHERE tm_sub.team_id = t.team_id
             )
       ), 2) AS avg_member_rating
FROM teams t
LEFT JOIN member_counts mc ON mc.team_id = t.team_id
LEFT JOIN match_stats ms ON ms.team_id = t.team_id
WHERE t.team_id = %(team_id)s
"""


def form_id(name, source=None):
    data = source if source is not None else request.form
    value = data.get(name, type=int)
    return value if value is not None and 1 <= value <= INT_MAX else None


def arg_id(name):
    return form_id(name, request.args)


def blank(name, max_len):
    # browsers send a line break as two characters (CRLF); count it as one, like the form does
    text = request.form.get(name, "").replace("\r\n", "\n").strip()
    if is_blank(text):
        return None
    return text[:max_len]


def is_member(team_id, user_id):
    return query("SELECT 1 FROM team_members WHERE team_id = %s AND user_id = %s",
                 (team_id, user_id), one=True) is not None


def load_team(team_id):
    team = query(
        """SELECT t.team_id, t.sport_id, t.captain_id, t.name, t.city, t.description, t.created_at,
                  s.name AS sport, s.players_per_side, s.is_team_sport,
                  c.username AS captain_username, c.is_active AS captain_active, c.full_name AS captain_name
           FROM teams t
           JOIN sports s ON s.sport_id = t.sport_id
           JOIN users c ON c.user_id = t.captain_id
           WHERE t.team_id = %s""", (team_id,), one=True)
    if team is None:
        abort(404)
    return team


def require_captain(team):
    if g.user is None or team["captain_id"] != g.user["user_id"]:
        abort(403)


def sports_list():
    return query("SELECT sport_id, name FROM sports ORDER BY name")


def member_count(team_id):
    return query("SELECT COUNT(*) AS n FROM team_members WHERE team_id = %s",
                 (team_id,), one=True)["n"]


def like_pattern(text):
    """LIKE pattern that matches the text anywhere; % and _ typed by the user are literal."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# limits so that unanswered proposals cannot keep a venue booked (security audit D-4)
MAX_PENDING_PROPOSALS = 3     # pending proposals per home team at the same time


def default_title(home, away):
    """"Home vs Away"; two very long names are shortened so that the title fits its column."""
    title = f"{home} vs {away}"
    if len(title) <= TITLE_MAX:
        return title
    half = (TITLE_MAX - len(" vs ")) // 2
    return " vs ".join(n if len(n) <= half else n[:half - 1].rstrip() + "…" for n in (home, away))


def parse_dt(name):
    raw = request.form.get(name, "").strip()
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return value if value.tzinfo is None else None  # the site works with local times only


def q3_body():
    return load_query("q3_team_statistics.sql").rstrip().rstrip(";")


# ---------- Read: browse (FR-09) ----------

@bp.route("/")
def list_teams():
    sport_id = arg_id("sport_id")
    city = request.args.get("city", "").strip()
    q = request.args.get("q", "").strip()[:NAME_MAX]
    page = min(max(request.args.get("page", 1, type=int), 1), 100000)
    params = {
        "sport_id": sport_id,
        "city": city,
        "q": q,
        "pattern": like_pattern(q),
        "limit": PAGE_SIZE,
        "offset": (page - 1) * PAGE_SIZE,
    }
    where = f"""WHERE (%(sport_id)s::integer IS NULL OR t.sport_id = %(sport_id)s)
                 AND (%(city)s = '' OR t.city = %(city)s)
                 AND (%(q)s = '' OR {fold("t.name")} LIKE {fold("%(pattern)s")})"""
    total = query(f"SELECT COUNT(*) AS n FROM teams t {where}", params, one=True)["n"]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(page, pages)
    params["offset"] = (page - 1) * PAGE_SIZE
    rows = query(
        f"""SELECT t.team_id, t.name, t.city, s.name AS sport, u.username AS captain,
                   COUNT(tm.user_id) AS member_count
            FROM teams t
            JOIN sports s ON s.sport_id = t.sport_id
            JOIN users u ON u.user_id = t.captain_id
            LEFT JOIN team_members tm ON tm.team_id = t.team_id
            {where}
            GROUP BY t.team_id, t.name, t.city, s.name, u.username
            ORDER BY s.name, t.name
            LIMIT %(limit)s OFFSET %(offset)s""", params)
    cities = [r["city"] for r in query("SELECT DISTINCT city FROM teams ORDER BY city")]
    mine = []
    if g.user:
        mine = query(
            """SELECT t.team_id, t.name, t.city, s.name AS sport,
                      (t.captain_id = %s) AS is_captain
               FROM team_members tm
               JOIN teams t ON t.team_id = tm.team_id
               JOIN sports s ON s.sport_id = t.sport_id
               WHERE tm.user_id = %s
               ORDER BY t.name""", (g.user["user_id"], g.user["user_id"]))
    return render_template("teams/list.html", teams=rows, total=total, page=page, pages=pages,
                           sports=sports_list(), sport_id=sport_id, city=city, q=q, cities=cities, mine=mine)


@bp.route("/statistics")
def statistics():
    """Q-03: matches played, W/D/L, goals and average member rating per team."""
    sport_id = arg_id("sport_id")
    city = request.args.get("city", "").strip()
    page = min(max(request.args.get("page", 1, type=int), 1), 100000)
    inner = q3_body()
    params = {"sport_id": sport_id, "city": city, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    where = """WHERE (%(sport_id)s::integer IS NULL OR s.team_id IN (
                    SELECT team_id FROM teams WHERE sport_id = %(sport_id)s))
                 AND (%(city)s = '' OR s.city = %(city)s)"""
    total = query(f"SELECT COUNT(*) AS n FROM ({inner}) s {where}", params, one=True)["n"]
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(page, pages)
    params["offset"] = (page - 1) * PAGE_SIZE
    rows = query(
        f"""SELECT * FROM ({inner}) s {where}
            ORDER BY s.wins DESC, s.goals_scored DESC, s.team_name
            LIMIT %(limit)s OFFSET %(offset)s""", params)
    cities = [r["city"] for r in query("SELECT DISTINCT city FROM teams ORDER BY city")]
    return render_template("teams/statistics.html", rows=rows, total=total, page=page, pages=pages,
                           sports=sports_list(), sport_id=sport_id, city=city, cities=cities)


@bp.route("/<int:team_id>")
def detail(team_id):
    team = load_team(team_id)
    stats = query(TEAM_STATS_SQL, {"team_id": team_id}, one=True)
    members = query(
        """SELECT tm.user_id, u.username, u.full_name, u.city, u.is_active, tm.position, tm.joined_at,
                  (tm.user_id = %s) AS is_captain
           FROM team_members tm
           JOIN users u ON u.user_id = tm.user_id
           WHERE tm.team_id = %s
           ORDER BY (tm.user_id = %s) DESC, tm.joined_at""",
        (team["captain_id"], team_id, team["captain_id"]))
    last_five = query(
        """SELECT m.match_id, m.title, m.start_time, m.home_team_id, m.away_team_id,
                  ht.name AS home_name, at.name AS away_name,
                  mr.home_score, mr.away_score
           FROM matches m
           JOIN match_results mr ON mr.match_id = m.match_id
           LEFT JOIN teams ht ON ht.team_id = m.home_team_id
           LEFT JOIN teams at ON at.team_id = m.away_team_id
           WHERE m.status = 'completed'
             AND %s IN (m.home_team_id, m.away_team_id)
           ORDER BY m.start_time DESC
           LIMIT 5""", (team_id,))
    upcoming = query(
        """SELECT m.match_id, m.title, m.start_time, m.end_time, m.status, m.capacity,
                  v.name AS venue, v.city AS venue_city
           FROM matches m
           JOIN venues v ON v.venue_id = m.venue_id
           WHERE %s IN (m.home_team_id, m.away_team_id)
             AND m.status IN ('pending', 'open', 'full')
             AND m.end_time > CURRENT_TIMESTAMP
             AND (m.status <> 'pending' OR m.start_time > LOCALTIMESTAMP)
           ORDER BY m.start_time""", (team_id,))
    pending_incoming = query(
        """SELECT m.match_id, m.title, m.start_time, m.end_time, m.capacity,
                  m.home_team_id, ht.name AS home_name, v.name AS venue
           FROM matches m
           JOIN teams ht ON ht.team_id = m.home_team_id
           JOIN venues v ON v.venue_id = m.venue_id
           WHERE m.away_team_id = %s AND m.status = 'pending'
             AND m.start_time > LOCALTIMESTAMP
           ORDER BY m.start_time""", (team_id,))
    pending_outgoing = query(
        """SELECT m.match_id, m.title, m.start_time, m.end_time, m.capacity,
                  m.away_team_id, at.name AS away_name, v.name AS venue
           FROM matches m
           JOIN teams at ON at.team_id = m.away_team_id
           JOIN venues v ON v.venue_id = m.venue_id
           WHERE m.home_team_id = %s AND m.status = 'pending'
             AND m.start_time > LOCALTIMESTAMP
           ORDER BY m.start_time""", (team_id,))
    uid = g.user["user_id"] if g.user else None
    request_pending = uid is not None and query(
        "SELECT 1 FROM team_requests WHERE team_id = %s AND user_id = %s AND status = 'pending'",
        (team_id, uid), one=True) is not None
    return render_template(
        "teams/detail.html", request_pending=request_pending, team=team, stats=stats, members=members, last_five=last_five,
        upcoming=add_display_status(upcoming), pending_incoming=pending_incoming, pending_outgoing=pending_outgoing,
        is_captain=uid == team["captain_id"],
        is_member=uid is not None and is_member(team_id, uid))


# ---------- Create (FR-07) ----------

@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    sports = sports_list()
    if request.method == "POST":
        sport_id = form_id("sport_id")
        name = blank("name", NAME_MAX)
        city = request.form.get("city", "").strip()
        description = blank("description", DESC_MAX)
        position = blank("position", POSITION_MAX)
        sport = query("SELECT sport_id, name FROM sports WHERE sport_id = %s",
                      (sport_id,), one=True) if sport_id else None
        if sport is None:
            flash("Choose a sport.", "error")
        elif not name:
            flash("Enter a team name.", "error")
        elif city not in CITIES:
            flash("Choose a city from the list.", "error")
        else:
            conn = get_db()
            try:
                with conn.transaction():
                    team_id = execute(
                        """INSERT INTO teams (sport_id, captain_id, name, city, description)
                           VALUES (%s, %s, %s, %s, %s) RETURNING team_id""",
                        (sport_id, g.user["user_id"], name, city, description)).fetchone()["team_id"]
                    execute("""INSERT INTO team_members (team_id, user_id, position)
                               VALUES (%s, %s, %s)""",
                            (team_id, g.user["user_id"], position))
                conn.commit()
                flash(f"{name} has been created. You are the captain.", "success")
                return redirect(url_for("teams.detail", team_id=team_id))
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                flash(f"A team named “{name}” already exists in {sport['name']}.", "error")
            except psycopg.Error:
                conn.rollback()
                flash("The team could not be created.", "error")
    return render_template("teams/form.html", team=None, sports=sports, cities=CITIES)


# ---------- Update team details (FR-08) ----------

@bp.route("/<int:team_id>/edit", methods=["GET", "POST"])
@login_required
def edit(team_id):
    team = load_team(team_id)
    require_captain(team)
    if request.method == "POST":
        name = blank("name", NAME_MAX)
        city = request.form.get("city", "").strip()
        description = blank("description", DESC_MAX)
        if not name:
            flash("Enter a team name.", "error")
        elif city not in CITIES:
            flash("Choose a city from the list.", "error")
        else:
            try:
                execute("""UPDATE teams SET name = %s, city = %s, description = %s
                           WHERE team_id = %s AND captain_id = %s""",
                        (name, city, description, team_id, g.user["user_id"]))
                get_db().commit()
                flash("Team details saved.", "success")
                return redirect(url_for("teams.detail", team_id=team_id))
            except psycopg.errors.UniqueViolation:
                get_db().rollback()
                flash(f"A team named “{name}” already exists in {team['sport']}.", "error")
    return render_template("teams/form.html", team=team, sports=None, cities=CITIES)


@bp.route("/<int:team_id>/members/<int:user_id>/position", methods=["POST"])
@login_required
def update_position(team_id, user_id):
    team = load_team(team_id)
    require_captain(team)
    if not is_member(team_id, user_id):
        abort(404)
    position = blank("position", POSITION_MAX)
    execute("UPDATE team_members SET position = %s WHERE team_id = %s AND user_id = %s",
            (position, team_id, user_id))
    get_db().commit()
    flash("Position updated.", "success")
    return redirect(url_for("teams.detail", team_id=team_id))


# ---------- Transfer captaincy (FR-19) ----------

@bp.route("/<int:team_id>/transfer", methods=["POST"])
@login_required
def transfer(team_id):
    team = load_team(team_id)
    require_captain(team)
    new_id = form_id("user_id")
    if new_id == team["captain_id"]:
        flash("You are already the captain.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    member = query("""SELECT u.user_id, u.username, u.is_active FROM team_members tm
                      JOIN users u ON u.user_id = tm.user_id
                      WHERE tm.team_id = %s AND tm.user_id = %s""",
                   (team_id, new_id), one=True) if new_id else None
    if member is None:
        flash("Captaincy can only be transferred to a current member of the team.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    if not member["is_active"]:  # nobody could manage the team or give the captaincy back
        flash(f"{member['username']}'s account is suspended, so they cannot become the captain.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    conn = get_db()
    with conn.transaction():
        execute("UPDATE teams SET captain_id = %s WHERE team_id = %s AND captain_id = %s",
                (new_id, team_id, g.user["user_id"]))
        # pending proposals and upcoming home matches are managed by the new captain from now on
        execute("""UPDATE matches SET organizer_id = %s
                   WHERE home_team_id = %s AND organizer_id = %s
                     AND status IN ('pending', 'open', 'full') AND start_time > CURRENT_TIMESTAMP""",
                (new_id, team_id, g.user["user_id"]))
    conn.commit()
    flash(f"{member['username']} is now the captain of {team['name']}.", "success")
    return redirect(url_for("teams.detail", team_id=team_id))


# ---------- Leave / remove / delete (FR-08) ----------

def release_member_from_team_matches(team_id, user_id, captain_id):
    """A player who leaves (or is removed from) a team also leaves that team's upcoming matches,
    so a team match only ever contains members of the two teams. If the player organised one of
    them (a former captain), the current captain takes it over. Full matches become open again."""
    execute("""UPDATE matches SET organizer_id = %s
               WHERE home_team_id = %s AND organizer_id = %s
                 AND status IN ('pending', 'open', 'full') AND start_time > CURRENT_TIMESTAMP""",
            (captain_id, team_id, user_id))
    left = execute("""DELETE FROM match_participants mp USING matches m
                      WHERE mp.match_id = m.match_id AND mp.user_id = %s
                        AND ((m.home_team_id = %s AND mp.side = 'home')
                             OR (m.away_team_id = %s AND mp.side = 'away'))  -- not when playing for the other team
                        AND m.status IN ('pending', 'open', 'full') AND m.start_time > CURRENT_TIMESTAMP
                      RETURNING m.match_id""", (user_id, team_id, team_id)).fetchall()
    if left:
        execute("UPDATE matches SET status = 'open' WHERE match_id = ANY(%s) AND status = 'full'",
                ([r["match_id"] for r in left],))


def cancel_upcoming_team_matches(team_id):
    """A match that is being played goes on: its result can still be recorded by the organizer."""
    execute(
        """UPDATE matches
           SET status = 'cancelled'
           WHERE (home_team_id = %s OR away_team_id = %s)
             AND status IN ('pending', 'open', 'full')
             AND (status = 'pending' OR start_time > CURRENT_TIMESTAMP)""",
        (team_id, team_id))


@bp.route("/<int:team_id>/leave", methods=["POST"])
@login_required
def leave(team_id):
    team = load_team(team_id)
    uid = g.user["user_id"]
    if not is_member(team_id, uid):
        flash("You are not a member of this team.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    conn = get_db()
    cannot_leave = False
    deleted = False
    with conn.transaction():
        execute("SELECT team_id FROM teams WHERE team_id = %s FOR UPDATE", (team_id,))
        count = member_count(team_id)
        if team["captain_id"] == uid and count > 1:
            cannot_leave = True
        elif team["captain_id"] == uid and count == 1:
            cancel_upcoming_team_matches(team_id)
            execute("DELETE FROM teams WHERE team_id = %s AND captain_id = %s", (team_id, uid))
            deleted = True
        else:
            execute("DELETE FROM team_members WHERE team_id = %s AND user_id = %s", (team_id, uid))
            release_member_from_team_matches(team_id, uid, team["captain_id"])
            remaining = member_count(team_id)
            if remaining == 0:
                cancel_upcoming_team_matches(team_id)
                execute("DELETE FROM teams WHERE team_id = %s", (team_id,))
                deleted = True
    conn.commit()
    if cannot_leave:
        flash("Transfer captaincy to another member before you leave.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    if deleted:
        flash(f"{team['name']} has been deleted because you were the last member.", "success")
        return redirect(url_for("teams.list_teams"))
    flash(f"You left {team['name']}.", "success")
    return redirect(url_for("teams.detail", team_id=team_id))


@bp.route("/<int:team_id>/members/<int:user_id>/remove", methods=["POST"])
@login_required
def remove_member(team_id, user_id):
    team = load_team(team_id)
    require_captain(team)
    if user_id == team["captain_id"]:
        flash("You cannot remove yourself. Transfer captaincy first, or leave if you are the last member.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    if not is_member(team_id, user_id):
        flash("That player is not a member of this team.", "error")
        return redirect(url_for("teams.detail", team_id=team_id))
    username = query("SELECT username FROM users WHERE user_id = %s", (user_id,), one=True)["username"]
    conn = get_db()
    with conn.transaction():
        execute("DELETE FROM team_members WHERE team_id = %s AND user_id = %s AND user_id <> %s",
                (team_id, user_id, team["captain_id"]))
        release_member_from_team_matches(team_id, user_id, team["captain_id"])
    conn.commit()
    flash(f"{username} has been removed from {team['name']}.", "success")
    return redirect(url_for("teams.detail", team_id=team_id))


@bp.route("/<int:team_id>/delete", methods=["GET", "POST"])
@login_required
def delete(team_id):
    team = load_team(team_id)
    require_captain(team)
    if request.method == "POST":
        conn = get_db()
        with conn.transaction():
            execute("SELECT team_id FROM teams WHERE team_id = %s AND captain_id = %s FOR UPDATE",
                    (team_id, g.user["user_id"]))
            cancel_upcoming_team_matches(team_id)
            execute("DELETE FROM teams WHERE team_id = %s AND captain_id = %s",
                    (team_id, g.user["user_id"]))
        conn.commit()
        flash(f"{team['name']} has been deleted.", "success")
        return redirect(url_for("teams.list_teams"))
    return render_template("teams/delete.html", team=team)


# ---------- Team matches (FR-20) ----------

@bp.route("/<int:team_id>/propose", methods=["GET", "POST"])
@login_required
def propose(team_id):
    team = load_team(team_id)
    require_captain(team)
    opponents = query(
        """SELECT t.team_id, t.name, t.city, u.username AS captain
           FROM teams t JOIN users u ON u.user_id = t.captain_id
           WHERE t.sport_id = %s AND t.team_id <> %s AND u.is_active
           ORDER BY t.name""", (team["sport_id"], team_id))
    venues = query(
        """SELECT venue_id, name, city, district FROM venues
           WHERE sport_id = %s ORDER BY city, name""", (team["sport_id"],))
    form = {
        "away_team_id": request.form.get("away_team_id", ""),
        "venue_id": request.form.get("venue_id", ""),
        "title": request.form.get("title", ""),
        "start_time": request.form.get("start_time", ""),
        "end_time": request.form.get("end_time", ""),
        "capacity": request.form.get("capacity", str(2 * team["players_per_side"])),
        "min_skill": request.form.get("min_skill", "1"),
        "max_skill": request.form.get("max_skill", "5"),
    }
    if request.method == "POST":
        away_id = form_id("away_team_id")
        venue_id = form_id("venue_id")
        start = parse_dt("start_time")
        end = parse_dt("end_time")
        try:
            capacity = int(request.form.get("capacity", ""))
            min_skill = int(request.form.get("min_skill", ""))
            max_skill = int(request.form.get("max_skill", ""))
        except ValueError:
            capacity = min_skill = max_skill = None
        away = query("""SELECT t.team_id, t.name, t.sport_id, t.captain_id, u.is_active AS captain_active
                        FROM teams t JOIN users u ON u.user_id = t.captain_id WHERE t.team_id = %s""",
                     (away_id,), one=True) if away_id else None
        venue = query("SELECT venue_id, sport_id, name FROM venues WHERE venue_id = %s",
                      (venue_id,), one=True) if venue_id else None
        title = blank("title", TITLE_MAX)
        if away is None:
            flash("Choose an opponent team of the same sport.", "error")
        elif away["team_id"] == team_id:
            flash("You cannot propose a match against your own team.", "error")
        elif away["sport_id"] != team["sport_id"]:
            flash("The opponent must play the same sport.", "error")
        elif not away["captain_active"]:
            flash(f"{away['name']} cannot answer proposals now, because its captain's account is suspended.", "error")
        elif venue is None:
            flash("Choose a venue for this sport.", "error")
        elif venue["sport_id"] != team["sport_id"]:
            flash("The venue must match the team's sport.", "error")
        elif start is None or end is None:
            flash("Enter a valid start and end time.", "error")
        elif end <= start:
            flash("The match must end after it starts.", "error")
        elif start <= query("SELECT LOCALTIMESTAMP AS t", one=True)["t"]:
            flash("A team match must start in the future.", "error")
        elif start <= query("SELECT LOCALTIMESTAMP + %s AS t", (timedelta(hours=ANSWER_HOURS_BEFORE_START),), one=True)["t"]:
            flash(f"A team match must start at least {ANSWER_HOURS_BEFORE_START} hours later, "
                  "so the other captain has time to answer.", "error")
        elif too_far_ahead(start):
            flash(f"A match can be planned at most {MAX_YEARS_AHEAD} years ahead.", "error")
        elif end - start > timedelta(hours=MAX_MATCH_HOURS):
            flash(f"A match can last at most {MAX_MATCH_HOURS} hours.", "error")
        elif query("""SELECT COUNT(*) AS n FROM matches
                      WHERE home_team_id = %s AND status = 'pending' AND start_time > LOCALTIMESTAMP + %s""",
                   (team_id, timedelta(hours=ANSWER_HOURS_BEFORE_START)), one=True)["n"] >= MAX_PENDING_PROPOSALS:
            flash(f"Your team already has {MAX_PENDING_PROPOSALS} unanswered proposals. "
                  "Wait for an answer or withdraw one first.", "error")
        elif capacity is None or not 2 <= capacity <= MAX_CAPACITY:
            flash(f"Capacity must be an integer from 2 to {MAX_CAPACITY}.", "error")
        elif min_skill is None or max_skill is None or not (1 <= min_skill <= max_skill <= 5):
            flash("Skill range must be integers with 1 ≤ minimum ≤ maximum ≤ 5.", "error")
        else:
            if not title:
                title = default_title(team["name"], away["name"])
            conn = get_db()
            try:
                with conn.transaction():
                    # the proposing captain plays too: same skill and time rules as for any match (D-7)
                    eligible(g.user["user_id"], venue_id, min_skill, max_skill, joining=True)
                    available(g.user["user_id"], start, end)
                    release_expired_proposals(venue_id, start, end)
                    match_id = execute(
                        """INSERT INTO matches (venue_id, organizer_id, home_team_id, away_team_id,
                                                title, start_time, end_time, capacity, min_skill, max_skill, status)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                           RETURNING match_id""",
                        (venue_id, g.user["user_id"], team_id, away_id, title, start, end,
                         capacity, min_skill, max_skill)).fetchone()["match_id"]
                    execute("""INSERT INTO match_participants (match_id, user_id, side, status)
                               VALUES (%s, %s, 'home', 'joined')""",
                            (match_id, g.user["user_id"]))
                conn.commit()
                flash(f"Match proposed to {away['name']}. It stays pending until their captain answers.", "success")
                return redirect(url_for("teams.detail", team_id=team_id))
            except MatchError as error:  # captain's skill level or an overlapping match of the captain
                conn.rollback()
                flash(str(error), "error")
            except psycopg.errors.ExclusionViolation:
                conn.rollback()
                flash("That venue is already booked for an overlapping time.", "error")
            except psycopg.errors.CheckViolation:
                conn.rollback()
                flash("The match details are not valid (time, capacity or skill range).", "error")
            except psycopg.Error:
                conn.rollback()
                flash("The match could not be proposed.", "error")
    return render_template("teams/propose.html", team=team, opponents=opponents, venues=venues, form=form)


def _pending_match(match_id):
    row = execute(
        """SELECT m.match_id, m.status, m.start_time, m.end_time, m.venue_id, m.min_skill, m.max_skill,
                  m.home_team_id, m.away_team_id, m.title, m.organizer_id,
                  ht.name AS home_name, at.name AS away_name,
                  ht.captain_id AS home_captain, at.captain_id AS away_captain,
                  (SELECT is_active FROM users WHERE user_id = ht.captain_id) AS home_captain_active
           FROM matches m
           JOIN teams ht ON ht.team_id = m.home_team_id
           JOIN teams at ON at.team_id = m.away_team_id
           WHERE m.match_id = %s
           FOR UPDATE OF m""", (match_id,)).fetchone()
    if row is None:
        abort(404)
    return row


@bp.route("/matches/<int:match_id>/accept", methods=["POST"])
@login_required
def accept_match(match_id):
    conn = get_db()
    with conn.transaction():
        match = _pending_match(match_id)
        if match["away_captain"] != g.user["user_id"]:
            abort(403)
        if match["status"] != "pending":
            flash("This proposal is no longer pending. It was answered or withdrawn, or it has expired "
                  f"(the last time to answer is {ANSWER_HOURS_BEFORE_START} hours before the start).", "error")
            return redirect(url_for("teams.detail", team_id=match["away_team_id"]))
        if match["start_time"] <= query("SELECT LOCALTIMESTAMP + %s AS t",
                                        (timedelta(hours=ANSWER_HOURS_BEFORE_START),), one=True)["t"]:
            flash(f"This proposal has expired: it had to be answered {ANSWER_HOURS_BEFORE_START} hours "
                  "before the start.", "error")
            return redirect(url_for("teams.detail", team_id=match["away_team_id"]))
        if not match["home_captain_active"]:
            flash(f"This proposal cannot be accepted now, because the account of {match['home_name']}'s captain "
                  "is suspended.", "error")
            return redirect(url_for("teams.detail", team_id=match["away_team_id"]))
        try:  # the accepting captain plays too: same skill and time rules as for any match (D-7)
            eligible(g.user["user_id"], match["venue_id"], match["min_skill"], match["max_skill"], joining=True)
            available(g.user["user_id"], match["start_time"], match["end_time"], match_id)
        except MatchError as error:
            flash(str(error), "error")
            return redirect(url_for("teams.detail", team_id=match["away_team_id"]))
        execute("""INSERT INTO match_participants (match_id, user_id, side, status)
                   VALUES (%s, %s, 'away', 'joined')
                   ON CONFLICT (match_id, user_id) DO NOTHING""",
                (match_id, g.user["user_id"]))
        # capacity counts both captains: a 2-player match is full as soon as it is accepted
        execute("""UPDATE matches m
                   SET status = CASE WHEN (SELECT COUNT(*) FROM match_participants mp
                                           WHERE mp.match_id = m.match_id) >= m.capacity
                                     THEN 'full' ELSE 'open' END
                   WHERE m.match_id = %s AND m.away_team_id = %s AND m.status = 'pending'""",
                (match_id, match["away_team_id"]))
    conn.commit()
    flash(f"You accepted {match['title']}. Members of both teams can join until the match is full.", "success")
    return redirect(url_for("teams.detail", team_id=match["away_team_id"]))


@bp.route("/matches/<int:match_id>/reject", methods=["POST"])
@login_required
def reject_match(match_id):
    conn = get_db()
    with conn.transaction():
        match = _pending_match(match_id)
        if match["away_captain"] != g.user["user_id"]:
            abort(403)
        if match["status"] != "pending":
            flash("This proposal is no longer pending.", "error")
            return redirect(url_for("teams.detail", team_id=match["away_team_id"]))
        execute("""UPDATE matches SET status = 'cancelled'
                   WHERE match_id = %s AND away_team_id = %s AND status = 'pending'""",
                (match_id, match["away_team_id"]))
    conn.commit()
    flash(f"You rejected {match['title']}.", "success")
    return redirect(url_for("teams.detail", team_id=match["away_team_id"]))


@bp.route("/matches/<int:match_id>/withdraw", methods=["POST"])
@login_required
def withdraw_match(match_id):
    """The home captain takes back a proposal the opponent has not answered yet."""
    conn = get_db()
    with conn.transaction():
        match = _pending_match(match_id)
        if match["home_captain"] != g.user["user_id"]:
            abort(403)
        if match["status"] != "pending":
            flash("This proposal is no longer pending.", "error")
            return redirect(url_for("teams.detail", team_id=match["home_team_id"]))
        execute("""UPDATE matches SET status = 'cancelled'
                   WHERE match_id = %s AND home_team_id = %s AND status = 'pending'""",
                (match_id, match["home_team_id"]))
    conn.commit()
    flash(f"You withdrew {match['title']}.", "success")
    return redirect(url_for("teams.detail", team_id=match["home_team_id"]))
