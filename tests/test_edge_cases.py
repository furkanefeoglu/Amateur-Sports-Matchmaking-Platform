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

# ---------------------------------------------------------------- the sample data follows the rules of the site
check("seed", "no player is in two matches at the same time", one("""SELECT COUNT(*) FROM match_participants a JOIN matches m USING (match_id)
      JOIN match_participants b ON b.user_id=a.user_id AND b.match_id>a.match_id JOIN matches n ON n.match_id=b.match_id
      WHERE m.status<>'cancelled' AND n.status<>'cancelled' AND m.start_time<n.end_time AND n.start_time<m.end_time""") == 0)
check("seed", "nobody joins, writes or reviews before having an account", one("""SELECT
      (SELECT COUNT(*) FROM match_participants x JOIN users u USING (user_id) WHERE x.joined_at<u.created_at)
    + (SELECT COUNT(*) FROM team_members x JOIN users u USING (user_id) WHERE x.joined_at<u.created_at)
    + (SELECT COUNT(*) FROM team_requests x JOIN users u USING (user_id) WHERE x.created_at<u.created_at)
    + (SELECT COUNT(*) FROM messages x JOIN users u ON u.user_id=x.sender_id WHERE x.sent_at<u.created_at)""") == 0)
check("seed", "nobody writes on a board before joining it", one("""SELECT
      (SELECT COUNT(*) FROM messages x JOIN match_participants p ON p.match_id=x.match_id AND p.user_id=x.sender_id WHERE x.sent_at<p.joined_at)
    + (SELECT COUNT(*) FROM messages x JOIN team_members p ON p.team_id=x.team_id AND p.user_id=x.sender_id WHERE x.sent_at<p.joined_at)""") == 0)
check("seed", "no request is older than its team", one("SELECT COUNT(*) FROM team_requests r JOIN teams t USING (team_id) WHERE r.created_at<t.created_at") == 0)
check("seed", "the text of a request fits its type", one("""SELECT COUNT(*) FROM team_requests
      WHERE (request_type='join') = (message IN ('Bizimle oynamak ister misin?', 'Kaleci arıyoruz, ilgilenir misin?'))""") == 0)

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
m = q("""SELECT m.match_id, m.organizer_id FROM matches m WHERE m.status='full' AND m.capacity>2 AND m.start_time>NOW() AND m.home_team_id IS NULL ORDER BY m.match_id LIMIT 1""")[0]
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

# ---------------------------------------------------------------- regressions found when eight testers used the site in different roles
FB = one("SELECT sport_id FROM sports WHERE name='Football'")
V1, V2 = [r[0] for r in q("""INSERT INTO venues (name, address, city, district, sport_id, hourly_price)
                             VALUES ('Review A','A','Ankara','B',%s,100), ('Review B','A','Ankara','B',%s,100) RETURNING venue_id""", (FB, FB))]
def new_user(name, skill=3):
    uid = one("""INSERT INTO users (username, email, password_hash, full_name, city)
                 SELECT %s, %s, password_hash, %s, 'Ankara' FROM users WHERE username='demo' RETURNING user_id""",
              (name, name + "@example.com", name.title()))
    if skill: q("INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s,%s,%s)", (uid, FB, skill))
    return uid
def new_team(name, captain, *members):
    # one statement: the captain must already be a member when the transaction ends
    tid = one("""WITH t AS (INSERT INTO teams (sport_id, captain_id, name, city) VALUES (%s,%s,%s,'Ankara') RETURNING team_id)
                 INSERT INTO team_members (team_id, user_id) SELECT team_id, UNNEST(%s::int[]) FROM t RETURNING team_id""",
              (FB, captain, name, [captain, *members]))
    return tid
def match_data(day, capacity=4, venue=None, **more):
    return {"title": "Review match", "venue_id": venue or V1, "start_time": f"{day}T10:00", "end_time": f"{day}T11:00",
            "capacity": capacity, "min_skill": 1, "max_skill": 5, **more}
def last_match(): return one("SELECT MAX(match_id) FROM matches")
def status(mid): return one("SELECT status FROM matches WHERE match_id=%s", (mid,))
def in_match(mid, uid): return one("SELECT COUNT(*) FROM match_participants WHERE match_id=%s AND user_id=%s", (mid, uid)) == 1
def suspend(uid, active=False): q("UPDATE users SET is_active=%s WHERE user_id=%s", (active, uid))
U = {n: new_user(n) for n in ("rev.org", "rev.p1", "rev.p2", "rev.p3", "rev.cap1", "rev.cap2", "rev.m1", "rev.m2", "rev.new")}
T1, T2 = new_team("Işıklı Şahinler", U["rev.cap1"], U["rev.m1"], U["rev.m2"]), new_team("Review Rivals", U["rev.cap2"])
C = {n: client(n) for n in U}

