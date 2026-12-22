"""Cross-module edge-case tests for the whole site (final M3 audit).
Owner: Furkan Efeoğlu (team leader) — covers how the modules of all members work together.

    python tests/test_edge_cases.py

Builds a separate database (<your database>_audit) with the tables and sample data, so your own
database is not touched. Every check prints PASS or FAIL; the exit code is 1 if any check fails.
"""
import os
import re
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "sql" / "seed")]
load_dotenv(ROOT / ".env")
info = psycopg.conninfo.conninfo_to_dict(os.environ["DATABASE_URL"]); info["dbname"] += "_audit"
URL = psycopg.conninfo.make_conninfo(**info); os.environ["DATABASE_URL"] = URL
import setup_db  # noqa: E402
import seed  # noqa: E402
setup_db.create_database_if_missing(URL); setup_db.create_tables(URL)
with psycopg.connect(URL) as c: seed.seed(c)
from app import create_app  # noqa: E402
app = create_app(); app.logger.disabled = True
app.config["PROPAGATE_EXCEPTIONS"] = False
R = []
def check(area, name, ok, detail=""):
    R.append((area, name, ok, detail)); print(("PASS " if ok else "FAIL ") + f"[{area}] {name}" + ("" if ok else f"  -> {detail}"))
def q(s, p=None):
    with psycopg.connect(URL) as c:
        cur = c.execute(s, p); return cur.fetchall() if cur.description else cur.rowcount
def one(s, p=None): return q(s, p)[0][0]
def client(user=None):
    c = app.test_client()
    if user: c.post("/login", data={"username": user, "password": "password123"})
    return c
def fl(r): return " | ".join(m for _, m in re.findall(r'class="flash (\w+)">([^<]*)', r.get_data(as_text=True)))
def uname(uid): return one("SELECT username FROM users WHERE user_id=%s", (uid,))

# ---------------------------------------------------------------- 500 sweep: every route with odd ids / params
admin = client("admin")
rules = [r for r in app.url_map.iter_rules() if r.endpoint != "static"]
bad = []
for r in rules:
    for val in ["2147483648", "99999999999999999999", "0"]:
        url = r.rule
        for a in r.arguments:
            url = re.sub(r"<(int:)?%s>" % a, val if "int:" in str(r._converters.get(a).__class__).lower() or a.endswith("_id") or a == "target" else "x", url)
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            resp = admin.get(url) if m == "GET" else admin.post(url, data={})
            if resp.status_code >= 500: bad.append(f"{m} {url} -> {resp.status_code}")
check("all", "no route returns 500 for huge / zero ids in the URL", not bad, "; ".join(bad[:8]))
bad = []
admin = client("admin")  # the sweep above also posted /logout; log in again so the form posts below really run
for path, data in [("/profile/sports", {"sport_id": "99999999999", "skill_level": "3"}),
                   ("/profile/sports", {"sport_id": "-1", "skill_level": "3"}),
                   ("/requests/apply", {"team_id": "99999999999"}),
                   ("/requests/invite", {"team_id": "99999999999", "username": "demo"}),
                   ("/reviews/new", {"match_id": "99999999999", "reviewed_id": "1", "rating": "5"}),
                   ("/venues/new", {"name": "X", "address": "Y", "city": "Ankara", "district": "Z", "sport_id": "99999999999", "hourly_price": "10"}),
                   ("/matches/new", {"title": "t", "venue_id": "99999999999", "capacity": "10", "min_skill": "1", "max_skill": "5", "start_time": "2030-01-01T10:00", "end_time": "2030-01-01T11:00"}),
                   ("/teams/new", {"name": "Huge", "sport_id": "99999999999", "city": "Ankara"}),
                   ("/sports/new", {"name": "Huge", "players_per_side": "99999999999"}),
                   ("/admin/users/1/status", {"active": "0"}),
                   ("/users?page=99999999999999999999", None), ("/teams/?page=99999999999999999999", None),
                   ("/matches/?page=99999999999999999999", None), ("/venues/?page=99999999999999999999", None),
                   ("/reviews?page=99999999999999999999", None), ("/admin/reviews?page=99999999999999999999", None),
                   ("/matches/?date=2026-13-45&skill=abc", None), ("/venues/?sport_id=99999999999", None),
                   ("/teams/?sport_id=99999999999", None), ("/teams/statistics?sport_id=99999999999", None),
                   ("/reports/active-players?sport_id=99999999999", None), ("/messages/direct?target=99999999999", None)]:
    resp = admin.get(path) if data is None else admin.post(path, data=data)
    if resp.status_code >= 500: bad.append(f"{path} {data or ''} -> {resp.status_code}")
