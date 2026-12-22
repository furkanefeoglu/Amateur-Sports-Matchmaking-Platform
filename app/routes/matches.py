"""Match management and Q-04 (Ege Küçük; FR-10, FR-11, FR-12)."""
from datetime import date, datetime, timedelta

import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import login_required
from ..db import execute, get_db, load_query, query
from ..helpers import is_blank, paging

bp = Blueprint("matches", __name__, url_prefix="/matches")
NAV = [{"label": "Matches", "endpoint": "matches.index", "show": "all", "order": 40},
       {"label": "Match finder (Q-04)", "endpoint": "matches.finder", "show": "user", "order": 64},
       {"label": "My matches", "endpoint": "matches.history", "show": "user", "order": 41}]


MAX_CAPACITY = 100             # more than any of our sports needs; stops typing mistakes such as 1000
MAX_MATCH_HOURS = 4            # a booking longer than this would block a venue for too long (audit D-4)
MAX_YEARS_AHEAD = 5            # stops typing mistakes such as the year 9999, which also overflow date arithmetic
ANSWER_HOURS_BEFORE_START = 24  # team match proposals not answered by then are cancelled (audit D-4)


class MatchError(Exception):
    """A rejected operation that can be explained to the player."""


class MatchClosed(MatchError):
    """The match can no longer be changed at all, so its form is not shown again."""


@bp.errorhandler(MatchError)
@bp.errorhandler(psycopg.IntegrityError)
@bp.errorhandler(psycopg.DataError)
def rejected(error):
    get_db().rollback()
    if isinstance(error, MatchError):
        message = str(error)
    elif isinstance(error, psycopg.errors.ExclusionViolation):
        message = "This venue is already booked during that time."
    elif isinstance(error, psycopg.errors.UniqueViolation):
        message = "This participation or result already exists."
    elif isinstance(error, psycopg.errors.ForeignKeyViolation):
        message = "A referenced player, venue or match no longer exists."
    else:
        message = "Invalid match data. Check the numbers, times and required fields."
    flash(message, "error")
    mid = (request.view_args or {}).get("match_id")
    if (request.method == "POST" and request.endpoint in ("matches.create", "matches.edit")
            and not isinstance(error, MatchClosed)):
        # Show the form again with what the player typed, so one mistake does not clear every field.
        return form_page(form=request.form, editing=mid is not None)
    return redirect(url_for("matches.detail", match_id=mid) if mid else url_for("matches.create"))


def number(value, label, low=1, high=2_147_483_647):
    try:
        result = int(value)
    except (ValueError, TypeError):
        raise MatchError(f"{label} must be a whole number.")
    if not low <= result <= high:
        raise MatchError(f"{label} must be between {low} and {high}.")
    return result


def organizer_missing(match):
    """The organizer's account is suspended or deleted, so nobody but an admin can manage the match."""
    return query("SELECT 1 FROM users WHERE user_id = %s AND is_active", (match["organizer_id"],), one=True) is None


def match_row(match_id, lock=False, owner=False, admin_may=False):
    """owner: only the organizer; with admin_may also an admin while the organizer cannot log in."""
    row = query("SELECT * FROM matches WHERE match_id = %s" + (" FOR UPDATE" if lock else ""),
                (match_id,), one=True)
    if row is None:
        abort(404)
    if owner and row["organizer_id"] != g.user["user_id"]:
        if not (admin_may and g.user["role"] == "admin" and organizer_missing(row)):
            abort(403)
    return row


def lock_player():
    # Serializes this player's bookings across different matches. Always before the match lock.
    execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (g.user["user_id"],))


def now():
    # The schema stores local TIMESTAMP values; use the database session's clock consistently.
    return query("SELECT clock_timestamp()::timestamp AS t", one=True)["t"]