# 1. a match far in the future
n0 = one("SELECT COUNT(*) FROM matches")
r = C["rev.org"].post("/matches/new", data=match_data("9999-12-31"))
check("matches", "a match too far in the future is refused", one("SELECT COUNT(*) FROM matches") == n0 and "years ahead" in fl(r), fl(r))
r = C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("9999-12-31", away_team_id=T2))
check("teams", "a team match too far in the future is refused", one("SELECT COUNT(*) FROM matches") == n0 and "years ahead" in fl(r), fl(r))

# 2. one place always stays free for the empty side
C["rev.org"].post("/matches/new", data=match_data("2030-06-01")); mid = last_match()
for n in ("rev.p1", "rev.p2"): C[n].post(f"/matches/{mid}/join", data={"side": "home"})
page = C["rev.p3"].get(f"/matches/{mid}").get_data(as_text=True)
check("matches", "the last place is only offered on the empty side", 'value="away"' in page and 'value="home"' not in page)
r = C["rev.p3"].post(f"/matches/{mid}/join", data={"side": "home"}, follow_redirects=True)
check("matches", "a match cannot fill up on one side", not in_match(mid, U["rev.p3"]) and "other side" in fl(r), fl(r))
r = C["rev.org"].post(f"/matches/{mid}/edit", data=match_data("2030-06-01", capacity=3))
check("matches", "capacity cannot be lowered until one side fills the match", one("SELECT capacity FROM matches WHERE match_id=%s", (mid,)) == 4, fl(r))
C["rev.p3"].post(f"/matches/{mid}/join", data={"side": "away"})
check("matches", "the last place can be taken on the empty side", in_match(mid, U["rev.p3"]) and status(mid) == "full")

# 3. the organizer is suspended
C["rev.org"].post("/matches/new", data=match_data("2030-06-02")); mid = last_match()
C["rev.p1"].post(f"/matches/{mid}/join", data={"side": "away"})
check("matches", "an admin cannot cancel the match of an active organizer", admin.post(f"/matches/{mid}/cancel").status_code == 403)
suspend(U["rev.org"])
page = C["rev.p2"].get(f"/matches/{mid}").get_data(as_text=True)
check("matches", "the page of a suspended organizer's match says so and has no join button", "suspended" in page and "Join match" not in page)
check("matches", "the match finder leaves out matches of suspended organizers", f'/matches/{mid}"' not in "".join(
      C["rev.p2"].get(f"/matches/finder?page={n}").get_data(as_text=True) for n in range(1, 8)))
r = C["rev.p2"].post(f"/matches/{mid}/join", data={"side": "away"}, follow_redirects=True)
check("matches", "nobody can join a suspended organizer's match", not in_match(mid, U["rev.p2"]) and "suspended" in fl(r), fl(r))
check("matches", "a player cannot cancel a suspended organizer's match", C["rev.p1"].post(f"/matches/{mid}/cancel").status_code == 403)
check("matches", "an admin sees the cancel button on a suspended organizer's match", "Cancel match" in admin.get(f"/matches/{mid}").get_data(as_text=True))
q("UPDATE matches SET start_time=LOCALTIMESTAMP - INTERVAL '2 hours', end_time=LOCALTIMESTAMP - INTERVAL '1 hour' WHERE match_id=%s", (mid,))
admin.post(f"/matches/{mid}/result", data={f"attendance_{U['rev.org']}": "attended", f"attendance_{U['rev.p1']}": "attended", "home_score": "2", "away_score": "1"})
check("matches", "an admin can record the result of a suspended organizer's match", one("SELECT COUNT(*) FROM match_results WHERE match_id=%s", (mid,)) == 1)
q("DELETE FROM match_results WHERE match_id=%s", (mid,))
q("UPDATE matches SET status='open', start_time='2030-06-02 10:00', end_time='2030-06-02 11:00' WHERE match_id=%s", (mid,))
admin.post(f"/matches/{mid}/cancel")
check("matches", "an admin can cancel a suspended organizer's match", status(mid) == "cancelled", status(mid))
suspend(U["rev.org"], True)

# 4. captaincy and suspended members
suspend(U["rev.m1"])
page = C["rev.cap1"].get(f"/teams/{T1}").get_data(as_text=True)
check("teams", "a suspended member is not offered as the new captain", f'<option value="{U["rev.m1"]}"' not in page and f'<option value="{U["rev.m2"]}"' in page)
r = C["rev.cap1"].post(f"/teams/{T1}/transfer", data={"user_id": U["rev.m1"]}, follow_redirects=True)
check("teams", "captaincy cannot go to a suspended member", one("SELECT captain_id FROM teams WHERE team_id=%s", (T1,)) == U["rev.cap1"] and "suspended" in fl(r), fl(r))
suspend(U["rev.m1"], True)

# 5. deleting a team while its match is being played
tx = new_team("Review Short", U["rev.p3"])
C["rev.p3"].post(f"/teams/{tx}/propose", data=match_data("2030-06-03", away_team_id=T2)); mid = last_match()
C["rev.cap2"].post(f"/teams/matches/{mid}/accept")
C["rev.p3"].post(f"/teams/{tx}/propose", data=match_data("2030-06-04", away_team_id=T2)); later = last_match()
q("UPDATE matches SET start_time=LOCALTIMESTAMP - INTERVAL '20 minutes', end_time=LOCALTIMESTAMP + INTERVAL '40 minutes' WHERE match_id=%s", (mid,))
C["rev.p3"].post(f"/teams/{tx}/delete")
check("teams", "deleting a team does not cancel the match being played", status(mid) == "open", status(mid))
check("teams", "deleting a team cancels its upcoming matches", status(later) == "cancelled", status(later))
q("UPDATE matches SET status='cancelled' WHERE match_id=%s", (mid,))  # frees the players for the tests below