check("all", "no 500 for huge numbers in forms and query strings", not bad, "; ".join(bad))
admin = client("admin")  # the sweep above also POSTed /logout

# ---------------------------------------------------------------- teams x matches
row = q("""SELECT m.match_id, m.home_team_id, tm.user_id FROM matches m
           JOIN match_participants mp ON mp.match_id = m.match_id
           JOIN team_members tm ON tm.user_id = mp.user_id AND tm.team_id = m.home_team_id
           JOIN teams t ON t.team_id = m.home_team_id
           WHERE m.status IN ('open','full') AND m.start_time > NOW() AND tm.user_id <> t.captain_id
             AND tm.user_id <> m.organizer_id LIMIT 1""")
if row:
    mid, tid, uid = row[0]
    was_full = one("SELECT status FROM matches WHERE match_id=%s", (mid,))
    client(uname(uid)).post(f"/teams/{tid}/leave")
    still = one("SELECT COUNT(*) FROM match_participants WHERE match_id=%s AND user_id=%s", (mid, uid))
    check("teams", "leaving a team removes the player from its upcoming team matches", still == 0,
          f"user {uid} left team {tid} but is still a participant of team match {mid}")
row = q("""SELECT m.match_id, m.home_team_id, tm.user_id, t.captain_id FROM matches m
           JOIN match_participants mp ON mp.match_id = m.match_id
           JOIN team_members tm ON tm.user_id = mp.user_id AND tm.team_id = m.home_team_id
           JOIN teams t ON t.team_id = m.home_team_id
           WHERE m.status IN ('open','full') AND m.start_time > NOW() AND tm.user_id <> t.captain_id
             AND tm.user_id <> m.organizer_id LIMIT 1""")
if row:
    mid, tid, uid, cap = row[0]
    client(uname(cap)).post(f"/teams/{tid}/members/{uid}/remove")
    still = one("SELECT COUNT(*) FROM match_participants WHERE match_id=%s AND user_id=%s", (mid, uid))
    check("teams", "removing a member removes them from upcoming team matches", still == 0,
          f"user {uid} removed from team {tid} but still in team match {mid}")
# propose in the past
t1, t2, cap = q("""SELECT a.team_id, b.team_id, a.captain_id FROM teams a JOIN teams b ON a.sport_id=b.sport_id AND a.team_id<b.team_id
                   JOIN users u ON u.user_id=a.captain_id WHERE u.is_active LIMIT 1""")[0]
venue = one("SELECT venue_id FROM venues WHERE sport_id=(SELECT sport_id FROM teams WHERE team_id=%s) LIMIT 1", (t1,))
cc = client(uname(cap))
before = one("SELECT COUNT(*) FROM matches")
r = cc.post(f"/teams/{t1}/propose", data={"away_team_id": t2, "venue_id": venue, "title": "Past", "start_time": "2020-01-01T10:00",
                                          "end_time": "2020-01-01T11:00", "capacity": "14", "min_skill": "1", "max_skill": "5"}, follow_redirects=True)
check("teams", "a team match cannot be proposed in the past", one("SELECT COUNT(*) FROM matches") == before, fl(r))
# capacity 2 proposal accepted -> should be full
r = cc.post(f"/teams/{t1}/propose", data={"away_team_id": t2, "venue_id": venue, "title": "Tiny", "start_time": "2031-03-01T10:00",
                                          "end_time": "2031-03-01T11:00", "capacity": "2", "min_skill": "1", "max_skill": "5"}, follow_redirects=True)