@bp.before_app_request
def complete_finished_matches():
    if request.endpoint is None or request.endpoint == "static":
        return
    answer_time = timedelta(hours=ANSWER_HOURS_BEFORE_START)
    # Audit D-5: a cheap indexed check first; the UPDATE (a write and a commit) only runs when a
    # match has really ended, not on every request.
    due = query("""SELECT EXISTS (SELECT 1 FROM matches
                                  WHERE status IN ('open', 'full') AND end_time <= LOCALTIMESTAMP)
                       OR EXISTS (SELECT 1 FROM matches
                                  WHERE status = 'pending' AND start_time <= LOCALTIMESTAMP + %s) AS due""",
                (answer_time,), one=True)["due"]
    if not due:
        get_db().commit()  # ends the read-only transaction (writes nothing) before the route starts its own
        return
    execute("""UPDATE matches SET status = 'completed'
               WHERE status IN ('open', 'full') AND end_time <= LOCALTIMESTAMP""")
    # A team proposal nobody answered in time ends here, so it does not stay "pending" forever or
    # block the time of the captain who sent it.
    execute("""UPDATE matches SET status = 'cancelled'
               WHERE status = 'pending' AND start_time <= LOCALTIMESTAMP + %s""", (answer_time,))
    # Finish this maintenance transaction before routes acquire their user and match locks.
    get_db().commit()


def release_expired_proposals(venue_id, start_time, end_time):
    """Audit D-4: a team proposal that was not answered 24 hours before its start can no longer be
    accepted, so it must not keep holding the venue. Cancel such proposals for this slot before
    a new match or proposal is inserted (called inside the creating transaction)."""
    execute("""UPDATE matches SET status = 'cancelled'
               WHERE status = 'pending' AND venue_id = %s
                 AND start_time <= LOCALTIMESTAMP + %s
                 AND start_time < %s AND end_time > %s""",
            (venue_id, timedelta(hours=ANSWER_HOURS_BEFORE_START), end_time, start_time))


def status_for_display(match, current):
    if match["status"] in ("open", "full") and match["end_time"] <= current:
        return "completed"
    if match["status"] in ("open", "full") and match["start_time"] <= current:
        return "in progress"
    return match["status"]


def add_display_status(rows):
    """Gives every row its display_status; a row needs status, start_time and end_time."""
    current = now()
    for row in rows:
        row["display_status"] = status_for_display(row, current)
    return rows


def upcoming(match):
    if match["status"] not in ("open", "full") or match["start_time"] <= now():
        raise MatchClosed("Only open or full matches that have not started can be changed or joined.")


def too_far_ahead(start):
    return start > now() + timedelta(days=365 * MAX_YEARS_AHEAD)


def full_side(sides, capacity):
    """The side that cannot take another player: a match needs both sides, so the last free place is
    kept for the side that is still empty (audit: a one-sided full match can never get a score)."""
    present = set(sides)
    return present.pop() if len(present) == 1 and len(sides) >= capacity - 1 else None


def players(match_id):
    return query("""SELECT p.*, u.username, u.is_active FROM match_participants p
                    JOIN users u USING (user_id) WHERE match_id = %s ORDER BY user_id""", (match_id,))


def eligible(user_id, venue_id, minimum, maximum, joining=False):
    profile = query("""SELECT p.skill_level FROM user_sport_profiles p
                       JOIN venues v ON v.sport_id = p.sport_id
                       WHERE p.user_id = %s AND v.venue_id = %s FOR SHARE OF p, v""",
                    (user_id, venue_id), one=True)
    if joining and profile is None:
        raise MatchError("Add this sport to your profile first. Every player needs a profile for the sport of the match.")
    if joining and not minimum <= profile["skill_level"] <= maximum:
        raise MatchError(f"This match is for skill levels {minimum}–{maximum}. Your level is {profile['skill_level']}, "
                         "outside its skill range.")
    if profile is None:
        raise MatchError("Every player, including the organizer, needs a profile for the venue's sport.")
    if not minimum <= profile["skill_level"] <= maximum:
        raise MatchError("The skill range must include the organizer and every joined player's skill level.")


def available(user_id, start, end, match_id=None):
    conflict = query("""SELECT m.match_id FROM match_participants p JOIN matches m USING (match_id)
                        WHERE p.user_id = %s AND m.status <> 'cancelled'
                          AND (%s::integer IS NULL OR m.match_id <> %s)
                          AND m.start_time < %s AND m.end_time > %s LIMIT 1""",
                     (user_id, match_id, match_id, end, start), one=True)
    if conflict:
        raise MatchError("You already joined another match at an overlapping time.")