# 6. teams whose captain is suspended
C["rev.cap2"].post("/requests/invite", data={"team_id": T2, "username": "rev.new"})
C["rev.cap2"].post(f"/teams/{T2}/propose", data=match_data("2030-06-05", away_team_id=T1)); mid = last_match()
req = one("SELECT request_id FROM team_requests WHERE team_id=%s AND user_id=%s", (T2, U["rev.new"]))
suspend(U["rev.cap2"])
page = C["rev.new"].get("/requests/").get_data(as_text=True)
check("requests", "an invitation from a suspended captain has no accept button", f"/requests/{req}/accept" not in page and f"/requests/{req}/reject" in page)
r = C["rev.new"].post(f"/requests/{req}/accept", follow_redirects=True)
check("requests", "an invitation from a suspended captain cannot be accepted",
      one("SELECT COUNT(*) FROM team_members WHERE team_id=%s AND user_id=%s", (T2, U["rev.new"])) == 0 and "suspended" in fl(r), fl(r))
r = C["rev.cap1"].post(f"/teams/matches/{mid}/accept", follow_redirects=True)
check("teams", "a proposal from a suspended captain cannot be accepted", status(mid) == "pending" and "suspended" in fl(r), fl(r))
check("teams", "a team with a suspended captain is not offered as opponent", f'<option value="{T2}"' not in C["rev.cap1"].get(f"/teams/{T1}/propose").get_data(as_text=True).split('name="venue_id"')[0])
n0 = one("SELECT COUNT(*) FROM matches")
r = C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-06-06", away_team_id=T2))
check("teams", "no match can be proposed to a team with a suspended captain", one("SELECT COUNT(*) FROM matches") == n0 and "suspended" in fl(r), fl(r))
suspend(U["rev.cap2"], True); C["rev.cap2"] = client("rev.cap2")

# 7. the former captain can leave a pending proposal
C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-06-07", away_team_id=T2)); mid = last_match()
r = C["rev.cap1"].post(f"/matches/{mid}/leave", follow_redirects=True)
check("matches", "the organizer cannot leave a pending proposal", in_match(mid, U["rev.cap1"]) and "organizer cannot leave" in fl(r), fl(r))
C["rev.cap1"].post(f"/teams/{T1}/transfer", data={"user_id": U["rev.m2"]})
check("matches", "a former captain sees a leave button on the pending proposal", "Leave match" in C["rev.cap1"].get(f"/matches/{mid}").get_data(as_text=True))
C["rev.cap1"].post(f"/matches/{mid}/leave")
check("matches", "a former captain can leave the pending proposal, which stays pending", not in_match(mid, U["rev.cap1"]) and status(mid) == "pending", status(mid))
C["rev.m2"].post(f"/teams/{T1}/transfer", data={"user_id": U["rev.cap1"]})

# 8. Turkish upper and lower case
q("UPDATE users SET full_name='Işıl Şahin İnce' WHERE username='rev.new'")
for term in ("ŞAHİN İNCE", "IŞIL", "ışıl", "işıl şahin ince"):
    check("users", f"player search ignores Turkish letter case ({term})", ">rev.new<" in client().get("/users", query_string={"q": term}).get_data(as_text=True))
check("users", "admin user search ignores Turkish letter case", "rev.new" in admin.get("/admin/users", query_string={"q": "ŞAHİN İNCE"}).get_data(as_text=True))
check("teams", "team search ignores Turkish letter case", "Işıklı Şahinler" in client().get("/teams/", query_string={"q": "IŞIKLI ŞAHİNLER"}).get_data(as_text=True))
check("teams", "a % in a team search stays plain text", "Teams <span class=\"muted\">(0)" in client().get("/teams/", query_string={"q": "I%I"}).get_data(as_text=True))
q("INSERT INTO messages (sender_id, team_id, body) VALUES (%s, %s, 'Yarın ISINMA var')", (U["rev.cap1"], T1))
check("admin", "message search ignores Turkish letter case", "ISINMA" in admin.get("/admin/messages", query_string={"q": "yarın ısınma"}).get_data(as_text=True))
rid = q("SELECT review_id FROM player_reviews LIMIT 1")[0][0]
q("UPDATE player_reviews SET comment='ÇALIŞKAN KİŞİ' WHERE review_id=%s", (rid,))
check("admin", "review search ignores Turkish letter case", "ÇALIŞKAN KİŞİ" in admin.get("/admin/reviews", query_string={"q": "çalışkan kişi"}).get_data(as_text=True))
r = C["rev.p1"].post("/teams/new", data={"name": "IŞIKLI ŞAHİNLER", "sport_id": FB, "city": "Ankara"})
check("teams", "a team name in Turkish capital letters is a duplicate", one("SELECT COUNT(*) FROM teams WHERE name='IŞIKLI ŞAHİNLER'") == 0 and "already exists" in fl(r), fl(r))