mid = q("SELECT match_id FROM matches WHERE title='Tiny'")
if mid:
    mid = mid[0][0]; away_cap = one("SELECT captain_id FROM teams WHERE team_id=%s", (t2,))
    client(uname(away_cap)).post(f"/teams/matches/{mid}/accept")
    st, n, capn = q("SELECT status, (SELECT COUNT(*) FROM match_participants WHERE match_id=%s), capacity FROM matches WHERE match_id=%s", (mid, mid))[0]
    check("teams", "accepting a proposal that fills the match sets status 'full'", not (n >= capn and st != "full"), f"status {st} with {n}/{capn}")
# accept after start
r = cc.post(f"/teams/{t1}/propose", data={"away_team_id": t2, "venue_id": venue, "title": "Late accept", "start_time": "2031-04-01T10:00",
                                          "end_time": "2031-04-01T11:00", "capacity": "14", "min_skill": "1", "max_skill": "5"})
mid = q("SELECT match_id FROM matches WHERE title='Late accept'")
if mid:
    mid = mid[0][0]
    q("UPDATE matches SET start_time = NOW() - INTERVAL '3 hours', end_time = NOW() - INTERVAL '2 hours' WHERE match_id=%s", (mid,))
    client(uname(one("SELECT captain_id FROM teams WHERE team_id=%s", (t2,)))).post(f"/teams/matches/{mid}/accept")
    check("teams", "a proposal cannot be accepted after its start time", one("SELECT status FROM matches WHERE match_id=%s", (mid,)) != "open",
          "past pending match became open")
# transfer captaincy: new captain manages the upcoming home matches
row = q("""SELECT m.match_id, t.team_id, t.captain_id, tm.user_id FROM matches m JOIN teams t ON t.team_id=m.home_team_id
           JOIN team_members tm ON tm.team_id=t.team_id AND tm.user_id<>t.captain_id JOIN users u ON u.user_id=t.captain_id
           WHERE m.organizer_id=t.captain_id AND m.status IN ('open','full','pending') AND m.start_time>NOW() AND u.is_active LIMIT 1""")
if row:
    mid, tid, oldcap, newcap = row[0]
    client(uname(oldcap)).post(f"/teams/{tid}/transfer", data={"user_id": newcap})
    check("teams", "after a captaincy transfer the new captain organises upcoming home matches",
          one("SELECT organizer_id FROM matches WHERE match_id=%s", (mid,)) == newcap)
    client(uname(oldcap)).post(f"/teams/{tid}/leave")
    bad_rows = one("""SELECT COUNT(*) FROM match_participants mp JOIN matches m USING (match_id)
                      WHERE m.home_team_id IS NOT NULL AND m.status IN ('open','full','pending') AND m.start_time>NOW()
                        AND NOT EXISTS (SELECT 1 FROM team_members tm WHERE tm.user_id=mp.user_id
                                        AND tm.team_id IN (m.home_team_id, m.away_team_id))""")
    check("teams", "every player of an upcoming team match is a member of one of the two teams", bad_rows == 0, f"{bad_rows} rows")
# ---------------------------------------------------------------- sports / venues
sp = one("SELECT sport_id FROM sports WHERE is_team_sport AND EXISTS (SELECT 1 FROM teams t WHERE t.sport_id=sports.sport_id) LIMIT 1")
name, pps = q("SELECT name, players_per_side FROM sports WHERE sport_id=%s", (sp,))[0]
admin.post(f"/sports/{sp}/edit", data={"name": name, "players_per_side": pps})  # checkbox off
check("sports", "a sport with teams cannot be changed to a non-team sport", one("SELECT is_team_sport FROM sports WHERE sport_id=%s", (sp,)),
      "teams now belong to a non-team sport")