def read_form():
    title = request.form.get("title", "").strip()
    if is_blank(title) or len(title) > 120:
        raise MatchError("Title must contain between 1 and 120 characters.")
    values = {"title": title}
    for key, label, low, high in [("venue_id", "Venue", 1, 2_147_483_647),
                                  ("capacity", "Capacity", 2, MAX_CAPACITY),
                                  ("min_skill", "Minimum skill", 1, 5),
                                  ("max_skill", "Maximum skill", 1, 5)]:
        values[key] = number(request.form.get(key), label, low, high)
    try:
        for key in ("start_time", "end_time"):
            values[key] = datetime.fromisoformat(request.form.get(key, ""))
            if values[key].tzinfo is not None:
                raise ValueError()
    except ValueError:
        raise MatchError("Enter valid local start and end times without a timezone offset.")
    if values["end_time"] <= values["start_time"]:
        raise MatchError("End time must be after start time.")
    if values["end_time"] - values["start_time"] > timedelta(hours=MAX_MATCH_HOURS):
        raise MatchError(f"A match can last at most {MAX_MATCH_HOURS} hours.")
    if values["start_time"] <= now():
        raise MatchError("The match must start in the future.")
    if too_far_ahead(values["start_time"]):
        raise MatchError(f"A match can be planned at most {MAX_YEARS_AHEAD} years ahead.")
    if values["min_skill"] > values["max_skill"]:
        raise MatchError("Minimum skill cannot exceed maximum skill.")
    if not query("SELECT 1 FROM venues WHERE venue_id = %s FOR SHARE", (values["venue_id"],), one=True):
        raise MatchError("Venue not found.")
    return values


def form_page(match=None, form=None, editing=False):
    venues = query("""SELECT v.venue_id, v.name, v.city, s.name AS sport FROM venues v
                      JOIN sports s USING (sport_id) ORDER BY s.name, v.name""")
    return render_template("matches/form.html", match=match, form=form, editing=editing or match is not None,
                           venues=venues)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    if request.method == "GET":
        return form_page()
    conn = get_db()
    with conn.transaction():
        lock_player()
        values = read_form()
        uid = g.user["user_id"]
        eligible(uid, values["venue_id"], values["min_skill"], values["max_skill"])
        available(uid, values["start_time"], values["end_time"])
        release_expired_proposals(values["venue_id"], values["start_time"], values["end_time"])
        values["organizer_id"] = uid
        mid = execute("""INSERT INTO matches
                         (venue_id, organizer_id, title, start_time, end_time, capacity, min_skill, max_skill)
                         VALUES (%(venue_id)s, %(organizer_id)s, %(title)s, %(start_time)s, %(end_time)s,
                                 %(capacity)s, %(min_skill)s, %(max_skill)s) RETURNING match_id""", values).fetchone()["match_id"]
        execute("INSERT INTO match_participants (match_id, user_id, side) VALUES (%s, %s, 'home')", (mid, uid))
    conn.commit()
    flash("Match created. You joined as the organizer.", "success")
    return redirect(url_for("matches.detail", match_id=mid))