# 9. the sport of an upcoming team match stays in the profile
C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-06-08", away_team_id=T2, min_skill=2, max_skill=4)); mid = last_match()
C["rev.cap2"].post(f"/teams/matches/{mid}/accept"); C["rev.m1"].post(f"/matches/{mid}/join", data={"side": "home"})
r = C["rev.m1"].post(f"/profile/sports/{FB}/delete", follow_redirects=True)
check("users", "a sport cannot be removed while in an upcoming team match", one("SELECT COUNT(*) FROM user_sport_profiles WHERE user_id=%s", (U["rev.m1"],)) == 1 and "upcoming" in fl(r), fl(r))
r = C["rev.m1"].post(f"/profile/sports/{FB}", data={"skill_level": "5"}, follow_redirects=True)
check("users", "a level outside the range of a joined team match is refused", one("SELECT skill_level FROM user_sport_profiles WHERE user_id=%s", (U["rev.m1"],)) == 3, fl(r))

# 10. the automatic title of two long team names
la, lb = new_team("Uzun " + "a" * 75, U["rev.p1"]), new_team("Uzun " + "b" * 75, U["rev.p2"])
r = C["rev.p1"].post(f"/teams/{la}/propose", data=match_data("2030-06-09", away_team_id=lb, title=""), follow_redirects=True)
title = one("SELECT title FROM matches WHERE match_id=%s", (last_match(),))
check("teams", "two long team names still give a valid automatic title", title.startswith("Uzun aaa") and " vs Uzun bbb" in title and len(title) <= 120, title + " " + fl(r))

# 11. messages over the limit are never cut
page = C["rev.cap1"].get(f"/messages/team/{T1}").get_data(as_text=True)
check("messages", "the browser does not cut a long message", "maxlength" not in re.search(r"<textarea[^>]*>", page).group(0) and "composer.js" in page)
before = one("SELECT COUNT(*) FROM messages")
r = C["rev.cap1"].post(f"/messages/team/{T1}", data={"body": "x" * 2000 + "<END>"}, follow_redirects=True)
check("messages", "a message over the limit is refused and the text is kept", one("SELECT COUNT(*) FROM messages") == before
      and "2005" in fl(r) and "x" * 2000 + "&lt;END&gt;</textarea>" in r.get_data(as_text=True), fl(r))

# ---------------------------------------------------------------- small inconsistencies found in the same test round
from html import unescape
from html.parser import HTMLParser
def text(c, path, **query): return unescape(c.get(path, query_string=query or None).get_data(as_text=True))
guest = client(); admin = client("admin")

# 12. addresses and forms with impossible values
bad = []
for path, keys in {"/users": "q city page", "/teams/": "q city sport_id", "/teams/statistics": "city", "/venues/": "city sport_id", "/venues/popularity": "page",
                   "/matches/": "sport city date skill", "/matches/finder": "sport", "/matches/history": "view", "/admin/users": "q status", "/admin/reviews": "q state",
                   "/admin/messages": "q state", "/reports/active-players": "sport_id", "/reports/top-rated": "sport", "/requests/": "invite team_id", "/messages/": "page"}.items():
    for key in keys.split():
        r = admin.get(path, query_string={key: "a\0b"})
        if r.status_code != 400: bad.append(f"{path}?{key} {r.status_code}")
for c, path, data in ((guest, "/login", {"username": "a\0", "password": "x"}), (guest, "/forgot-password", {"email": "a\0@b.co"}),
                      (guest, "/register", {"username": "zero.byte", "email": "zero@byte.co", "password": "password123", "full_name": "a\0b", "city": "Ankara"}),
                      (admin, "/requests/invite", {"team_id": T1, "username": "a\0"}), (admin, "/sports/new", {"name": "a\0", "players_per_side": 1}),
                      (C["rev.cap1"], f"/messages/team/{T1}", {"body": "a\0b"}), (C["rev.cap1"], f"/teams/{T1}/edit", {"name": "a\0b", "city": "Ankara"})):
    r = c.post(path, data=data)
    if r.status_code != 400: bad.append(f"POST {path} {r.status_code}")
check("all", "a zero byte in an address or form is an invalid request, not an error of the site", not bad, "; ".join(bad))
bad = [k for k in ("endpoint", "_method", "_anchor", "_external", "page_", "values") if guest.get("/matches/", query_string={k: "x"}).status_code != 200]
check("matches", "unknown words in the address of the match list are ignored", not bad, bad)
check("matches", "the pager of the match list keeps the filters", "city=%C4%B0stanbul" in guest.get("/matches/?city=İstanbul&_method=x").get_data(as_text=True))
n0 = one("SELECT COUNT(*) FROM matches")
r = C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-07-01", away_team_id=T2, start_time="2030-07-01T10:00+03:00"))
check("teams", "a team match with a timezone offset is refused", r.status_code == 200 and one("SELECT COUNT(*) FROM matches") == n0 and "valid start" in fl(r), fl(r))