q("UPDATE sports SET is_team_sport = TRUE WHERE sport_id=%s", (sp,))
r = admin.post("/sports/new", data={"name": "  football ", "players_per_side": "7", "is_team_sport": "on"}, follow_redirects=True)
check("sports", "duplicate sport name (case / spaces) is refused", one("SELECT COUNT(*) FROM sports") == 6, fl(r))
sp2 = one("SELECT sport_id FROM sports s WHERE NOT EXISTS (SELECT 1 FROM venues v WHERE v.sport_id=s.sport_id) AND NOT EXISTS (SELECT 1 FROM teams t WHERE t.sport_id=s.sport_id) LIMIT 1") if q("SELECT 1 FROM sports s WHERE NOT EXISTS (SELECT 1 FROM venues v WHERE v.sport_id=s.sport_id) AND NOT EXISTS (SELECT 1 FROM teams t WHERE t.sport_id=s.sport_id)") else None
r = admin.post("/venues/new", data={"name": "Test Saha", "address": "Adres 1", "city": "istanbul", "district": "Kadıköy",
                                    "sport_id": "1", "hourly_price": "100"}, follow_redirects=True)
check("venues", "venue city must be one of the 81 provinces (same list as users)",
      one("SELECT COUNT(*) FROM venues WHERE city='istanbul'") == 0, "venue saved with city 'istanbul' – players in 'İstanbul' never find its matches")
r = admin.post("/venues/new", data={"name": "Neg", "address": "A", "city": "Ankara", "district": "B", "sport_id": "1", "hourly_price": "-5"}, follow_redirects=True)
check("venues", "negative price refused", one("SELECT COUNT(*) FROM venues WHERE name='Neg'") == 0, fl(r))
r = admin.post("/venues/new", data={"name": "Nan", "address": "A", "city": "Ankara", "district": "B", "sport_id": "1", "hourly_price": "NaN"}, follow_redirects=True)
check("venues", "NaN price refused", one("SELECT COUNT(*) FROM venues WHERE name='Nan'") == 0, fl(r))
vm = one("SELECT venue_id FROM matches LIMIT 1")
r = admin.post(f"/venues/{vm}/delete", follow_redirects=True)
check("venues", "venue with matches cannot be deleted", one("SELECT COUNT(*) FROM venues WHERE venue_id=%s", (vm,)) == 1, fl(r))
demo = client("demo")
check("venues", "non-admin cannot add venues", demo.post("/venues/new", data={"name": "x"}).status_code == 403)
check("sports", "non-admin cannot add sports", demo.post("/sports/new", data={"name": "x"}).status_code == 403)

# ---------------------------------------------------------------- messages
demo_id = one("SELECT user_id FROM users WHERE username='demo'")
other_team = one("SELECT team_id FROM teams t WHERE NOT EXISTS (SELECT 1 FROM team_members tm WHERE tm.team_id=t.team_id AND tm.user_id=%s) LIMIT 1", (demo_id,))
before = one("SELECT COUNT(*) FROM messages")
r = demo.post(f"/messages/team/{other_team}", data={"body": "hi"})
check("messages", "cannot post on the board of a team you are not in", one("SELECT COUNT(*) FROM messages") == before, str(r.status_code))
plain = one("""SELECT user_id FROM users u WHERE is_active AND user_id<>%s AND NOT EXISTS (SELECT 1 FROM teams WHERE captain_id=u.user_id)
               AND NOT EXISTS (SELECT 1 FROM matches WHERE organizer_id=u.user_id)
               AND NOT EXISTS (SELECT 1 FROM messages x WHERE (x.sender_id=u.user_id AND x.recipient_id=%s) OR (x.sender_id=%s AND x.recipient_id=u.user_id)) LIMIT 1""", (demo_id, demo_id, demo_id))
r = demo.post(f"/messages/direct/{plain}", data={"body": "hi"})
check("messages", "cannot start a direct message with a user who is not an organizer or captain", one("SELECT COUNT(*) FROM messages") == before, str(r.status_code))
my_team = q("SELECT team_id FROM team_members WHERE user_id=%s LIMIT 1", (demo_id,))
if my_team:
    for body, label in [("", "empty"), ("   ", "blank"), ("x" * 2001, "2001 characters")]:
        demo.post(f"/messages/team/{my_team[0][0]}", data={"body": body})
        check("messages", f"{label} message is refused", one("SELECT COUNT(*) FROM messages") == before)
    r = demo.post(f"/messages/team/{my_team[0][0]}", data={"body": "<script>alert(1)</script>"}, follow_redirects=True)
    check("messages", "message text is HTML-escaped (no XSS)", b"<script>alert(1)</script>" not in r.data)
