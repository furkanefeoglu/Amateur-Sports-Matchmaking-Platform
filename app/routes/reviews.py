"""Player reviews, admin moderation and Q-05 (owner: Baturalp Taha Yılmaz).

Requirements: FR-15 (rate players after a match, edit / delete own review), FR-21 (admin hides reviews and
messages), NFR-03, NFR-07, NFR-09 (20 rows per page).
Tables: player_reviews, matches, match_participants, users, venues, sports, messages. Raw, parameterized SQL only.

Rules enforced by the database: rating 1–5, no self-review, one review per player pair per match, and both
players must be participants of the match (composite foreign keys to match_participants).
Rules enforced here: the 7-day window (in the INSERT itself), only the author edits or deletes a review,
hidden reviews cannot be edited or deleted by their author (so a hidden review cannot be replaced), admins only
for moderation.
"""
import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import admin_required, login_required
from ..db import execute, fold, get_db, load_query, query
from ..helpers import PAGE_SIZE, is_blank, paging

bp = Blueprint("reviews", __name__)
NAV = [
    {"label": "Reviews", "endpoint": "reviews.index", "show": "user", "order": 47},
    {"label": "Top-rated (Q-05)", "endpoint": "reviews.top_rated", "show": "all", "order": 65},
    {"label": "Reviews (admin)", "endpoint": "reviews.admin_reviews", "show": "admin", "order": 85},
    {"label": "Messages (admin)", "endpoint": "reviews.admin_messages", "show": "admin", "order": 86},
]
COMMENT_MAX = 500   # VARCHAR(500) in 11_player_reviews.sql
INT_MAX = 2_147_483_647
# a match can be reviewed when it was played (not pending / cancelled) and ended at most 7 days ago
REVIEWABLE = """m.status NOT IN ('pending', 'cancelled')
                AND m.end_time < NOW()
                AND m.end_time >= NOW() - INTERVAL '7 days'
                -- not when the attendance shows that the match was not played (nobody came on one side)
                AND (EXISTS (SELECT 1 FROM match_participants a
                             WHERE a.match_id = m.match_id AND a.status = 'joined')
                     OR (SELECT COUNT(DISTINCT a.side) FROM match_participants a
                         WHERE a.match_id = m.match_id AND a.status = 'attended') = 2)"""


def form_id(name):
    value = request.form.get(name, type=int)
    return value if value is not None and 1 <= value <= INT_MAX else None


def read_review_form():
    """Returns (rating, comment, error). Non-numeric or out-of-range ratings never reach the database."""
    rating = request.form.get("rating", type=int)
    comment = request.form.get("comment", "").replace("\r\n", "\n").strip()
    if is_blank(comment):
        comment = None
    if rating is None or not 1 <= rating <= 5:
        return None, None, "Choose a rating between 1 and 5."
    if comment and len(comment) > COMMENT_MAX:
        return None, None, f"The comment can be at most {COMMENT_MAX} characters."
    return rating, comment, None