@bp.route("/<int:match_id>/edit", methods=["GET", "POST"])
@login_required
def edit(match_id):
    if request.method == "GET":
        match = match_row(match_id, owner=True)
        upcoming(match)
        return form_page(match)
    conn = get_db()
    with conn.transaction():
        lock_player()
        match = match_row(match_id, lock=True, owner=True)
        upcoming(match)
        values = read_form()
        joined = players(match_id)
        changed_schedule = any(values[key] != match[key] for key in ("venue_id", "start_time", "end_time"))
        if changed_schedule and any(p["user_id"] != g.user["user_id"] for p in joined):
            raise MatchError("Venue and times cannot change after another player has joined.")
        if values["capacity"] < len(joined):
            raise MatchError("Capacity cannot be less than the current participant count.")
        if len(joined) == values["capacity"] and len({p["side"] for p in joined}) == 1:
            raise MatchError("A match requires at least one player on each side, so keep a place free for the other side.")
        if (match["home_team_id"] is not None or match["away_team_id"] is not None) and values["venue_id"] != match["venue_id"]:
            old_sport = query("SELECT sport_id FROM venues WHERE venue_id = %s", (match["venue_id"],), one=True)
            new_sport = query("SELECT sport_id FROM venues WHERE venue_id = %s", (values["venue_id"],), one=True)
            if old_sport != new_sport:
                raise MatchError("A team match cannot change sport.")
        user_ids = {p["user_id"] for p in joined}
        user_ids.add(g.user["user_id"])
        # Skill levels only matter again when the sport or the range changes, not for a new title.
        changed_rules = any(values[key] != match[key] for key in ("venue_id", "min_skill", "max_skill"))
        for uid in sorted(user_ids) if changed_rules else []:
            eligible(uid, values["venue_id"], values["min_skill"], values["max_skill"])
        if changed_schedule:
            available(g.user["user_id"], values["start_time"], values["end_time"], match_id)
        values.update(match_id=match_id, status="full" if len(joined) == values["capacity"] else "open")
        execute("""UPDATE matches SET venue_id = %(venue_id)s, title = %(title)s,
                   start_time = %(start_time)s, end_time = %(end_time)s, capacity = %(capacity)s,
                   min_skill = %(min_skill)s, max_skill = %(max_skill)s, status = %(status)s
                   WHERE match_id = %(match_id)s""", values)
    conn.commit()
    flash("Match updated.", "success")
    return redirect(url_for("matches.detail", match_id=match_id))


@bp.route("/<int:match_id>/cancel", methods=["POST"])
@login_required
def cancel(match_id):
    conn = get_db()
    with conn.transaction():
        match = match_row(match_id, lock=True, owner=True, admin_may=True)
        upcoming(match)
        execute("UPDATE matches SET status = 'cancelled' WHERE match_id = %s", (match_id,))
    conn.commit()
    flash("Match cancelled. Its history is preserved and the venue is free.", "success")
    return redirect(url_for("matches.detail", match_id=match_id))


@bp.route("/<int:match_id>/join", methods=["POST"])
@login_required
def join(match_id):
    conn = get_db()
    with conn.transaction():
        lock_player()
        match = match_row(match_id, lock=True)
        upcoming(match)
        if organizer_missing(match):
            raise MatchError("Nobody can join this match now, because its organizer's account is suspended.")
        uid = g.user["user_id"]
        joined = players(match_id)
        if any(p["user_id"] == uid for p in joined):
            raise MatchError("You already joined this match.")
        if len(joined) >= match["capacity"] or match["status"] == "full":
            raise MatchError("This match is full.")
        side = request.form.get("side", "")
        if side not in ("home", "away"):
            raise MatchError("Choose the home or away side.")
        if side == full_side([p["side"] for p in joined], match["capacity"]):
            raise MatchError("The last place is for the other side: a match requires at least one player on each side.")
        if match["home_team_id"] is not None or match["away_team_id"] is not None:
            if match["home_team_id"] is None or match["away_team_id"] is None:
                raise MatchError("This team match has a missing team and must be cancelled.")
            membership = query("SELECT 1 FROM team_members WHERE user_id = %s AND team_id = %s FOR SHARE",
                               (uid, match[side + "_team_id"]), one=True)
            if membership is None:
                raise MatchError("You must belong to the team on the selected side.")
        eligible(uid, match["venue_id"], match["min_skill"], match["max_skill"], joining=True)
        available(uid, match["start_time"], match["end_time"])
        execute("INSERT INTO match_participants (match_id, user_id, side) VALUES (%s, %s, %s)", (match_id, uid, side))
        if len(joined) + 1 == match["capacity"]:
            execute("UPDATE matches SET status = 'full' WHERE match_id = %s", (match_id,))
    conn.commit()
    flash("You joined the match.", "success")
    return redirect(url_for("matches.detail", match_id=match_id))