# 13. a match that is being played has the same status everywhere
C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-07-02", away_team_id=T2, title="Being played")); playing = last_match()
C["rev.cap2"].post(f"/teams/matches/{playing}/accept")
q("UPDATE matches SET start_time=LOCALTIMESTAMP - INTERVAL '5 minutes', end_time=LOCALTIMESTAMP + INTERVAL '55 minutes' WHERE match_id=%s", (playing,))
def row_of(html, words): return next((x for x in re.findall(r"<tr.*?</tr>", html, re.S) if words in x), "")
for path in (f"/venues/{V1}", f"/users/{U['rev.cap1']}", f"/teams/{T1}"):
    check("matches", f"a running match is shown as in progress on /{path.split('/')[1]}", "in progress" in row_of(text(guest, path), "Being played").lower())
q("UPDATE matches SET status='cancelled' WHERE match_id=%s", (playing,))

# 14. home page
n = one("SELECT COUNT(*) FROM matches WHERE status IN ('open','full') AND start_time>LOCALTIMESTAMP")
page = text(guest, "/")
check("home", "the match figure is the number of matches in the list behind it", f"<b>{n}</b> upcoming matches" in page)

# 15. login
c = client("rev.p1")
q("UPDATE users SET session_version=session_version+1 WHERE username='rev.p1'")
with c.session_transaction() as ses: ses["_flashes"] = [("success", "Your password has been changed.")]
check("auth", "a message is kept when the old session ends", "password has been changed" in text(c, "/login"))
q("UPDATE users SET session_version=0 WHERE username='rev.p1'"); C["rev.p1"] = client("rev.p1")
page = text(guest, "/login", next="/matches/5")
check("auth", "register and forgot password keep the page the visitor wanted", all(f'href="{p}?next=/matches/5"' in page for p in ("/register", "/forgot-password")))
check("auth", "a logged-in user goes on to the wanted page", C["rev.p1"].get("/login?next=/teams/").location == "/teams/"
      and C["rev.p1"].get("/login?next=//evil.example").location == "/profile", C["rev.p1"].get("/login?next=/teams/").location)
form = {"username": "rev.next", "email": "rev.next@example.com", "password": "password123", "full_name": "Next", "city": "Ankara"}
r = client().post("/register?next=/teams/", data=form)
check("auth", "after registering the wanted page opens", r.location == "/teams/", r.location)
bad = [m for m in ("a@..b", "a@b..co", ".a@b.co", "a..b@b.co", "a@b.co.", "a@.b.co") if
       "valid e-mail" not in fl(client().post("/register", data={**form, "username": "rev.mail", "email": m}))]
check("auth", "e-mail addresses with misplaced dots are refused", not bad, bad)
q("UPDATE users SET role='user' WHERE role='admin' AND username<>'admin'")
check("users", "the last administrator is not told to do something the site cannot do", "Make another user" not in text(admin, "/profile/delete") and "only active administrator" in text(admin, "/profile/delete"))

# 16. invitations
BB = one("SELECT sport_id FROM sports WHERE name='Basketball'")
top = q("SELECT u.user_id, u.username FROM users u WHERE u.username IN ('rev.new','rev.p3') ORDER BY u.username")
old = q("SELECT match_id FROM matches m JOIN venues v USING (venue_id) WHERE v.sport_id=%s AND m.status='completed' LIMIT 3", (FB,))
q("UPDATE player_reviews SET rating=3 WHERE rating>3 AND match_id IN (SELECT match_id FROM matches JOIN venues USING (venue_id) WHERE sport_id=%s)", (FB,))
for (m,) in old:
    for uid, _ in top + [(U["rev.m1"], "")]:
        q("INSERT INTO match_participants (match_id,user_id,side) VALUES (%s,%s,'home'),(%s,%s,'away') ON CONFLICT DO NOTHING", (m, uid, m, U["rev.org"]))
        q("INSERT INTO player_reviews (match_id,reviewer_id,reviewed_id,rating) VALUES (%s,%s,%s,5)", (m, U["rev.org"], uid))