def like(text):
    """Escape % and _ so that a search term is matched as plain text by LIKE."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---------- Read: players to rate and my reviews ----------

@bp.route("/reviews")
@login_required
def index():
    uid = g.user["user_id"]
    # other participants of my recent matches that I have not reviewed yet, 20 per page
    to_rate_from = f"""FROM match_participants me
            JOIN matches m ON m.match_id = me.match_id
            JOIN venues v  ON v.venue_id = m.venue_id
            JOIN sports s  ON s.sport_id = v.sport_id
            JOIN match_participants o ON o.match_id = m.match_id AND o.user_id <> me.user_id
            JOIN users u   ON u.user_id = o.user_id
            WHERE me.user_id = %s AND u.is_active AND {REVIEWABLE}
              AND NOT EXISTS (SELECT 1 FROM player_reviews r
                              WHERE r.match_id = m.match_id AND r.reviewer_id = me.user_id
                                AND r.reviewed_id = o.user_id)"""
    to_rate_total = query(f"SELECT COUNT(*) AS n {to_rate_from}", (uid,), one=True)["n"]
    tpage, tpages, toffset = paging(to_rate_total, "tpage")
    to_rate = query(
        f"""SELECT m.match_id, m.title, m.end_time, s.name AS sport, u.user_id, u.username, u.full_name, o.side
            {to_rate_from}
            ORDER BY m.end_time DESC, m.match_id, u.username
            LIMIT %s OFFSET %s""", (uid, PAGE_SIZE, toffset))
    total = query("SELECT COUNT(*) AS n FROM player_reviews WHERE reviewer_id = %s", (uid,), one=True)["n"]
    page, pages, offset = paging(total)
    mine = query(
        f"""SELECT r.review_id, r.rating, r.comment, r.is_hidden, r.created_at,
                   u.user_id, u.username, u.is_active, m.match_id, m.title,
                   ({REVIEWABLE}) AS editable
            FROM player_reviews r
            JOIN users u   ON u.user_id = r.reviewed_id
            JOIN matches m ON m.match_id = r.match_id
            WHERE r.reviewer_id = %s
            ORDER BY r.created_at DESC, r.review_id DESC
            LIMIT %s OFFSET %s""", (uid, PAGE_SIZE, offset))
    return render_template("reviews/index.html", to_rate=to_rate, to_rate_total=to_rate_total, tpage=tpage,
                           tpages=tpages, mine=mine, total=total, page=page, pages=pages)


# ---------- Create: rate a player ----------

def _why_not_reviewable(match_id):
    m = query(
        """SELECT status, end_time < NOW() AS ended, end_time >= NOW() - INTERVAL '7 days' AS recent
           FROM matches WHERE match_id = %s""", (match_id,), one=True)
    if m is None:
        return "Match not found."
    if m["status"] in ("pending", "cancelled"):
        return "This match was not played, so its players cannot be rated."
    if not m["ended"]:
        return "You can rate players after the match has ended."
    if m["recent"]:  # ended in the last 7 days, so the attendance is the reason
        return "This match was not played, so its players cannot be rated."
    return "The 7-day review period for this match has ended."


@bp.route("/reviews/new", methods=["POST"])
@login_required
def create():
    uid = g.user["user_id"]
    match_id, reviewed_id = form_id("match_id"), form_id("reviewed_id")
    rating, comment, error = read_review_form()
    if match_id is None or reviewed_id is None:
        flash("Choose a match and a player.", "error")
    elif error:
        flash(error, "error")
    elif reviewed_id == uid:
        flash("You cannot rate yourself.", "error")
    elif query("SELECT 1 FROM users WHERE user_id = %s AND NOT is_active", (reviewed_id,), one=True):
        flash("This player's account is suspended, so they cannot be rated.", "error")
    else:
        try:
            # the row is inserted only if the match is reviewable (7-day window); the foreign keys
            # reject a reviewer or a reviewed player who did not take part in the match
            cur = execute(
                f"""INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, comment)
                    SELECT m.match_id, %s, %s, %s, %s
                    FROM matches m
                    WHERE m.match_id = %s AND {REVIEWABLE}""",
                (uid, reviewed_id, rating, comment, match_id))
            if cur.rowcount == 0:
                flash(_why_not_reviewable(match_id), "error")
            else:
                get_db().commit()
                flash("Thank you, your review has been saved.", "success")
        except psycopg.errors.UniqueViolation:
            get_db().rollback()
            flash("You have already rated this player for this match. You can edit your review below.", "error")
        except psycopg.errors.ForeignKeyViolation:
            get_db().rollback()
            played = query("SELECT 1 FROM match_participants WHERE match_id = %s AND user_id = %s",
                           (match_id, uid), one=True)
            flash("You can only rate players of matches you took part in." if played is None
                  else "This player did not take part in the match.", "error")
        except psycopg.errors.CheckViolation:  # reviewer_id <> reviewed_id
            get_db().rollback()
            flash("You cannot rate yourself.", "error")
    return redirect(url_for("reviews.index"))


# ---------- Update / delete: own review ----------

def _own_review(review_id):
    r = query(
        f"""SELECT r.review_id, r.match_id, r.reviewer_id, r.rating, r.comment, r.is_hidden, u.username, m.title,
                   ({REVIEWABLE}) AS editable
            FROM player_reviews r
            JOIN users u   ON u.user_id = r.reviewed_id
            JOIN matches m ON m.match_id = r.match_id
            WHERE r.review_id = %s""", (review_id,), one=True)
    if r is None:
        abort(404)
    if r["reviewer_id"] != g.user["user_id"]:
        abort(403)
    return r


@bp.route("/reviews/<int:review_id>/edit", methods=["GET", "POST"])
@login_required
def edit(review_id):
    review = _own_review(review_id)
    if review["is_hidden"]:
        flash("This review was hidden by an administrator and cannot be changed.", "error")
        return redirect(url_for("reviews.index"))
    if not review["editable"]:
        flash("This review cannot be changed. " + _why_not_reviewable(review["match_id"]), "error")
        return redirect(url_for("reviews.index"))
    if request.method == "POST":
        rating, comment, error = read_review_form()
        if error:
            flash(error, "error")
            review = {**review, "rating": request.form.get("rating"), "comment": request.form.get("comment")}
        else:
            execute("""UPDATE player_reviews SET rating = %s, comment = %s
                       WHERE review_id = %s AND reviewer_id = %s AND NOT is_hidden""",
                    (rating, comment, review_id, g.user["user_id"]))
            get_db().commit()
            flash("Review updated.", "success")
            return redirect(url_for("reviews.index"))
    return render_template("reviews/edit.html", review=review)


@bp.route("/reviews/<int:review_id>/delete", methods=["POST"])
@login_required
def delete(review_id):
    review = _own_review(review_id)
    if review["is_hidden"]:
        # deleting would free the UNIQUE (match, reviewer, reviewed) slot and allow a new review
        flash("This review was hidden by an administrator and cannot be deleted.", "error")
    else:
        execute("DELETE FROM player_reviews WHERE review_id = %s AND reviewer_id = %s AND NOT is_hidden",
                (review_id, g.user["user_id"]))
        get_db().commit()
        flash("Review deleted.", "success")
    return redirect(url_for("reviews.index"))


# ---------- Read: a player's visible reviews ----------

@bp.route("/players/<int:user_id>/reviews")
def player_reviews(user_id):
    user = query("SELECT user_id, username, full_name, is_active FROM users WHERE user_id = %s", (user_id,), one=True)
    is_admin = g.user is not None and g.user["role"] == "admin"
    if user is None or (not user["is_active"] and not is_admin):
        abort(404)
    # hidden reviews are neither listed nor counted (FR-21); idx_player_reviews_reviewed
    summary = query("""SELECT COUNT(*) AS n, ROUND(AVG(rating), 2) AS avg
                       FROM player_reviews WHERE reviewed_id = %s AND NOT is_hidden""", (user_id,), one=True)
    page, pages, offset = paging(summary["n"])
    rows = query(
        """SELECT w.user_id AS reviewer_id, w.username, w.is_active, r.rating, r.comment, r.created_at,
                  m.match_id, m.title, s.name AS sport
           FROM player_reviews r
           JOIN users w   ON w.user_id = r.reviewer_id
           JOIN matches m ON m.match_id = r.match_id
           JOIN venues v  ON v.venue_id = m.venue_id
           JOIN sports s  ON s.sport_id = v.sport_id
           WHERE r.reviewed_id = %s AND NOT r.is_hidden
           ORDER BY r.created_at DESC, r.review_id DESC
           LIMIT %s OFFSET %s""", (user_id, PAGE_SIZE, offset))
    by_sport = query(
        """SELECT s.name AS sport, COUNT(*) AS n, ROUND(AVG(r.rating), 2) AS avg
           FROM player_reviews r
           JOIN matches m ON m.match_id = r.match_id
           JOIN venues v  ON v.venue_id = m.venue_id
           JOIN sports s  ON s.sport_id = v.sport_id
           WHERE r.reviewed_id = %s AND NOT r.is_hidden
           GROUP BY s.name ORDER BY s.name""", (user_id,))
    return render_template("reviews/player.html", user=user, summary=summary, rows=rows, by_sport=by_sport,
                           page=page, pages=pages)


# ---------- Q-05: top-rated players ----------

@bp.route("/reports/top-rated")
def top_rated():
    """Q-05: per sport, players with at least 3 visible reviews whose average is above the sport's average."""
    rows = query(load_query("q5_top_rated_players.sql"))
    sports = sorted({r["sport"] for r in rows})
    sport = request.args.get("sport", "")
    if sport in sports:
        rows = [r for r in rows if r["sport"] == sport]
    else:
        sport = ""
    total = len(rows)
    page, pages, offset = paging(total)  # after the full SQL calculation, so the averages stay correct
    rows = rows[offset:offset + PAGE_SIZE]
    # a captain can invite a player to a team of that sport which they are not in and have no open request with
    my_teams = query("""SELECT t.team_id, s.name AS sport,
                               ARRAY(SELECT user_id FROM team_members m WHERE m.team_id = t.team_id UNION
                                     SELECT user_id FROM team_requests r
                                     WHERE r.team_id = t.team_id AND r.status = 'pending') AS taken
                        FROM teams t JOIN sports s USING (sport_id)
                        WHERE t.captain_id = %s ORDER BY t.name""", (g.user["user_id"],)) if g.user else []
    for r in rows:
        r["invite_team"] = next((t["team_id"] for t in my_teams
                                 if t["sport"] == r["sport"] and r["user_id"] not in t["taken"]), None)
    return render_template("reviews/top_rated.html", rows=rows, sports=sports, sport=sport, captain=bool(my_teams),
                           total=total, page=page, pages=pages)