@bp.route("/<int:match_id>/leave", methods=["POST"])
@login_required
def leave(match_id):
    conn = get_db()
    with conn.transaction():
        lock_player()
        match = match_row(match_id, lock=True)
        if match["status"] != "pending":  # a former captain may also leave a proposal that is not answered yet
            upcoming(match)
        if match["organizer_id"] == g.user["user_id"]:
            raise MatchError("The organizer cannot leave; cancel the match instead.")
        removed = execute("DELETE FROM match_participants WHERE match_id = %s AND user_id = %s",
                          (match_id, g.user["user_id"])).rowcount
        if not removed:
            raise MatchError("You have not joined this match.")
        execute("UPDATE matches SET status = 'open' WHERE match_id = %s AND status = 'full'", (match_id,))
    conn.commit()
    flash("You left the match.", "success")
    return redirect(url_for("matches.detail", match_id=match_id))


def result_window(match):
    current = now()
    if match["status"] not in ("open", "full", "completed") or not 0 <= (current - match["end_time"]).total_seconds() <= 48 * 3600:
        raise MatchError("Results and attendance can only be saved within 48 hours after the match ends.")


@bp.route("/<int:match_id>/result", methods=["GET", "POST"])
@login_required
def result(match_id):
    conn = get_db()
    with conn.transaction():
        if request.method == "POST":
            lock_player()  # Same user -> match order as account deletion and booking.
        match = match_row(match_id, lock=request.method == "POST", owner=True, admin_may=True)
        result_window(match)
        joined = players(match_id)
        score = query("SELECT * FROM match_results WHERE match_id = %s", (match_id,), one=True)
        if request.method == "GET":
            return render_template("matches/result.html", match=match, players=joined, score=score)
        expected = {"attendance_" + str(p["user_id"]) for p in joined}
        supplied = {key for key in request.form if key.startswith("attendance_")}
        if supplied != expected or any(request.form[key] not in ("attended", "no_show") for key in expected):
            raise MatchError("Record attended or no_show for every participant, and only participants.")
        attended_sides = {p["side"] for p in joined if request.form[f"attendance_{p['user_id']}"] == "attended"}
        played = attended_sides == {"home", "away"}
        home = request.form.get("home_score", "").strip()
        away = request.form.get("away_score", "").strip()
        if played:
            home = number(home, "Home score", 0, 32767)
            away = number(away, "Away score", 0, 32767)
            # Repeated submission corrects the one existing result; recorded_at remains unchanged.
            execute("""INSERT INTO match_results (match_id, home_score, away_score, recorded_by)
                       VALUES (%s, %s, %s, %s) ON CONFLICT (match_id) DO UPDATE
                       SET home_score = EXCLUDED.home_score, away_score = EXCLUDED.away_score,
                           updated_at = clock_timestamp()::timestamp""", (match_id, home, away, g.user["user_id"]))
        elif home or away:
            raise MatchError("A score requires at least one Attended player on each side. Leave scores blank to save attendance only.")
        else:
            # A correction can establish that an earlier reported score was never played.
            execute("DELETE FROM match_results WHERE match_id = %s", (match_id,))
        for p in joined:
            execute("UPDATE match_participants SET status = %s WHERE match_id = %s AND user_id = %s",
                    (request.form["attendance_" + str(p["user_id"])], match_id, p["user_id"]))
        execute("UPDATE matches SET status = 'completed' WHERE match_id = %s", (match_id,))
    conn.commit()
    if played:
        flash("Result and attendance saved.", "success")
    else:
        flash("Attendance saved. No score was recorded.", "success")
    return redirect(url_for("matches.detail", match_id=match_id))


def page_rows(statement, params):
    total = query("SELECT COUNT(*) AS n FROM (" + statement + ") listed", params, one=True)["n"]
    page, pages, offset = paging(total)
    rows = query(statement + " LIMIT %(limit)s OFFSET %(offset)s", {**params, "limit": 20, "offset": offset})
    return rows, page, pages