def rated(c, name): return "".join(row_of(text(c, "/reports/top-rated", sport="Football", page=n), f">{name}<") for n in (1, 2, 3))
check("reviews", "top-rated players can be invited to a team of that sport", f"team_id={T1}" in rated(C["rev.cap1"], "rev.p3") and "Invite</a>" in rated(C["rev.cap1"], "rev.p3"))
check("reviews", "a member of the team is not offered for an invitation", rated(C["rev.cap1"], "rev.m1") and "Invite</a>" not in rated(C["rev.cap1"], "rev.m1"))
q("UPDATE teams SET sport_id=%s WHERE team_id=%s", (BB, T1))
check("reviews", "a football player is not offered to a basketball team", "Invite</a>" not in rated(C["rev.cap1"], "rev.p3"))
q("UPDATE teams SET sport_id=%s WHERE team_id=%s", (FB, T1))
page = text(C["rev.cap1"], "/requests/")
check("requests", "the invitation form names the sport of each team", re.search(r"<option[^>]*>Football – Işıklı Şahinler", page) is not None)
r = C["rev.cap1"].post("/requests/invite", data={"team_id": T1, "username": "nobody.here", "message": "Come and play"}, follow_redirects=True)
page = r.get_data(as_text=True)
check("requests", "a refused invitation keeps the typed values", 'value="nobody.here"' in page and 'value="Come and play"' in page and "No player" in fl(r), fl(r))
r = C["rev.p1"].post("/requests/apply", data={"team_id": T1, "message": "y" * 301}, follow_redirects=True)
check("requests", "a refused application keeps the typed values", "y" * 301 in r.get_data(as_text=True) and f'value="{T1}" selected' in r.get_data(as_text=True))
C["rev.p1"].post("/requests/apply", data={"team_id": T1}); req = one("SELECT request_id FROM team_requests WHERE team_id=%s AND user_id=%s AND status='pending'", (T1, U["rev.p1"]))
suspend(U["rev.p1"]); page = text(C["rev.cap1"], "/requests/"); suspend(U["rev.p1"], True); C["rev.p1"] = client("rev.p1")
check("requests", "a suspended applicant has no accept button", f"/requests/{req}/accept" not in page and f"/requests/{req}/reject" in page)
C["rev.p1"].post(f"/requests/{req}/withdraw")
check("requests", "the history names the sport", "Football" in row_of(text(C["rev.p1"], "/requests/").split("History")[1], "Işıklı"))

# 17. messages
q("INSERT INTO messages (sender_id, recipient_id, body) VALUES (%s,%s,'Hello'),(%s,%s,'Hi')", (U["rev.p1"], U["rev.cap1"], U["rev.cap1"], U["rev.p1"]))
check("messages", "open direct conversations are listed", f'href="/messages/direct/{U["rev.p1"]}"' in text(C["rev.cap1"], "/messages/"))
C["rev.org"].post("/matches/new", data=match_data("2030-07-03", title="Called off")); mid = last_match(); C["rev.org"].post(f"/matches/{mid}/cancel")
page = text(C["rev.org"], "/messages/")
check("messages", "the board of a cancelled match says so", "cancelled" in (re.search(r"<li>(?:(?!</li>).)*Called off.*?</li>", page, re.S) or [""])[0]
      and "cancelled" in text(C["rev.org"], f"/messages/match/{mid}"))
check("messages", "the page title is the name of the conversation", "Işıklı Şahinler" in re.search(r"<title>(.*?)</title>", text(C["rev.cap1"], f"/messages/team/{T1}"), re.S)[1])
r = C["rev.p1"].post(f"/messages/team/{T1}", data={"body": "Hello"})
check("messages", "a refused message has a clear reason", r.status_code == 403 and "member of this team" in r.get_data(as_text=True))
n0 = one("SELECT COUNT(*) FROM messages")
r = C["rev.cap1"].post(f"/messages/team/{T1}", data={"body": "\u200b\u200d\ufeff \u2800\u3164"}, follow_redirects=True)
check("messages", "a message without any visible character is refused", one("SELECT COUNT(*) FROM messages") == n0 and "empty" in fl(r), fl(r))
r = C["rev.cap1"].post(f"/messages/team/{T1}", data={"body": "👨\u200d👩\u200d👧"})
check("messages", "an emoji made of several characters is accepted", one("SELECT COUNT(*) FROM messages") == n0 + 1)
C["rev.p1"].post(f"/users/{U['rev.p1']}/edit", data={"full_name": "\u200b\u2060", "city": "Ankara"})
C["rev.p1"].post("/teams/new", data={"name": "\u200b", "sport_id": FB, "city": "Ankara"})
C["rev.p1"].post("/matches/new", data=match_data("2030-07-04", title="\u200b"))
check("all", "names and titles need a visible character", one("SELECT (SELECT COUNT(*) FROM users WHERE full_name=E'\\u200b\\u2060')+(SELECT COUNT(*) FROM teams WHERE name=E'\\u200b')+(SELECT COUNT(*) FROM matches WHERE title=E'\\u200b')") == 0)
gone = new_user("rev.gone"); q("INSERT INTO team_members (team_id, user_id) VALUES (%s,%s)", (T1, gone))
q("INSERT INTO messages (sender_id, team_id, body) VALUES (%s,%s,'left behind')", (gone, T1)); q("DELETE FROM users WHERE user_id=%s", (gone,))
check("admin", "messages of a deleted user are found by the shown name", "left behind" in text(admin, "/admin/messages", q=f"Deleted user #{gone}"))

# 18. page numbers after the end, and long reports in pages
bad = []
for c, path, key in ((guest, "/venues/", "page"), (guest, f"/venues/{V1}", "page"), (guest, "/venues/popularity", "page"), (guest, "/venues/popularity", "annual_page"),
                     (admin, "/sports/", "page"), (C["rev.cap1"], f"/messages/team/{T1}", "page"), (guest, "/reports/active-players", "page"), (guest, "/reports/top-rated", "page")):
    page = text(c, path, **{key: 9999})
    if not re.search(r"Page (\d+) of \1\b", page) or "Page 9999" in page: bad.append(f"{path}?{key}")
