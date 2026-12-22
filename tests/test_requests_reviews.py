"""Edge-case tests for team_requests, player_reviews, admin moderation (FR-21), Q-05, NFR-05 and NFR-07.
Owner: Baturalp Taha Yılmaz

    python tests/test_requests_reviews.py

Like tests/test_users_auth.py, the tests build a separate database (<your database>_test) with the tables and
sample data, so your own database is not touched. Every check prints PASS or FAIL; the exit code is 1 if any
check fails.
"""
import os
import re
import sys
import time
from html import unescape
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "sql" / "seed"))

load_dotenv(ROOT / ".env")
base_url = os.environ["DATABASE_URL"]
info = psycopg.conninfo.conninfo_to_dict(base_url)
info["dbname"] = info["dbname"] + "_test"
TEST_URL = psycopg.conninfo.make_conninfo(**info)
os.environ["DATABASE_URL"] = TEST_URL

import setup_db  # noqa: E402
import seed  # noqa: E402

setup_db.create_database_if_missing(TEST_URL)
setup_db.create_tables(TEST_URL)
with psycopg.connect(TEST_URL) as _c:
    seed.seed(_c)

from app import create_app  # noqa: E402

app = create_app()
app.debug = True
app.logger.disabled = True
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def sql(statement, params=None):
    with psycopg.connect(TEST_URL) as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else cur.rowcount


def one(statement, params=None):
    rows = sql(statement, params)
    return rows[0][0] if rows else None


def sql_error(statement, params=None):
    """Run a statement that should be rejected; return the error class name (or None if it was accepted)."""
    try:
        with psycopg.connect(TEST_URL) as conn:
            conn.execute(statement, params)
            conn.rollback()
        return None
    except psycopg.Error as e:
        return type(e).__name__


def flashes(resp):
    return " ".join(m for _, m in re.findall(r'class="flash (\w+)">([^<]*)', resp.get_data(as_text=True)))


def client(username=None):
    c = app.test_client()
    if username:
        r = c.post("/login", data={"username": username, "password": "password123"}, follow_redirects=True)
        assert "Log out" in r.get_data(as_text=True), f"login failed for {username}"
    return c


# ---------------------------------------------------------------- fixtures
# Our own players, team and matches, so the checks do not depend on the random sample data.
PW = generate_password_hash("password123")
ids = {}
for name in ("t.captain", "t.player1", "t.player2", "t.player3", "t.player4"):
    ids[name] = one("""INSERT INTO users (username, email, password_hash, full_name, city)
                       VALUES (%s, %s, %s, %s, 'İstanbul') RETURNING user_id""",
                    (name, name + "@example.com", PW, name.title()))
