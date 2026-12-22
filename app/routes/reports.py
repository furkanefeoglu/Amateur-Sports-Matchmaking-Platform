"""Complex query pages. The SQL is read from sql/queries so the files there are the single source."""
from flask import Blueprint, render_template, request

from ..db import load_query, query
from ..helpers import PAGE_SIZE, paging

bp = Blueprint("reports", __name__, url_prefix="/reports")
NAV = [{"label": "Active players (Q-01)", "endpoint": "reports.active_players", "show": "all", "order": 60}]


@bp.route("/active-players")
def active_players():
    """Q-01 (Furkan Efeoğlu): players who attended at least 3 matches of a sport in the last 30 days."""
    sports = query("SELECT sport_id, name FROM sports ORDER BY name")
    sport_id = request.args.get("sport_id", type=int) or (sports[0]["sport_id"] if sports else None)
    rows = query(load_query("q1_active_players.sql"), {"sport_id": sport_id}) if sport_id else []
    page, pages, offset = paging(len(rows))  # after the full SQL calculation, so the ranks stay correct
    rows, total = rows[offset:offset + PAGE_SIZE], len(rows)
    # Q-01 lists user names, which are unique; the numbers are only needed for the profile links
    ids = {r["username"]: r["user_id"] for r in query("SELECT user_id, username FROM users WHERE username = ANY(%s)",
                                                      ([r["username"] for r in rows],))}
    return render_template("reports/active_players.html", rows=rows, ids=ids, sports=sports, sport_id=sport_id,
                           total=total, page=page, pages=pages, offset=offset)