for key in ("teams_page", "matches_page", "contacts_page", "direct_page"):
    if "Page 9999" in text(C["rev.cap1"], "/messages/", **{key: 9999}): bad.append(key)
check("all", "a page number after the end shows the last page", not bad, bad)
page = text(guest, "/reports/active-players", sport_id=FB)
check("reports", "active players link to their profiles, 20 per page", 1 <= page.count('class="cell-main" href="/users/') <= 20)
check("reports", "top-rated players come 20 per page", text(guest, "/reports/top-rated").count('class="cell-main"') == 20)

# 19. every field has a name for screen readers
class Fields(HTMLParser):
    def __init__(s): super().__init__(); s.depth = 0; s.ids = set(); s.found = []
    def handle_starttag(s, tag, attrs):
        a = dict(attrs)
        if tag == "label":
            s.depth += 1; s.ids.add(a.get("for"))
        if tag in ("input", "select", "textarea") and a.get("type") != "hidden" and not s.depth and not a.get("aria-label"): s.found.append((a.get("id"), a.get("name")))
    def handle_endtag(s, tag):
        if tag == "label": s.depth -= 1
C["rev.org"].post("/matches/new", data=match_data("2030-07-05")); mid = last_match(); C["rev.p1"].post(f"/matches/{mid}/join", data={"side": "away"})
q("UPDATE matches SET start_time=LOCALTIMESTAMP - INTERVAL '2 hours', end_time=LOCALTIMESTAMP - INTERVAL '1 hour' WHERE match_id=%s", (mid,))
bad = []
for c, path in [(guest, p) for p in ("/users", "/teams/", "/teams/statistics", "/venues/", "/matches/", "/reports/active-players", "/reports/top-rated", "/login", "/register", "/forgot-password")] + \
               [(admin, p) for p in ("/admin/users", "/admin/reviews", "/admin/messages", "/venues/new", "/sports/new")] + \
               [(C["rev.cap1"], p) for p in ("/requests/", f"/teams/{T1}", f"/teams/{T1}/edit", f"/teams/{T1}/propose", "/teams/new", f"/users/{U['rev.cap1']}", f"/users/{U['rev.cap1']}/edit", "/messages/")] + \
               [(C["rev.org"], p) for p in ("/reviews", "/matches/new", f"/matches/{mid}/result", "/matches/finder")]:
    f = Fields(); f.feed(c.get(path).get_data(as_text=True))
    bad += [f"{path}: {name}" for i, name in f.found if i is None or i not in f.ids]
check("all", "every form field has a label", not bad, "; ".join(bad))

# 20. menu, titles, prices, small form details
def active(c, path): return [unescape(x) for x in re.findall(r'class="active"[^>]*>([^<]*)<', c.get(path).get_data(as_text=True))]
check("all", "a player's reviews belong to Players in the menu", active(guest, f"/players/{U['rev.m1']}/reviews") == ["Players"], active(guest, f"/players/{U['rev.m1']}/reviews"))
check("all", "the sport forms belong to Sports in the admin menu", active(admin, "/sports/new") == ["Admin", "Sports"], active(admin, "/sports/new"))
q("UPDATE venues SET hourly_price=72450 WHERE venue_id=%s", (V2,)); page = text(guest, f"/venues/{V2}")
check("venues", "a venue page has the venue's name as title", "<title>Review B</title>" in page)
check("venues", "prices have a thousands separator", "₺72,450.00" in page and "₺72,450.00" in text(guest, "/venues/", city="Ankara"))
page = text(C["rev.org"], "/matches/new")
check("matches", "the match form asks no seconds and can be cancelled", 'step="1"' not in page and ">Cancel</a>" in page)
C["rev.org"].post("/matches/new", data=match_data("2030-07-06")); mid2 = last_match()
check("matches", "the edit form shows the saved time without seconds", 'value="2030-07-06T10:00"' in text(C["rev.org"], f"/matches/{mid2}/edit"))
page = text(admin, "/admin/users", status="zz")
check("admin", "an unknown status filter shows all users", f"({one('SELECT COUNT(*) FROM users')})" in page)

# 21. team pages
tx = new_team("Review Gone", U["rev.p2"])
q("""INSERT INTO matches (venue_id, organizer_id, home_team_id, away_team_id, title, start_time, end_time, capacity, min_skill, max_skill, status)
     VALUES (%s,%s,%s,%s,'Old rivals','2020-01-01 10:00','2020-01-01 11:00',4,1,5,'completed')""", (V1, U["rev.p3"], T2, tx)); old_mid = last_match()