# ---------- Admin: hide / unhide reviews and messages (FR-21) ----------

def _filters():
    search = request.args.get("q", "").strip()[:100]
    state = request.args.get("state", "")
    return search, state if state in ("hidden", "visible") else ""


@bp.route("/admin/reviews")
@admin_required
def admin_reviews():
    search, state = _filters()
    params = {"q": like(search), "state": state}
    where = f"""FROM player_reviews r
               JOIN users w ON w.user_id = r.reviewer_id
               JOIN users d ON d.user_id = r.reviewed_id
               WHERE ({fold("w.username")} LIKE {fold("%(q)s")} OR {fold("d.username")} LIKE {fold("%(q)s")}
                      OR {fold("COALESCE(r.comment, '')")} LIKE {fold("%(q)s")})
                 AND (%(state)s = '' OR (%(state)s = 'hidden') = r.is_hidden)"""
    total = query(f"SELECT COUNT(*) AS n {where}", params, one=True)["n"]
    page, pages, offset = paging(total)
    rows = query(
        f"""SELECT r.review_id, w.username AS reviewer, d.username AS reviewed, r.rating, r.comment,
                   r.is_hidden, r.created_at
            {where}
            ORDER BY r.created_at DESC, r.review_id DESC
            LIMIT %(limit)s OFFSET %(offset)s""", {**params, "limit": PAGE_SIZE, "offset": offset})
    return render_template("reviews/admin_reviews.html", rows=rows, total=total, page=page, pages=pages,
                           search=search, state=state)