CAP, P1, P2, P3, P4 = (ids[n] for n in ("t.captain", "t.player1", "t.player2", "t.player3", "t.player4"))
with psycopg.connect(TEST_URL) as conn:  # the captain must be a member (deferred FK): one transaction
    sport_id, venue_id = conn.execute("SELECT sport_id, venue_id FROM venues ORDER BY venue_id LIMIT 1").fetchone()
    TEAM = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                           VALUES (%s, %s, 'Test Lions', 'İstanbul') RETURNING team_id""",
                        (sport_id, CAP)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (TEAM, CAP))


def add_match(title, start_sql, status, players):
    """A 1-hour match at 03:07 + offset (no sample match is at night, so the venue is free)."""
    mid = one(f"""INSERT INTO matches (venue_id, organizer_id, title, start_time, end_time, capacity,
                                       min_skill, max_skill, status)
                  VALUES (%s, %s, %s, {start_sql}, {start_sql} + INTERVAL '1 hour', 10, 1, 5, %s)
                  RETURNING match_id""", (venue_id, CAP, title, status))
    for i, uid in enumerate(players):
        sql("""INSERT INTO match_participants (match_id, user_id, side, status)
               VALUES (%s, %s, %s, %s)""",
            (mid, uid, "home" if i % 2 == 0 else "away", "attended" if status == "completed" else "joined"))
    return mid


DAY = "date_trunc('day', NOW()) + INTERVAL '3 hours 7 minutes'"
RECENT = add_match("Test recent match", f"{DAY} - INTERVAL '2 days'", "completed", [CAP, P1, P2])
OLD = add_match("Test old match", f"{DAY} - INTERVAL '10 days'", "completed", [CAP, P1, P2])
FUTURE = add_match("Test future match", f"{DAY} + INTERVAL '3 days'", "open", [CAP, P1, P2])
CANCELLED = add_match("Test cancelled match", f"{DAY} - INTERVAL '3 days'", "cancelled", [CAP, P1, P2])


def req(user_id, status="pending"):
    return sql("""SELECT request_id, request_type, status, responded_at FROM team_requests
                  WHERE team_id = %s AND user_id = %s AND status = %s ORDER BY request_id""",
               (TEAM, user_id, status))


def is_member(user_id):
    return one("SELECT COUNT(*) FROM team_members WHERE team_id = %s AND user_id = %s", (TEAM, user_id)) == 1


# ---------------------------------------------------------------- database constraints
print("\n== Database constraints (team_requests, player_reviews)")
check("request type other than join / invite is rejected", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type) VALUES (%s, %s, 'transfer')", (TEAM, P4))
      == "CheckViolation")
check("unknown status is rejected", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type, status) VALUES (%s, %s, 'join', 'maybe')", (TEAM, P4))
      == "CheckViolation")
check("an answered request without a response time is rejected", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type, status) VALUES (%s, %s, 'join', 'accepted')", (TEAM, P4))
      == "CheckViolation")
check("a pending request with a response time is rejected", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type, responded_at) VALUES (%s, %s, 'join', NOW())", (TEAM, P4))
      == "CheckViolation")
check("an answer earlier than the request is rejected", sql_error(
    """INSERT INTO team_requests (team_id, user_id, request_type, status, created_at, responded_at)
       VALUES (%s, %s, 'join', 'rejected', NOW(), NOW() - INTERVAL '1 day')""", (TEAM, P4)) == "CheckViolation")
check("a second pending request for the same team and player is rejected (partial unique index)", sql_error(
    f"""INSERT INTO team_requests (team_id, user_id, request_type) VALUES ({TEAM}, {P4}, 'join');
        INSERT INTO team_requests (team_id, user_id, request_type) VALUES ({TEAM}, {P4}, 'invite')""")
      == "UniqueViolation")
check("answered requests may repeat (history is kept)", sql_error(
    """INSERT INTO team_requests (team_id, user_id, request_type, status, responded_at)
       VALUES (%s, %s, 'join', 'rejected', NOW()), (%s, %s, 'join', 'rejected', NOW())""",
    (TEAM, P4, TEAM, P4)) is None)
check("a request for a nonexistent team is rejected (FK)", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type) VALUES (999999, %s, 'join')", (P4,))
      == "ForeignKeyViolation")
check("message longer than 300 characters is rejected", sql_error(
    "INSERT INTO team_requests (team_id, user_id, request_type, message) VALUES (%s, %s, 'join', %s)",
    (TEAM, P4, "x" * 301)) == "StringDataRightTruncation")
for bad in (0, 6):
    check(f"rating {bad} is rejected", sql_error(
        "INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES (%s, %s, %s, %s)",
        (RECENT, P1, P2, bad)) == "CheckViolation")
check("self-review is rejected", sql_error(
    "INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES (%s, %s, %s, 4)",
    (RECENT, P1, P1)) == "CheckViolation")
check("reviewing a player who was not in the match is rejected (composite FK)", sql_error(
    "INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES (%s, %s, %s, 4)",
    (RECENT, P1, P3)) == "ForeignKeyViolation")
check("a reviewer who was not in the match is rejected (composite FK)", sql_error(
    "INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES (%s, %s, %s, 4)",
    (RECENT, P3, P1)) == "ForeignKeyViolation")
check("a second review of the same pair in the same match is rejected", sql_error(
    f"""INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES ({RECENT}, {P1}, {P2}, 4);
        INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating) VALUES ({RECENT}, {P1}, {P2}, 5)""")
      == "UniqueViolation")
check("comment longer than 500 characters is rejected", sql_error(
    "INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, comment) VALUES (%s, %s, %s, 4, %s)",
    (RECENT, P1, P2, "x" * 501)) == "StringDataRightTruncation")
sql("DELETE FROM team_requests WHERE user_id = %s", (P4,))  # undo the accepted history rows above

# ---------------------------------------------------------------- permissions
print("\n== Logged-out users and permissions")
guest = client()
for path in ("/requests/", "/reviews"):
    check(f"guest is sent to the login page from {path}", guest.get(path).status_code == 302)
for path, data in (("/requests/apply", {"team_id": TEAM}), ("/reviews/new", {"match_id": RECENT, "reviewed_id": P2, "rating": 4})):
    guest.post(path, data=data)
check("guest POSTs change nothing", one("SELECT COUNT(*) FROM team_requests WHERE team_id = %s", (TEAM,)) == 0 and one(
    "SELECT COUNT(*) FROM player_reviews WHERE match_id = %s", (RECENT,)) == 0)
pc = client("t.player1")
for path in ("/admin/reviews", "/admin/messages"):
    check(f"a regular user gets 403 on {path}", pc.get(path).status_code == 403)
check("a regular user cannot hide a review (403)",
      pc.post("/admin/reviews/1/hidden", data={"hidden": "1"}).status_code == 403)
check("a regular user cannot hide a message (403)",
      pc.post("/admin/messages/1/hidden", data={"hidden": "1"}).status_code == 403)

# ---------------------------------------------------------------- apply
print("\n== Apply to a team (FR-13)")
cc = client("t.captain")
p2c, p3c, p4c = client("t.player2"), client("t.player3"), client("t.player4")
r = pc.post("/requests/apply", data={"team_id": TEAM, "message": "  Kaleci olarak oynarım.  "}, follow_redirects=True)
rows = req(P1)
check("a player can apply", len(rows) == 1 and rows[0][1] == "join" and rows[0][3] is None, flashes(r))
check("the message is saved trimmed",
      one("SELECT message FROM team_requests WHERE team_id = %s AND user_id = %s", (TEAM, P1)) == "Kaleci olarak oynarım.")
r = pc.post("/requests/apply", data={"team_id": TEAM}, follow_redirects=True)
check("applying twice is refused with a message", len(req(P1)) == 1 and "already a pending" in flashes(r), flashes(r))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "t.player1"}, follow_redirects=True)
check("inviting a player who already applied is refused", len(req(P1)) == 1 and "already" in flashes(r), flashes(r))
r = cc.post("/requests/apply", data={"team_id": TEAM}, follow_redirects=True)
check("the captain cannot apply to their own team", not req(CAP) and "already a member" in flashes(r), flashes(r))
for bad in ("abc", "", "-3", "99999999999999999999", "999999"):
    r = p4c.post("/requests/apply", data={"team_id": bad}, follow_redirects=True)
    check(f"team_id {bad!r} gives a message, not an error", r.status_code == 200 and "Choose a team" in flashes(r),
          f"{r.status_code} {flashes(r)}")
r = p4c.post("/requests/apply", data={"team_id": TEAM, "message": "x" * 301}, follow_redirects=True)
check("a message over 300 characters is refused", not req(P4) and "300" in flashes(r), flashes(r))
r = p4c.post("/requests/apply", data={"team_id": TEAM, "message": "   "}, follow_redirects=True)
check("a blank message is stored as NULL",
      one("SELECT message IS NULL FROM team_requests WHERE team_id = %s AND user_id = %s AND status = 'pending'",
          (TEAM, P4)) is True)

# ---------------------------------------------------------------- invite
print("\n== Invite a player (FR-13)")
r = p2c.post("/requests/invite", data={"team_id": TEAM, "username": "t.player3"})
check("a player who is not the captain cannot invite (403)", r.status_code == 403 and not req(P3))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "nobody.here"}, follow_redirects=True)
check("inviting an unknown username is refused", "No player" in flashes(r), flashes(r))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "t.captain"}, follow_redirects=True)
check("the captain cannot invite themselves", not req(CAP) and "already a member" in flashes(r), flashes(r))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "T.PLAYER2", "message": "Gel!"}, follow_redirects=True)
check("username lookup ignores case", len(req(P2)) == 1 and req(P2)[0][1] == "invite", flashes(r))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "t.player2"}, follow_redirects=True)
check("inviting the same player twice is refused", len(req(P2)) == 1 and "already invited" in flashes(r), flashes(r))
r = p2c.post("/requests/apply", data={"team_id": TEAM}, follow_redirects=True)
check("applying while an invitation is waiting points to the invitation",
      len(req(P2)) == 1 and "already invited" in flashes(r), flashes(r))
sql("UPDATE users SET is_active = FALSE WHERE user_id = %s", (P3,))
r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "t.player3"}, follow_redirects=True)
check("a suspended player cannot be invited", not req(P3) and "suspended" in flashes(r), flashes(r))
sql("UPDATE users SET is_active = TRUE WHERE user_id = %s", (P3,))
r = cc.post("/requests/invite", data={"team_id": "x", "username": "t.player3"}, follow_redirects=True)
check("a non-numeric team id gives a message", r.status_code == 200 and not req(P3), flashes(r))

# ---------------------------------------------------------------- accept / reject / withdraw
print("\n== Accept, reject and withdraw (FR-14)")
p1_req = req(P1)[0][0]
p2_inv = req(P2)[0][0]
check("the applicant cannot accept their own request (403)", pc.post(f"/requests/{p1_req}/accept").status_code == 403)
check("another player cannot accept it (403)", p3c.post(f"/requests/{p1_req}/accept").status_code == 403)
check("the captain cannot accept an invitation for the player (403)",
      cc.post(f"/requests/{p2_inv}/accept").status_code == 403)
check("the invited player cannot withdraw the captain's invitation (403)",
      p2c.post(f"/requests/{p2_inv}/withdraw").status_code == 403)
check("the captain cannot withdraw a player's request (403)", cc.post(f"/requests/{p1_req}/withdraw").status_code == 403)
check("still pending and nobody added after refused actions", len(req(P1)) == 1 and not is_member(P1))

r = cc.post(f"/requests/{p1_req}/accept", follow_redirects=True)
acc = req(P1, "accepted")
check("the captain accepts: request accepted and player added in one step",
      len(acc) == 1 and acc[0][3] is not None and is_member(P1), flashes(r))
r = cc.post(f"/requests/{p1_req}/accept", follow_redirects=True)
check("accepting twice is refused, no second membership",
      "already accepted" in flashes(r) and one("SELECT COUNT(*) FROM team_members WHERE team_id = %s AND user_id = %s",
                                               (TEAM, P1)) == 1, flashes(r))
r = cc.post(f"/requests/{p1_req}/reject", follow_redirects=True)
check("an accepted request cannot be rejected afterwards", len(req(P1, "accepted")) == 1 and "already" in flashes(r))
r = pc.post("/requests/apply", data={"team_id": TEAM}, follow_redirects=True)
check("a member cannot apply again", len(req(P1)) == 0 and "already a member" in flashes(r), flashes(r))

r = p2c.post(f"/requests/{p2_inv}/accept", follow_redirects=True)
check("the invited player accepts the invitation and joins", is_member(P2) and len(req(P2, "accepted")) == 1, flashes(r))

r = cc.post("/requests/invite", data={"team_id": TEAM, "username": "t.player3"}, follow_redirects=True)
p3_inv = req(P3)[0][0]
r = cc.post(f"/requests/{p3_inv}/withdraw", follow_redirects=True)
check("the captain withdraws an invitation (status cancelled, time saved)",
      len(req(P3, "cancelled")) == 1 and req(P3, "cancelled")[0][3] is not None, flashes(r))
r = p3c.post(f"/requests/{p3_inv}/accept", follow_redirects=True)
check("a withdrawn invitation cannot be accepted", not is_member(P3) and "withdrawn" in flashes(r), flashes(r))

p3c.post("/requests/apply", data={"team_id": TEAM})
p3_req = req(P3)[0][0]
r = cc.post(f"/requests/{p3_req}/reject", follow_redirects=True)
check("the captain rejects a request", len(req(P3, "rejected")) == 1 and not is_member(P3), flashes(r))
r = p3c.post("/requests/apply", data={"team_id": TEAM}, follow_redirects=True)
check("after a rejection the player may apply again", len(req(P3)) == 1, flashes(r))
p3_req = req(P3)[0][0]
r = p3c.post(f"/requests/{p3_req}/withdraw", follow_redirects=True)
check("the player withdraws their own request", len(req(P3)) == 0 and len(req(P3, "cancelled")) == 2, flashes(r))
r = cc.post(f"/requests/{p3_req}/accept", follow_redirects=True)
check("a withdrawn request cannot be accepted", not is_member(P3) and "withdrawn" in flashes(r), flashes(r))

p4_req = req(P4)[0][0]
sql("UPDATE users SET is_active = FALSE WHERE user_id = %s", (P4,))
r = cc.post(f"/requests/{p4_req}/accept", follow_redirects=True)
check("a suspended player's request cannot be accepted", not is_member(P4) and "suspended" in flashes(r), flashes(r))
sql("UPDATE users SET is_active = TRUE WHERE user_id = %s", (P4,))
sql("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (TEAM, P4))  # joined some other way meanwhile
r = cc.post(f"/requests/{p4_req}/accept", follow_redirects=True)
check("accepting a request of someone who is already a member is refused, no error",
      r.status_code == 200 and len(req(P4)) == 1 and "already a member" in flashes(r), flashes(r))
r = cc.post(f"/requests/{p4_req}/reject", follow_redirects=True)
check("that request can still be rejected", len(req(P4)) == 0)
sql("DELETE FROM team_members WHERE team_id = %s AND user_id = %s", (TEAM, P4))

for rid in (999999, 99999999999):
    check(f"request id {rid} gives 404", cc.post(f"/requests/{rid}/accept").status_code == 404)
check("GET on an action URL is not allowed (405)", cc.get(f"/requests/{p1_req}/accept").status_code == 405)
for page in ("1", "-5", "abc", "99999999999999999999999"):
    check(f"inbox page={page} loads", cc.get(f"/requests/?page={page}").status_code == 200)
html = cc.get("/requests/").get_data(as_text=True)
check("the captain sees the history of the team", "Test Lions" in html and "History" in html)

# ---------------------------------------------------------------- reviews: create
print("\n== Rate a player (FR-15)")
def reviews(match_id, a, b):
    return sql("SELECT review_id, rating, comment, is_hidden FROM player_reviews WHERE match_id = %s "
               "AND reviewer_id = %s AND reviewed_id = %s", (match_id, a, b))


html = pc.get("/reviews").get_data(as_text=True)
check("the players of my recent match are listed to rate", "Test recent match" in html and "t.player2" in html)
check("old, future and cancelled matches are not listed",
      not any(t in html for t in ("Test old match", "Test future match", "Test cancelled match")))
r = pc.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": P2, "rating": "4", "comment": " İyi pas. "},
            follow_redirects=True)
rv = reviews(RECENT, P1, P2)
check("a participant rates another participant", len(rv) == 1 and rv[0][1] == 4 and rv[0][2] == "İyi pas.", flashes(r))
check("a rated player disappears from the to-rate list",
      "t.player2" not in pc.get("/reviews").get_data(as_text=True).split("Reviews I have given")[0])
r = pc.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": P2, "rating": "5"}, follow_redirects=True)
check("rating the same player twice is refused", len(reviews(RECENT, P1, P2)) == 1 and "already rated" in flashes(r),
      flashes(r))
r = pc.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": P1, "rating": "5"}, follow_redirects=True)
check("rating yourself is refused", not reviews(RECENT, P1, P1) and "yourself" in flashes(r), flashes(r))
r = pc.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": P3, "rating": "5"}, follow_redirects=True)
check("rating someone who was not in the match is refused",
      not reviews(RECENT, P1, P3) and "did not take part" in flashes(r), flashes(r))
r = p3c.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": P1, "rating": "1"}, follow_redirects=True)
check("a player who was not in the match cannot rate", not reviews(RECENT, P3, P1) and "took part" in flashes(r),
      flashes(r))
for mid, label, text in ((OLD, "after 7 days", "7-day"), (FUTURE, "before the match ended", "after the match"),
                         (CANCELLED, "a cancelled match", "not played"), (999999, "a nonexistent match", "not found")):
    r = pc.post("/reviews/new", data={"match_id": mid, "reviewed_id": P2, "rating": "3"}, follow_redirects=True)
    check(f"rating {label} is refused", not reviews(mid, P1, P2) and text in flashes(r), flashes(r))
for bad in ("0", "6", "abc", "4.5", "", "-1"):
    r = p2c.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": CAP, "rating": bad}, follow_redirects=True)
    check(f"rating {bad!r} is refused with a message", r.status_code == 200 and not reviews(RECENT, P2, CAP)
          and "between 1 and 5" in flashes(r), flashes(r))
r = p2c.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": CAP, "rating": "3", "comment": "x" * 501},
             follow_redirects=True)
check("a comment over 500 characters is refused", not reviews(RECENT, P2, CAP) and "500" in flashes(r), flashes(r))
for bad in ("abc", "99999999999999999999"):
    r = p2c.post("/reviews/new", data={"match_id": bad, "reviewed_id": CAP, "rating": "3"}, follow_redirects=True)
    check(f"match_id {bad!r} gives a message, not an error", r.status_code == 200 and "Choose a match" in flashes(r))

# ---------------------------------------------------------------- reviews: edit / delete
print("\n== Edit and delete own reviews")
rid = reviews(RECENT, P1, P2)[0][0]
r = pc.post(f"/reviews/{rid}/edit", data={"rating": "5", "comment": "Çok iyi pas."}, follow_redirects=True)
check("the author edits their review", reviews(RECENT, P1, P2)[0][1:3] == (5, "Çok iyi pas."), flashes(r))
r = pc.post(f"/reviews/{rid}/edit", data={"rating": "9"}, follow_redirects=True)
check("an invalid rating in an edit changes nothing", reviews(RECENT, P1, P2)[0][1] == 5, flashes(r))
check("another user cannot open the edit page (403)", p2c.get(f"/reviews/{rid}/edit").status_code == 403)
check("another user cannot edit (403)", p2c.post(f"/reviews/{rid}/edit", data={"rating": "1"}).status_code == 403
      and reviews(RECENT, P1, P2)[0][1] == 5)
check("another user cannot delete (403)", p2c.post(f"/reviews/{rid}/delete").status_code == 403
      and len(reviews(RECENT, P1, P2)) == 1)
check("a nonexistent review gives 404", pc.get("/reviews/999999/edit").status_code == 404)
old_rid = one("""INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, created_at)
                 SELECT match_id, %s, %s, 3, end_time + INTERVAL '1 day' FROM matches WHERE match_id = %s
                 RETURNING review_id""", (P1, P2, OLD))
r = pc.post(f"/reviews/{old_rid}/edit", data={"rating": "1"}, follow_redirects=True)
check("a review cannot be changed after the 7-day period", reviews(OLD, P1, P2)[0][1] == 3 and "7-day" in flashes(r),
      flashes(r))

# ---------------------------------------------------------------- admin moderation (FR-21)
print("\n== Admin hides reviews and messages (FR-21)")
ac = client("admin")
p2c.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": CAP, "rating": "1", "comment": "Kaba davrandı."})
pc.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": CAP, "rating": "5"})
bad_rid = reviews(RECENT, P2, CAP)[0][0]
page = guest.get(f"/players/{CAP}/reviews").get_data(as_text=True)
check("before hiding: the review is shown and counted", "Kaba davrandı." in page and "3.00 / 5 from 2" in page)
r = ac.post(f"/admin/reviews/{bad_rid}/hidden", data={"hidden": "1"}, follow_redirects=True)
check("admin hides a review", reviews(RECENT, P2, CAP)[0][3] is True, flashes(r))
page = guest.get(f"/players/{CAP}/reviews").get_data(as_text=True)
check("a hidden review is not shown on the player page", "Kaba davrandı." not in page)
check("a hidden review is not counted in the average", "5.00 / 5 from 1" in page)
check("the profile page average also ignores it",
      "5.00 / 5 from 1" in guest.get(f"/users/{CAP}").get_data(as_text=True))
r = p2c.post(f"/reviews/{bad_rid}/edit", data={"rating": "5", "comment": "changed"}, follow_redirects=True)
check("the author cannot edit a hidden review", reviews(RECENT, P2, CAP)[0][1:3] == (1, "Kaba davrandı."), flashes(r))
r = p2c.post(f"/reviews/{bad_rid}/delete", follow_redirects=True)
check("the author cannot delete a hidden review (so it cannot be replaced)", len(reviews(RECENT, P2, CAP)) == 1)
r = p2c.post("/reviews/new", data={"match_id": RECENT, "reviewed_id": CAP, "rating": "5"}, follow_redirects=True)
check("a hidden review still blocks a second review", len(reviews(RECENT, P2, CAP)) == 1 and "already" in flashes(r))
r = ac.post(f"/admin/reviews/{bad_rid}/hidden", data={"hidden": "maybe"}, follow_redirects=True)
check("an invalid hide value changes nothing", reviews(RECENT, P2, CAP)[0][3] is True and "Invalid" in flashes(r))
check("hiding a nonexistent review gives 404", ac.post("/admin/reviews/999999/hidden", data={"hidden": "1"}).status_code == 404)
ac.post(f"/admin/reviews/{bad_rid}/hidden", data={"hidden": "0"})
check("admin can unhide a review", reviews(RECENT, P2, CAP)[0][3] is False)
mid = one("SELECT MIN(message_id) FROM messages WHERE NOT is_hidden")
ac.post(f"/admin/messages/{mid}/hidden", data={"hidden": "1"})
check("admin hides a message", one("SELECT is_hidden FROM messages WHERE message_id = %s", (mid,)) is True)
ac.post(f"/admin/messages/{mid}/hidden", data={"hidden": "0"})
check("admin can unhide a message", one("SELECT is_hidden FROM messages WHERE message_id = %s", (mid,)) is False)
check("hiding a nonexistent message gives 404", ac.post("/admin/messages/999999/hidden", data={"hidden": "1"}).status_code == 404)
for q in ("%", "_", "'; DROP TABLE player_reviews; --", "\\"):
    check(f"admin search {q!r} works", ac.get("/admin/reviews", query_string={"q": q}).status_code == 200
          and ac.get("/admin/messages", query_string={"q": q}).status_code == 200)
check("the review table still exists after the search above", one("SELECT COUNT(*) FROM player_reviews") > 0)
html = ac.get("/admin/reviews", query_string={"q": "%"}).get_data(as_text=True)
check("'%' is searched as a literal character", "No reviews found." in html)
check("hidden filter lists only hidden reviews", all(
    'badge warn">hidden' in row for row in re.findall(r"<tr>.*?</tr>", ac.get("/admin/reviews?state=hidden").get_data(as_text=True), re.S)[1:]))

# ---------------------------------------------------------------- delete own review, player page
print("\n== Delete and player page")
r = pc.post(f"/reviews/{rid}/delete", follow_redirects=True)
check("the author deletes their review", not reviews(RECENT, P1, P2), flashes(r))
check("player page of a nonexistent user gives 404", guest.get("/players/999999/reviews").status_code == 404)
sql("UPDATE users SET is_active = FALSE WHERE user_id = %s", (P4,))
check("player page of a suspended user gives 404 to others", guest.get(f"/players/{P4}/reviews").status_code == 404)
check("... but admins can see it", ac.get(f"/players/{P4}/reviews").status_code == 200)
sql("UPDATE users SET is_active = TRUE WHERE user_id = %s", (P4,))

# ---------------------------------------------------------------- Q-05
print("\n== Q-05 top-rated players")
q5 = (ROOT / "sql" / "queries" / "q5_top_rated_players.sql").read_text(encoding="utf-8")
rows = sql(q5)
check("Q-05 returns rows on the sample data", len(rows) > 0)
check("every listed player has at least 3 reviews and is above the sport average",
      all(r[4] >= 3 and r[5] >= r[6] for r in rows))  # both are rounded to 2 decimals
sample = rows[0]
expected = one("""SELECT ROUND(AVG(r.rating), 2) FROM player_reviews r
                  JOIN matches m ON m.match_id = r.match_id JOIN venues v ON v.venue_id = m.venue_id
                  JOIN sports s ON s.sport_id = v.sport_id
                  WHERE r.reviewed_id = %s AND s.name = %s AND NOT r.is_hidden""", (sample[1], sample[0]))
check("Q-05 averages ignore hidden reviews", sample[5] == expected, f"{sample[5]} vs {expected}")
r = guest.get("/reports/top-rated")
check("the Q-05 page loads for guests", r.status_code == 200 and "Sport average" in r.get_data(as_text=True))
check("the sport filter works", guest.get("/reports/top-rated", query_string={"sport": sample[0]}).status_code == 200)
check("an unknown sport shows all sports", guest.get("/reports/top-rated?sport=Curling").status_code == 200)
# players are offered only to a team of the sport they are rated in
team_sport = one("SELECT s.name FROM teams t JOIN sports s USING (sport_id) WHERE t.team_id = %s", (TEAM,))
check("captains see an Invite link", "Invite</a>" in cc.get("/reports/top-rated", query_string={"sport": team_sport}).get_data(as_text=True))

# ---------------------------------------------------------------- deleted and suspended accounts
print("\n== Deleted and suspended accounts")
gone = one("""INSERT INTO users (username, email, password_hash, full_name, city)
              VALUES ('t.gone', 't.gone@example.com', %s, 'T Gone', 'İstanbul') RETURNING user_id""", (PW,))
sql("INSERT INTO messages (sender_id, recipient_id, body) VALUES (%s, %s, 'Silinen gönderici')", (gone, P1))
sql("INSERT INTO messages (sender_id, recipient_id, body) VALUES (%s, %s, 'Silinen alıcı')", (P1, gone))
sql("DELETE FROM users WHERE user_id = %s", (gone,))
html = ac.get("/admin/messages", query_string={"q": "Silinen"}).get_data(as_text=True)
check("admin sees the message of a deleted sender", "Silinen gönderici" in html and f"Deleted user #{gone}" in html)
check("admin sees the message to a deleted recipient", "Silinen alıcı" in html and f"To deleted user #{gone}" in html)
check("admin can search for deleted senders",
      "Silinen gönderici" in ac.get("/admin/messages", query_string={"q": "deleted user"}).get_data(as_text=True))
mid = one("SELECT message_id FROM messages WHERE body = 'Silinen gönderici'")
ac.post(f"/admin/messages/{mid}/hidden", data={"hidden": "1"})
check("admin can hide the message of a deleted sender",
      one("SELECT is_hidden FROM messages WHERE message_id = %s", (mid,)) is True)

top = sample[1]
sport_avg = sample[6]
sql("UPDATE users SET is_active = FALSE WHERE user_id = %s", (top,))
check("a suspended player is not listed in Q-05",
      f'/players/{top}/reviews"' not in guest.get("/reports/top-rated").get_data(as_text=True))
after = [r[6] for r in sql(q5) if r[0] == sample[0]]
check("suspending a player does not change the sport average", all(a == sport_avg for a in after), f"{after[:1]}")
sql("UPDATE users SET is_active = TRUE WHERE user_id = %s", (top,))
check("the player is listed again after the suspension ends",
      f'/players/{top}/reviews"' in guest.get("/reports/top-rated").get_data(as_text=True))
sql("UPDATE users SET is_active = FALSE WHERE user_id = %s", (CAP,))
html = p2c.get("/reviews").get_data(as_text=True)
check("my review of a suspended player has no dead link",
      "suspended" in html and f'/players/{CAP}/reviews"' not in html)
sql("UPDATE users SET is_active = TRUE WHERE user_id = %s", (CAP,))

# ---------------------------------------------------------------- usability (NFR-05) and performance (NFR-07)
print("\n== Usability (NFR-05) and performance (NFR-07)")
for name, resp, code, text in (("unknown page", guest.get("/no-such-page"), 404, "Page not found"),
                               ("admin page as a player", pc.get("/admin/reviews"), 403, "No permission"),
                               ("form address opened as a page", pc.get("/requests/apply"), 405, "Action not allowed")):
    html = resp.get_data(as_text=True)
    check(f"{name}: {code} with an explanation and the menu",
          resp.status_code == code and text in html and 'id="menu"' in html)
RATE = "Rate the players of this match"
check("the page of a recent match links to the reviews", RATE in pc.get(f"/matches/{RECENT}").get_data(as_text=True))
check("no review link after 7 days, before the match or on a cancelled match",
      all(RATE not in pc.get(f"/matches/{m}").get_data(as_text=True) for m in (OLD, FUTURE, CANCELLED)))
check("no review link for guests and non-participants",
      all(RATE not in c.get(f"/matches/{RECENT}").get_data(as_text=True) for c in (guest, p3c)))

adapter = app.url_map.bind("localhost")
pages = {r.endpoint for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments}
reached, opened, dead, times = set(), set(), [], []


def visit(who, c, path):
    """Open a page like a browser; returns the links on it. Dead links and load times are collected."""
    start = time.perf_counter()
    resp = c.get(path, follow_redirects=True)  # /profile redirects to /users/<id>
    times.append((time.perf_counter() - start, who, path))
    if resp.status_code >= 400:
        dead.append((who, path, resp.status_code))
    elif resp.status_code == 200:
        for address in (path.split("?")[0], resp.request.path):
            reached.add(adapter.match(address, method="GET")[0])
    return {unescape(h).split("#")[0] for h in re.findall(r'href="(/[^"]*)"', resp.get_data(as_text=True))
            if not h.startswith("/static/")} - {""}


for who, c in (("guest", guest), ("demo", client("demo")), ("admin", ac)):
    opened |= {e for e in pages if c.get(adapter.build(e)).status_code == 200}
    first = visit(who, c, "/")
    second = set().union(*(visit(who, c, path) for path in sorted(first))) - first - {"/"}
    for path in sorted(second):
        visit(who, c, path)
check("every main page is at most two clicks from the home page", not opened - reached, f"{sorted(opened - reached)}")
check(f"no dead links on these pages ({len(times)} page views)", not dead, f"{dead[:5]}")
for path in ("/admin/reviews?q=a", "/admin/messages?q=a", "/users?q=a", "/reports/top-rated?sport=Football"):
    visit("admin", ac, path)
slowest = max(times)
check("every page loads in under 2 seconds on the sample data", slowest[0] < 2, f"{slowest}")
print(f"      slowest page: {slowest[2]} ({slowest[1]}), {slowest[0] * 1000:.0f} ms")

# ---------------------------------------------------------------- cascade
print("\n== ON DELETE CASCADE")
before = one("SELECT COUNT(*) FROM team_requests WHERE user_id = %s", (P3,))
sql("DELETE FROM users WHERE user_id = %s", (P3,))
check("deleting a player removes their requests", before > 0 and one(
    "SELECT COUNT(*) FROM team_requests WHERE user_id = %s", (P3,)) == 0)

print(f"\n{sum(results)} / {len(results)} checks passed")
sys.exit(0 if all(results) else 1)