hid = one("SELECT message_id FROM messages WHERE team_id IS NOT NULL LIMIT 1")
q("UPDATE messages SET is_hidden=TRUE, body='HIDDEN-TEXT-123' WHERE message_id=%s", (hid,))
htm = one("SELECT team_id FROM messages WHERE message_id=%s", (hid,))
member = uname(one("SELECT user_id FROM team_members WHERE team_id=%s LIMIT 1", (htm,)))
check("messages", "hidden messages are not shown on boards", b"HIDDEN-TEXT-123" not in client(member).get(f"/messages/team/{htm}").data)

# ---------------------------------------------------------------- matches
m = q("""SELECT m.match_id, m.organizer_id FROM matches m WHERE m.status='full' AND m.start_time>NOW() AND m.home_team_id IS NULL LIMIT 1""")[0]
oc = client(uname(m[1]))
row = q("SELECT venue_id,title,start_time,end_time,capacity,min_skill,max_skill FROM matches WHERE match_id=%s", (m[0],))[0]
oc.post(f"/matches/{m[0]}/edit", data={"venue_id": row[0], "title": row[1], "start_time": row[2].isoformat(timespec="minutes"),
        "end_time": row[3].isoformat(timespec="minutes"), "capacity": row[4] + 2, "min_skill": row[5], "max_skill": row[6]})
check("matches", "raising the capacity of a full match makes it open (TA question)", one("SELECT status FROM matches WHERE match_id=%s", (m[0],)) == "open")
r = oc.post(f"/matches/{m[0]}/edit", data={"venue_id": row[0], "title": row[1], "start_time": row[2].isoformat(timespec="minutes"),
        "end_time": row[3].isoformat(timespec="minutes"), "capacity": 2, "min_skill": row[5], "max_skill": row[6]}, follow_redirects=True)
check("matches", "capacity below the number of players is refused", one("SELECT capacity FROM matches WHERE match_id=%s", (m[0],)) == row[4] + 2, fl(r))
past = one("SELECT match_id FROM matches WHERE status='completed' LIMIT 1")
r = demo.post(f"/matches/{past}/join", data={"side": "home"}, follow_redirects=True)
check("matches", "joining a completed match is refused", one("SELECT COUNT(*) FROM match_participants mp JOIN users u USING (user_id) WHERE mp.match_id=%s AND u.username='demo'", (past,)) == 0, fl(r))
canc = one("SELECT match_id FROM matches WHERE status='cancelled' AND start_time>NOW() LIMIT 1")
n0 = one("SELECT COUNT(*) FROM match_participants WHERE match_id=%s", (canc,))
demo.post(f"/matches/{canc}/join", data={"side": "home"})
check("matches", "joining a cancelled match is refused", one("SELECT COUNT(*) FROM match_participants WHERE match_id=%s", (canc,)) == n0)

# ---------------------------------------------------------------- requests / reviews
susp = one("SELECT user_id FROM users WHERE NOT is_active LIMIT 1")
tcap = q("SELECT t.team_id, u.username FROM teams t JOIN users u ON u.user_id=t.captain_id WHERE u.is_active LIMIT 1")[0]
before = one("SELECT COUNT(*) FROM team_requests")
client(tcap[1]).post("/requests/invite", data={"team_id": tcap[0], "username": uname(susp)})
check("requests", "a suspended user cannot be invited", one("SELECT COUNT(*) FROM team_requests") == before)
client(tcap[1]).post("/requests/invite", data={"team_id": tcap[0], "username": tcap[1].upper()})
check("requests", "a captain cannot invite himself (case-insensitive username)", one("SELECT COUNT(*) FROM team_requests") == before)

# ---------------------------------------------------------------- regressions found by using the whole site in a browser
admin = client("admin"); demo = client("demo")
r = demo.post("/matches/new", data={"title": "Keep this title", "venue_id": "1", "start_time": "2030-01-01T12:00", "end_time": "2030-01-01T10:00",
                                    "capacity": "7", "min_skill": "2", "max_skill": "4"})