def _set_hidden(table, key, item_id, label):
    value = request.form.get("hidden")
    if value not in ("0", "1"):
        flash("Invalid action.", "error")
        return
    hidden = value == "1"
    # table and key come from the two fixed calls below, never from user input
    cur = execute(f"UPDATE {table} SET is_hidden = %s WHERE {key} = %s RETURNING {key}", (hidden, item_id))
    if cur.fetchone() is None:
        abort(404)
    get_db().commit()
    flash(f"{label} #{item_id} is now {'hidden' if hidden else 'visible'}.", "success")


@bp.route("/admin/reviews/<int:review_id>/hidden", methods=["POST"])
@admin_required
def set_review_hidden(review_id):
    _set_hidden("player_reviews", "review_id", review_id, "Review")
    return redirect(url_for("reviews.admin_reviews", q=request.args.get("q", ""), state=request.args.get("state", ""),
                            page=request.args.get("page", 1, type=int)))


@bp.route("/admin/messages")
@admin_required
def admin_messages():
    search, state = _filters()
    params = {"q": like(search), "state": state}
    # messages outlive their sender and recipient (sender_id / recipient_id become NULL, the original_* numbers
    # stay), so both users are LEFT JOINed: a deleted account's message must still be moderated
    where = f"""FROM messages msg
               LEFT JOIN users snd  ON snd.user_id = msg.sender_id
               LEFT JOIN matches m  ON m.match_id = msg.match_id
               LEFT JOIN teams t    ON t.team_id = msg.team_id
               LEFT JOIN users rcp  ON rcp.user_id = msg.recipient_id
               WHERE ({fold("COALESCE(snd.username, 'Deleted user #' || msg.original_sender_id)")} LIKE {fold("%(q)s")}
                      OR {fold("msg.body")} LIKE {fold("%(q)s")})
                 AND (%(state)s = '' OR (%(state)s = 'hidden') = msg.is_hidden)"""
    total = query(f"SELECT COUNT(*) AS n {where}", params, one=True)["n"]
    page, pages, offset = paging(total)
    rows = query(
        f"""SELECT msg.message_id, COALESCE(snd.username, 'Deleted user #' || msg.original_sender_id) AS sender,
                   msg.body, msg.is_hidden, msg.sent_at,
                   CASE WHEN msg.match_id IS NOT NULL THEN 'Match: ' || m.title
                        WHEN msg.team_id IS NOT NULL THEN 'Team: ' || t.name
                        ELSE 'To ' || COALESCE(rcp.username, 'deleted user #' || msg.original_recipient_id) END AS target
            {where}
            ORDER BY msg.sent_at DESC, msg.message_id DESC
            LIMIT %(limit)s OFFSET %(offset)s""", {**params, "limit": PAGE_SIZE, "offset": offset})
    return render_template("reviews/admin_messages.html", rows=rows, total=total, page=page, pages=pages,
                           search=search, state=state)


@bp.route("/admin/messages/<int:message_id>/hidden", methods=["POST"])
@admin_required
def set_message_hidden(message_id):
    _set_hidden("messages", "message_id", message_id, "Message")
    return redirect(url_for("reviews.admin_messages", q=request.args.get("q", ""), state=request.args.get("state", ""),
                            page=request.args.get("page", 1, type=int)))