q("INSERT INTO match_results (match_id, home_score, away_score) VALUES (%s,1,0)", (old_mid,)); q("DELETE FROM teams WHERE team_id=%s", (tx,))
check("teams", "a deleted opponent is called a deleted team", "Review Rivals vs deleted team" in text(guest, f"/teams/{T2}"))
check("teams", "the delete page says that the message board is erased", "message board" in text(C["rev.cap1"], f"/teams/{T1}/delete"))
C["rev.cap1"].post(f"/teams/{T1}/propose", data=match_data("2030-07-07", away_team_id=T2)); mid = last_match()
page = text(C["rev.cap2"], f"/matches/{mid}")
check("teams", "the invited captain can answer on the match page", f"/teams/matches/{mid}/accept" in page and f"/teams/matches/{mid}/reject" in page)
page = text(C["rev.cap1"], f"/matches/{mid}")
check("teams", "the proposing captain can withdraw on the match page", f"/teams/matches/{mid}/withdraw" in page and "/accept" not in page and "Waiting for" in page)
page = text(C["rev.p1"], f"/matches/{mid}")
check("teams", "others only see that the proposal waits for an answer", "Waiting for" in page and f"/teams/matches/{mid}/" not in page)

# 22. match pages
C["rev.org"].post(f"/matches/{mid2}/cancel")
r = C["rev.org"].post(f"/matches/{mid2}/edit", data=match_data("2030-07-06"))
check("matches", "an old edit form of a cancelled match leads to the match page", r.status_code == 302 and r.location.endswith(f"/matches/{mid2}"), r.status_code)
C["rev.cap2"].post(f"/teams/matches/{mid}/accept")
check("matches", "a guest of a team match is told who can join", "Log in to join<" not in text(guest, f"/matches/{mid}") and "members of the two teams" in text(guest, f"/matches/{mid}"))
done = q("""SELECT m.match_id FROM matches m WHERE m.title='Review match' AND m.end_time BETWEEN LOCALTIMESTAMP-INTERVAL '3 hours' AND LOCALTIMESTAMP
            AND EXISTS (SELECT 1 FROM match_participants p WHERE p.match_id=m.match_id AND p.user_id=%s) ORDER BY 1 DESC LIMIT 1""", (U["rev.p1"],))[0][0]
check("matches", "players can be rated from the match page", "Rate the players" in text(C["rev.p1"], f"/matches/{done}"))
C["rev.p1"].post("/reviews/new", data={"match_id": done, "reviewed_id": U["rev.org"], "rating": 4})
check("matches", "no rate button when everybody is rated", "Rate the players" not in text(C["rev.p1"], f"/matches/{done}"))
for d in range(10, 17): C["rev.p2"].post("/matches/new", data=match_data(f"2030-08-{d}"))
n = one("SELECT COUNT(*) FROM match_participants JOIN matches m USING (match_id) WHERE user_id=%s AND m.status IN ('open','full') AND m.end_time>LOCALTIMESTAMP", (U["rev.p2"],))
page = text(C["rev.p2"], f"/users/{U['rev.p2']}")
check("users", "a shortened match list says how many there are", f"Showing 5 of {n}" in page and 'href="/matches/history"' in page.split("Upcoming and current matches")[1])

# 23. reviews
q("DELETE FROM match_results WHERE match_id=%s", (done,)); q("UPDATE matches SET status='completed' WHERE match_id=%s", (done,))
suspend(U["rev.p1"]); n0 = one("SELECT COUNT(*) FROM player_reviews")
r = C["rev.org"].post("/reviews/new", data={"match_id": done, "reviewed_id": U["rev.p1"], "rating": 4}, follow_redirects=True)
check("reviews", "a suspended player cannot be rated", one("SELECT COUNT(*) FROM player_reviews") == n0 and "suspended" in fl(r), fl(r))
suspend(U["rev.p1"], True); C["rev.p1"] = client("rev.p1")
q("UPDATE match_participants SET status='no_show' WHERE match_id=%s", (done,))
r = C["rev.org"].post("/reviews/new", data={"match_id": done, "reviewed_id": U["rev.p1"], "rating": 4}, follow_redirects=True)
check("reviews", "the reason for a match that was not played is right", "not played" in fl(r) and "7-day" not in fl(r), fl(r))
rid = one("SELECT review_id FROM player_reviews WHERE match_id=%s AND reviewer_id=%s", (done, U["rev.p1"]))
r = C["rev.p1"].get(f"/reviews/{rid}/edit", follow_redirects=True)
check("reviews", "the same reason is given when changing a review", "not played" in fl(r) and "7-day" not in fl(r), fl(r))

# 24. sport names in Turkish capital letters
q("INSERT INTO sports (name, players_per_side) VALUES ('Işıklı yüzme', 1)")
r = admin.post("/sports/new", data={"name": "IŞIKLI YÜZME", "players_per_side": 1})
check("sports", "a sport name in Turkish capital letters is a duplicate", one("SELECT COUNT(*) FROM sports WHERE name='IŞIKLI YÜZME'") == 0 and "already exists" in fl(r), fl(r))

passed = sum(1 for r in R if r[2])
print(f"\n{passed}/{len(R)} checks passed")
sys.exit(0 if passed == len(R) else 1)