check("matches", "a rejected match form keeps the typed values", "End time" in fl(r) and b'value="Keep this title"' in r.data and b'value="2030-01-01T12:00"' in r.data)
tid, cap = q("SELECT t.team_id, u.username FROM teams t JOIN users u ON u.user_id=t.captain_id WHERE u.is_active ORDER BY t.team_id LIMIT 1")[0]
q("UPDATE teams SET name=%s WHERE team_id=%s", ("'+alert(1)+'", tid))
member = one("SELECT u.username FROM team_members t JOIN users u USING (user_id) WHERE t.team_id=%s AND u.is_active AND u.username<>%s LIMIT 1", (tid, cap))
page = client(member).get(f"/teams/{tid}").get_data(as_text=True)
check("teams", "a team name never reaches a JavaScript attribute", not [a for a in re.findall(r'onsubmit="([^"]*)"', page) if "alert(1)" in a])
q("UPDATE users SET is_active=FALSE WHERE username=%s", (cap,))
outsider = one("""SELECT u.username FROM users u WHERE u.is_active AND u.role<>'admin'
                  AND NOT EXISTS (SELECT 1 FROM team_members tm WHERE tm.user_id=u.user_id AND tm.team_id=%s)
                  AND NOT EXISTS (SELECT 1 FROM team_requests r WHERE r.user_id=u.user_id AND r.team_id=%s) LIMIT 1""", (tid, tid))
before = one("SELECT COUNT(*) FROM team_requests")
r = client(outsider).post("/requests/apply", data={"team_id": tid}, follow_redirects=True)
check("requests", "a team of a suspended captain takes no applications", one("SELECT COUNT(*) FROM team_requests") == before and "suspended" in fl(r), fl(r))
q("UPDATE users SET is_active=TRUE WHERE username=%s", (cap,))
sid = one("INSERT INTO sports (name, players_per_side, is_team_sport) VALUES ('Squash', 1, FALSE) RETURNING sport_id")
demo.post("/profile/sports", data={"sport_id": sid, "skill_level": "3"})
admin.post(f"/sports/{sid}/delete")
check("sports", "a sport in players' profiles cannot be deleted", one("SELECT COUNT(*) FROM user_sport_profiles WHERE sport_id=%s", (sid,)) == 1)
tm = q("""SELECT match_id FROM matches WHERE home_team_id IS NOT NULL AND away_team_id IS NOT NULL
          AND status='completed' AND capacity > 2 LIMIT 1""")[0][0]
q("UPDATE matches SET status='open', start_time='2031-01-01 10:00', end_time='2031-01-01 11:00' WHERE match_id=%s", (tm,))
non_member = one("""SELECT u.username FROM users u WHERE u.is_active AND NOT EXISTS (SELECT 1 FROM team_members t JOIN matches m
                    ON t.team_id IN (m.home_team_id, m.away_team_id) WHERE m.match_id=%s AND t.user_id=u.user_id) LIMIT 1""", (tm,))
check("matches", "a non-member sees no join button on a team match", b"Join match" not in client(non_member).get(f"/matches/{tm}").data)
q("UPDATE matches SET status='pending', start_time=LOCALTIMESTAMP + INTERVAL '20 hours', end_time=LOCALTIMESTAMP + INTERVAL '20 hours 5 minutes' WHERE match_id=%s", (tm,))
client().get("/")
check("teams", "a proposal without an answer 24 hours before its start is cancelled", one("SELECT status FROM matches WHERE match_id=%s", (tm,)) == "cancelled")
before = one("SELECT COUNT(*) FROM messages")
client(member).post(f"/messages/team/{tid}", data={"body": "line\r\n" * 399 + "12345"})
check("messages", "a line break counts as one character (2000 characters are accepted)", one("SELECT COUNT(*) FROM messages") == before + 1)

passed = sum(1 for r in R if r[2])
print(f"\n{passed}/{len(R)} checks passed")
sys.exit(0 if passed == len(R) else 1)