@bp.route("/")
def index():
    sport = request.args.get("sport", "")[:50]
    city = request.args.get("city", "")[:50]
    day = request.args.get("date", "")
    try:
        day = date.fromisoformat(day) if day else None
    except ValueError:
        flash("Use a valid date.", "error")
        day = None
    skill = request.args.get("skill", type=int)
    if skill is not None and not 1 <= skill <= 5:
        flash("Skill must be between 1 and 5.", "error")
        skill = None
    statement = """SELECT m.*, v.name AS venue_name, v.city, s.name AS sport_name,
                          (SELECT COUNT(*) FROM match_participants p WHERE p.match_id = m.match_id) AS participant_count
                   FROM matches m JOIN venues v USING (venue_id) JOIN sports s USING (sport_id)
                   WHERE m.status IN ('open', 'full') AND m.start_time > CURRENT_TIMESTAMP
                     AND (%(sport)s = '' OR s.name = %(sport)s) AND (%(city)s = '' OR v.city = %(city)s)
                     AND (%(day)s::date IS NULL OR m.start_time::date = %(day)s)
                     AND (%(skill)s::integer IS NULL OR %(skill)s BETWEEN m.min_skill AND m.max_skill)
                   ORDER BY m.start_time, m.match_id"""
    rows, page, pages = page_rows(statement, {"sport": sport, "city": city, "day": day, "skill": skill})
    sports = query("SELECT name FROM sports ORDER BY name")
    cities = query("SELECT DISTINCT city FROM venues ORDER BY city")
    return render_template("matches/list.html", rows=rows, page=page, pages=pages, heading="Upcoming matches",
                           search=True, sports=sports, cities=cities, selected_sport=sport, selected_city=city)


@bp.route("/finder")
@login_required
def finder():
    uid = g.user["user_id"]
    sports = query("""SELECT s.name FROM user_sport_profiles p JOIN sports s USING (sport_id)
                      WHERE p.user_id = %s ORDER BY s.name""", (uid,))
    sport = request.args.get("sport", "")
    if sport not in {row["name"] for row in sports}:
        sport = ""
    statement = load_query("q4_match_finder.sql").strip().rstrip(";")
    rows, page, pages = page_rows(statement, {"user_id": uid, "sport": sport})
    return render_template("matches/list.html", rows=rows, page=page, pages=pages,
                           heading="Match finder", q_number="Q-04", search=False, finder_filter=True,
                           sports=sports, selected_sport=sport)


@bp.route("/history")
@login_required
def history():
    view = request.args.get("view", "all")
    if view not in ("all", "organized", "joined"):
        view = "all"
    statement = """WITH history_matches AS (
                   SELECT m.*, v.name AS venue_name, v.city, s.name AS sport_name,
                          r.home_score, r.away_score, p.status AS attendance,
                          (m.organizer_id IS NOT DISTINCT FROM %(uid)s) AS is_organizer,
                          (m.status = 'completed' AND r.match_id IS NULL
                           AND stats.participant_count > 0 AND stats.pending_count = 0
                           AND (stats.home_attended = 0 OR stats.away_attended = 0)) AS not_played,
                          stats.participant_count, stats.pending_count
                   FROM matches m JOIN venues v USING (venue_id) JOIN sports s USING (sport_id)
                   LEFT JOIN match_results r USING (match_id)
                   LEFT JOIN match_participants p ON p.match_id = m.match_id AND p.user_id = %(uid)s
                   CROSS JOIN LATERAL (
                       SELECT COUNT(*) AS participant_count,
                              COUNT(*) FILTER (WHERE status = 'joined') AS pending_count,
                              COUNT(*) FILTER (WHERE side = 'home' AND status = 'attended') AS home_attended,
                              COUNT(*) FILTER (WHERE side = 'away' AND status = 'attended') AS away_attended
                       FROM match_participants WHERE match_id = m.match_id
                   ) stats
                   WHERE p.user_id IS NOT NULL OR m.organizer_id = %(uid)s
                   ), report_matches AS (
                   SELECT *, (is_organizer AND status IN ('open', 'full', 'completed')
                              AND CURRENT_TIMESTAMP::timestamp BETWEEN end_time AND end_time + INTERVAL '48 hours'
                              AND (pending_count > 0 OR (home_score IS NULL AND NOT not_played))) AS needs_report,
                             end_time + INTERVAL '48 hours' AS report_due_at
                   FROM history_matches
                   )
                   SELECT * FROM report_matches
                   WHERE %(view)s = 'all'
                      OR (%(view)s = 'organized' AND is_organizer)
                      OR (%(view)s = 'joined' AND NOT is_organizer)
                   ORDER BY needs_report DESC, CASE WHEN needs_report THEN report_due_at END,
                            start_time DESC, match_id DESC"""
    rows, page, pages = page_rows(statement, {"uid": g.user["user_id"], "view": view})
    add_display_status(rows)
    return render_template("matches/list.html", rows=rows, page=page, pages=pages,
                           heading="My matches and history", search=False, history_view=view)


@bp.route("/<int:match_id>")
def detail(match_id):
    match = match_row(match_id)
    venue = query("""SELECT v.*, s.name AS sport FROM venues v JOIN sports s USING (sport_id)
                     WHERE venue_id = %s""", (match["venue_id"],), one=True)
    joined = players(match_id)
    score = query("SELECT * FROM match_results WHERE match_id = %s", (match_id,), one=True)
    current = now()
    not_played = (match["status"] == "completed" and score is None and bool(joined)
                  and all(p["status"] != "joined" for p in joined)
                  and {p["side"] for p in joined if p["status"] == "attended"} != {"home", "away"})
    is_team_match = match["home_team_id"] is not None or match["away_team_id"] is not None
    # Only members of the two teams can join a team match, and only on the side of their own team.
    my_sides = ["home", "away"]
    if is_team_match:
        my_teams = query("SELECT team_id FROM team_members WHERE user_id = %s AND team_id IN (%s, %s)",
                         (g.user["user_id"], match["home_team_id"], match["away_team_id"])) if g.user else []
        mine_ids = {row["team_id"] for row in my_teams}
        my_sides = [side for side in my_sides if match[side + "_team_id"] in mine_ids]
    taken = full_side([p["side"] for p in joined], match["capacity"])
    my_sides = [side for side in my_sides if side != taken]
    no_organizer = organizer_missing(match)
    is_organizer = g.user is not None and g.user["user_id"] == match["organizer_id"]
    editable = match["status"] in ("open", "full") and match["start_time"] > current
    home_team = away_team = None
    if is_team_match:
        names = {row["team_id"]: row for row in query("SELECT team_id, name, captain_id FROM teams WHERE team_id IN (%s, %s)",
                                                      (match["home_team_id"], match["away_team_id"]))}
        home_team, away_team = names.get(match["home_team_id"]), names.get(match["away_team_id"])
    uid = g.user["user_id"] if g.user else None
    mine = any(p["user_id"] == uid for p in joined)
    # FR-15: 7 days after the end, and only while there is somebody left to rate
    can_rate = (mine and not not_played and match["status"] not in ("pending", "cancelled")
                and 0 < (current - match["end_time"]).total_seconds() <= 7 * 86400
                and query("""SELECT 1 FROM match_participants p JOIN users u USING (user_id)
                             WHERE p.match_id = %(mid)s AND u.is_active AND p.user_id <> %(uid)s
                               AND NOT EXISTS (SELECT 1 FROM player_reviews r WHERE r.match_id = p.match_id
                                               AND r.reviewer_id = %(uid)s AND r.reviewed_id = p.user_id)
                             LIMIT 1""", {"mid": match_id, "uid": uid}, one=True) is not None)
    # a team proposal is answered by the captain of the away team and withdrawn by the captain of the home team
    proposal = match["status"] == "pending" and home_team is not None and away_team is not None
    return render_template("matches/detail.html", match=match, home_team=home_team, away_team=away_team, venue=venue, players=joined, score=score,
                           is_team_match=is_team_match, my_sides=my_sides,
                           not_played=not_played,
                           display_status=status_for_display(match, current),
                           no_organizer=no_organizer, is_organizer=is_organizer,
                           # an admin manages the match while its organizer cannot
                           can_manage=is_organizer or (no_organizer and g.user is not None and g.user["role"] == "admin"),
                           mine=mine, can_rate=can_rate, proposal=proposal,
                           can_answer=proposal and uid is not None and uid == away_team["captain_id"],
                           can_withdraw=proposal and uid is not None and uid == home_team["captain_id"],
                           editable=editable, leavable=editable or match["status"] == "pending",
                           can_result=match["status"] in ("open", "full", "completed") and
                           0 <= (current - match["end_time"]).total_seconds() <= 48 * 3600)
