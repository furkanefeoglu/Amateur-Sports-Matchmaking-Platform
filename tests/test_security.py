"""Security tests: one or more checks for every finding of the database security test report
(Y-1 … Y-3, O-1 … O-4, D-1 … D-7). Owner: Furkan Efeoğlu (team leader)

    python tests/test_security.py

Like the other test scripts it builds a separate database (<your database>_test) with the tables and
sample data. The web application in this test connects with the least-privilege role (sports_app),
exactly as run.py does, so the normal pages are also checked to work without administrator rights.
Every check prints PASS or FAIL; the exit code is 1 if any check fails.
"""
import io
import logging
import os
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "sql" / "seed"))

load_dotenv(ROOT / ".env")
admin_info = psycopg.conninfo.conninfo_to_dict(os.environ["DATABASE_URL"])
admin_info["dbname"] = admin_info["dbname"] + "_test"
TEST_URL = psycopg.conninfo.make_conninfo(**admin_info)
os.environ["DATABASE_URL"] = TEST_URL

# the application role on the test database (same role and password as APP_DATABASE_URL, if set)
app_info = psycopg.conninfo.conninfo_to_dict(
    os.environ.get("APP_DATABASE_URL") or "postgresql://sports_app:test-only-Pass-2026@localhost:5432/x")
app_info.update(host=admin_info.get("host", "localhost"), port=admin_info.get("port", "5432"),
                dbname=admin_info["dbname"])
APP_URL = psycopg.conninfo.make_conninfo(**app_info)

import setup_db  # noqa: E402
import seed  # noqa: E402

setup_db.create_database_if_missing(TEST_URL)
setup_db.create_tables(TEST_URL)
with psycopg.connect(TEST_URL) as _c:
    seed.seed(_c)
setup_db.create_app_role(TEST_URL, APP_URL)

from app import create_app  # noqa: E402

os.environ.pop("SHOW_RESET_LINK", None)
os.environ.pop("SESSION_COOKIE_SECURE", None)
app = create_app(database_url=APP_URL)  # as run.py: the app role, not the administrator
results = []


def check(code, name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  [{code}] {name}" + (f"  ({detail})" if detail and not ok else ""))


def sql(statement, params=None, url=TEST_URL):
    with psycopg.connect(url) as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else cur.rowcount


def one(statement, params=None):
    return sql(statement, params)[0][0]


def flashes(response):
    return re.findall(r'class="flash \w+">([^<]*)<', response.get_data(as_text=True))


def client(ip="127.0.0.1"):
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = ip
    return c


def login(c, name, password="password123"):
    return c.post("/login", data={"username": name, "password": password}, follow_redirects=True)


def logged_in(c):
    return "/login" not in c.get("/profile").headers.get("Location", "/login")


PW = generate_password_hash("password123")
admin_name = one("SELECT username FROM users WHERE role = 'admin' ORDER BY user_id LIMIT 1")
admin_email = one("SELECT email FROM users WHERE username = %s", (admin_name,))

# ---------------------------------------------------------------- Y-1 and O-4: reset link
print("\n== Y-1 / O-4  Password reset link is not shown or logged")
run_py = (ROOT / "run.py").read_text(encoding="utf-8")
check("Y-1", "run.py does not hard-code debug=True",
      "debug=True" not in run_py and 'os.environ.get("FLASK_DEBUG") == "1"' in run_py)
check("Y-1", "the application is not in debug mode by default", not app.debug)
check("Y-1", "SHOW_RESET_LINK is off by default", app.config["SHOW_RESET_LINK"] is False)
log_stream = io.StringIO()
handler = logging.StreamHandler(log_stream)
app.logger.addHandler(handler)
app.logger.setLevel(logging.DEBUG)
attacker = client("203.0.113.66")
r = attacker.post("/forgot-password", data={"email": admin_email}, follow_redirects=True)
page = r.get_data(as_text=True)
check("Y-1", "a reset request for the admin e-mail does not show the link on the page",
      "/reset-password/" not in page)
check("Y-1", "the answer is the same generic message as for unknown addresses",
      flashes(r) == flashes(client("203.0.113.67").post("/forgot-password", data={"email": "nobody@example.com"},
                                                         follow_redirects=True)))
check("O-4", "the reset link (token) is not written to the log", "/reset-password/" not in log_stream.getvalue())
check("Y-1", "the attacker is not logged in as the admin", not logged_in(attacker))
app.logger.removeHandler(handler)
sql("DELETE FROM password_reset_tokens")

# ---------------------------------------------------------------- Y-2: secret key
print("\n== Y-2  SECRET_KEY must be strong")
saved_key = os.environ.get("SECRET_KEY")
for weak in ("change-me", "dev-only-secret", "short", ""):
    os.environ["SECRET_KEY"] = weak
    try:
        create_app(database_url=APP_URL)
        refused = False
    except RuntimeError:
        refused = True
    check("Y-2", f"the app refuses to start with SECRET_KEY={weak!r}", refused)
os.environ["SECRET_KEY"] = saved_key
check("Y-2", "the configured key is long and not a known default",
      len(app.secret_key) >= 16 and app.secret_key not in ("change-me", "dev-only-secret"))
# a cookie signed with the old public default is not accepted
from flask import Flask  # noqa: E402
from flask.sessions import SecureCookieSessionInterface  # noqa: E402

forger = Flask("forger")
forger.secret_key = "change-me"
forged = SecureCookieSessionInterface().get_signing_serializer(forger).dumps(
    {"user_id": one("SELECT user_id FROM users WHERE username = %s", (admin_name,)), "sv": 0})
fc = client()
fc.set_cookie("session", forged, domain="localhost")
check("Y-2", "a session cookie forged with 'change-me' gives no access to /admin/users",
      fc.get("/admin/users").status_code == 302)

# ---------------------------------------------------------------- Y-3: least privilege
print("\n== Y-3  The web application uses a least-privilege role")
role = app_info["user"]
check("Y-3", f"role {role} is not a superuser and cannot create roles or databases",
      sql("SELECT NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb FROM pg_roles WHERE rolname = %s",
          (role,))[0][0])
check("Y-3", "the app is configured with that role", f"user={role}" in app.config["DATABASE_URL"]
      or f"//{role}:" in app.config["DATABASE_URL"])


def app_role_error(statement):
    try:
        with psycopg.connect(APP_URL) as conn:
            conn.execute(statement)
            conn.rollback()
        return None
    except psycopg.Error as error:
        return type(error).__name__


check("Y-3", "the role can read rows", app_role_error("SELECT COUNT(*) FROM users") is None)
check("Y-3", "the role cannot DROP a table", app_role_error("DROP TABLE matches") == "InsufficientPrivilege")
check("Y-3", "the role cannot CREATE a table", app_role_error("CREATE TABLE x (id INT)") == "InsufficientPrivilege")
check("Y-3", "the role cannot ALTER a table",
      app_role_error("ALTER TABLE users ADD COLUMN x INT") == "InsufficientPrivilege")
check("Y-3", "the role cannot read server files",
      app_role_error("SELECT pg_read_file('/etc/passwd')") == "InsufficientPrivilege")
check("Y-3", "the role cannot run programs (COPY … FROM PROGRAM)",
      app_role_error("COPY users (username) FROM PROGRAM 'id'") == "InsufficientPrivilege")

# ---------------------------------------------------------------- O-1: cross-site requests
print("\n== O-1  Requests from another site are refused")
victim = client()
login(victim, "demo")
other = one("SELECT user_id FROM users WHERE username <> 'demo' AND is_active LIMIT 1")
r = victim.post("/profile/delete", data={"password": "password123"}, headers={"Origin": "https://evil.example"})
check("O-1", "a POST with a foreign Origin header gets 403", r.status_code == 403)
r = victim.post("/logout", headers={"Referer": "https://evil.example/page"})
check("O-1", "a POST with a foreign Referer (and no Origin) gets 403", r.status_code == 403)
r = victim.post("/logout", headers={"Origin": "null"})
check("O-1", "a POST with Origin: null (sandboxed page) gets 403", r.status_code == 403)
check("O-1", "the user is still logged in and the account still exists",
      logged_in(victim) and one("SELECT COUNT(*) FROM users WHERE username = 'demo'") == 1)
r = victim.post("/messages/direct", data={"target": other, "content": "hi"}, headers={"Origin": "http://localhost"})
check("O-1", "a POST from the site itself still works", r.status_code != 403)
check("O-1", "GET requests are not affected", victim.get("/users", headers={"Origin": "https://evil.example"}).status_code == 200)
check("O-1", "session cookie is HttpOnly and SameSite=Lax",
      app.config["SESSION_COOKIE_HTTPONLY"] and app.config["SESSION_COOKIE_SAMESITE"] == "Lax")

# ---------------------------------------------------------------- O-2 and D-1: lockout
print("\n== O-2 / D-1  Login lockout")
sql("DELETE FROM login_attempts")
attacker = client("203.0.113.10")
for _ in range(5):
    login(attacker, admin_name, "wrong")
r = login(attacker, admin_name)
check("O-2", "the attacker's IP address is locked after 5 wrong passwords", any("Try again" in f for f in flashes(r)))
owner = client("198.51.100.5")
check("O-2", "the real owner can still log in from another IP address",
      "Welcome back!" in flashes(login(owner, admin_name)))
check("O-2", "a lock is stored for one account + IP pair",
      one("SELECT COUNT(*) FROM login_attempts WHERE locked_until > LOCALTIMESTAMP") == 1)
for _ in range(5):
    login(attacker, "no.such.player", "wrong")
r_unknown = login(attacker, "no.such.player", "wrong")
check("D-1", "an unknown name is locked the same way (same message as a real account)",
      any("Try again" in f for f in flashes(r_unknown)))
fresh = client("203.0.113.11")
check("D-1", "wrong password and unknown name give the same message",
      flashes(login(fresh, "demo", "bad")) == flashes(login(fresh, "nobody.at.all", "bad")))
import time  # noqa: E402


def timed(name):
    c = client("192.0.2.77")
    start = time.perf_counter()
    login(c, name, "bad")
    return time.perf_counter() - start


known = sorted(timed("demo") for _ in range(5))[2]
unknown = sorted(timed("no.such.name") for _ in range(5))[2]
check("D-1", "an unknown name takes about as long as a wrong password",
      0.5 < unknown / known < 2, f"known {known * 1000:.0f} ms, unknown {unknown * 1000:.0f} ms")
sql("DELETE FROM login_attempts")

# ---------------------------------------------------------------- O-3: sessions after reset
print("\n== O-3  Old sessions end after a password reset")
app.config["SHOW_RESET_LINK"] = True  # local demo mode, to read the link in this test
stolen = client("203.0.113.20")
login(stolen, "demo")
check("O-3", "a (stolen) session is open", logged_in(stolen))
r = client().post("/forgot-password", data={"email": one("SELECT email FROM users WHERE username = 'demo'")},
                  follow_redirects=True)
link = re.search(r"http://localhost(/reset-password/[^\s<\"]+)", r.get_data(as_text=True)).group(1)
client().post(link, data={"password": "brand-new-pass1", "confirm": "brand-new-pass1"})
check("O-3", "the old session is logged out after the reset", not logged_in(stolen))
check("O-3", "the new password works", "Welcome back!" in flashes(login(client(), "demo", "brand-new-pass1")))
app.config["SHOW_RESET_LINK"] = False
sql("UPDATE users SET password_hash = %s WHERE username = 'demo'", (PW,))
sql("DELETE FROM login_attempts")
s2 = client()
login(s2, "demo")
sql("UPDATE users SET is_active = FALSE WHERE username = 'demo'")
check("O-3", "a suspended user's open session ends at the next request", not logged_in(s2))
sql("UPDATE users SET is_active = TRUE WHERE username = 'demo'")

# ---------------------------------------------------------------- D-2: headers and cookie
print("\n== D-2  Security headers and Secure cookie")
h = client().get("/").headers
for name, expected in [("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                       ("Referrer-Policy", None), ("Content-Security-Policy", "frame-ancestors 'none'")]:
    check("D-2", f"{name} header is sent", name in h and (expected is None or expected in h[name]), h.get(name, ""))
os.environ["SESSION_COOKIE_SECURE"] = "1"
secure_app = create_app(database_url=APP_URL)
os.environ.pop("SESSION_COOKIE_SECURE")
sc = secure_app.test_client()
r = sc.post("/login", data={"username": "demo", "password": "password123"})
check("D-2", "with SESSION_COOKIE_SECURE=1 (HTTPS) the cookie has the Secure flag",
      "Secure" in r.headers.get("Set-Cookie", ""), r.headers.get("Set-Cookie", ""))

# ---------------------------------------------------------------- D-3: huge numbers
print("\n== D-3  Huge numbers in forms")
u = client()
login(u, "demo")
for value in ("99999999999", "2147483648", "-1", "abc"):
    r = u.post("/profile/sports", data={"sport_id": value, "skill_level": "3"})
    check("D-3", f"POST /profile/sports with sport_id={value} does not give 500", r.status_code < 500, r.status_code)

# ---------------------------------------------------------------- D-4 and D-7: team proposals
print("\n== D-4 / D-7  Team match proposals")
ids = {}
for name in ("sec.cap.home", "sec.cap.away", "sec.cap.noprofile"):
    ids[name] = one("""INSERT INTO users (username, email, password_hash, full_name, city)
                       VALUES (%s, %s, %s, %s, 'İstanbul') RETURNING user_id""",
                    (name, name + "@example.com", PW, name))
with psycopg.connect(TEST_URL) as conn:
    sport = conn.execute("SELECT sport_id FROM sports ORDER BY sport_id LIMIT 1").fetchone()[0]
    venues = [v[0] for v in conn.execute(
        "SELECT venue_id FROM venues WHERE sport_id = %s ORDER BY venue_id LIMIT 5", (sport,)).fetchall()]
    teams = {}
    for label, cap in (("home", "sec.cap.home"), ("away", "sec.cap.away"), ("noprof", "sec.cap.noprofile")):
        teams[label] = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                                       VALUES (%s, %s, %s, 'İstanbul') RETURNING team_id""",
                                    (sport, ids[cap], f"Security {label}")).fetchone()[0]
        conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (teams[label], ids[cap]))
    for cap in ("sec.cap.home", "sec.cap.away"):
        conn.execute("INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)",
                     (ids[cap], sport))
now = datetime.now().replace(second=0, microsecond=0)
day = 0


def propose(c, team, venue, start, hours=2, away=None):
    return c.post(f"/teams/{team}/propose", follow_redirects=True, data={
        "away_team_id": away or teams["away"], "venue_id": venue, "title": "",
        "start_time": start.strftime("%Y-%m-%dT%H:%M"),
        "end_time": (start + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M"),
        "capacity": "4", "min_skill": "1", "max_skill": "5"})


def pending(team):
    return one("SELECT COUNT(*) FROM matches WHERE home_team_id = %s AND status = 'pending'", (team,))


home = client()
login(home, "sec.cap.home")
base = now + timedelta(days=400)
r = propose(home, teams["home"], venues[0], base, hours=39)
check("D-4", "a 39-hour proposal is refused (at most 4 hours)", any("at most" in f for f in flashes(r)) and pending(teams["home"]) == 0)
r = propose(home, teams["home"], venues[0], now + timedelta(hours=3))
check("D-4", "a proposal starting within 24 hours is refused", any("24 hours" in f for f in flashes(r)) and pending(teams["home"]) == 0)
for i in range(3):
    propose(home, teams["home"], venues[i % len(venues)], base + timedelta(days=i))
check("D-4", "3 open proposals are allowed", pending(teams["home"]) == 3)
r = propose(home, teams["home"], venues[0], base + timedelta(days=10))
check("D-4", "a 4th unanswered proposal is refused", any("unanswered" in f for f in flashes(r)) and pending(teams["home"]) == 3)
# an unanswered proposal that is now less than 24 hours away no longer holds the venue
blocker = one("SELECT match_id FROM matches WHERE home_team_id = %s ORDER BY match_id LIMIT 1", (teams["home"],))
soon = now + timedelta(hours=5)
sql("UPDATE matches SET start_time = %s, end_time = %s WHERE match_id = %s", (soon, soon + timedelta(hours=2), blocker))
away = client()
login(away, "sec.cap.away")
r = away.post(f"/teams/matches/{blocker}/accept", follow_redirects=True)
check("D-4", "a proposal can no longer be accepted 24 hours before its start", any("expired" in f for f in flashes(r)))
venue_of_blocker = one("SELECT venue_id FROM matches WHERE match_id = %s", (blocker,))
r = away.post("/matches/new", follow_redirects=True, data={
    "title": "Same slot", "venue_id": venue_of_blocker, "capacity": "4", "min_skill": "1", "max_skill": "5",
    "start_time": soon.strftime("%Y-%m-%dT%H:%M"), "end_time": (soon + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")})
check("D-4", "another player can book the slot of the expired proposal",
      one("SELECT COUNT(*) FROM matches WHERE title = 'Same slot' AND status = 'open'") == 1, str(flashes(r)))
check("D-4", "the expired proposal is cancelled", one("SELECT status FROM matches WHERE match_id = %s", (blocker,)) == "cancelled")
check("D-4", "an expired proposal does not count toward the limit of 3",
      one("""SELECT COUNT(*) FROM matches WHERE home_team_id = %s AND status = 'pending'
             AND start_time > LOCALTIMESTAMP + INTERVAL '24 hours'""", (teams["home"],)) == 2)

noprof = client()
login(noprof, "sec.cap.noprofile")
r = propose(noprof, teams["noprof"], venues[0], base + timedelta(days=20))
check("D-7", "a captain without a profile for the sport cannot propose a match",
      pending(teams["noprof"]) == 0 and any("profile" in f.lower() for f in flashes(r)), str(flashes(r)))
r = propose(home, teams["home"], venues[1], base + timedelta(days=30), away=teams["noprof"])
target = one("SELECT match_id FROM matches WHERE home_team_id = %s AND away_team_id = %s", (teams["home"], teams["noprof"]))
r = noprof.post(f"/teams/matches/{target}/accept", follow_redirects=True)
check("D-7", "a captain without a profile for the sport cannot accept a proposal",
      one("SELECT status FROM matches WHERE match_id = %s", (target,)) == "pending")
sql("UPDATE user_sport_profiles SET skill_level = 1 WHERE user_id = %s", (ids["sec.cap.away"],))
sql("UPDATE matches SET min_skill = 4 WHERE match_id = %s", (target,))
clash = one("""SELECT match_id FROM matches WHERE home_team_id = %s AND status = 'pending'
               AND start_time > LOCALTIMESTAMP + INTERVAL '24 hours' ORDER BY match_id LIMIT 1""", (teams["home"],))
sql("UPDATE matches SET min_skill = 4 WHERE match_id = %s", (clash,))
r = away.post(f"/teams/matches/{clash}/accept", follow_redirects=True)
check("D-7", "a captain outside the skill range cannot accept",
      one("SELECT status FROM matches WHERE match_id = %s", (clash,)) == "pending", str(flashes(r)))

# ---------------------------------------------------------------- D-5: no write on every request
print("\n== D-5  Pages do not write to the database on every request")
sql("UPDATE matches SET status = 'completed' WHERE status IN ('open', 'full') AND end_time <= LOCALTIMESTAMP")
holder = psycopg.connect(TEST_URL)
holder.execute("LOCK TABLE matches IN SHARE MODE")  # blocks any UPDATE of matches, not reads
answer = {}
worker = threading.Thread(target=lambda: answer.update(code=client().get("/").status_code), daemon=True)
worker.start()
worker.join(10)
blocked = worker.is_alive()
holder.rollback()
holder.close()
worker.join(10)
check("D-5", "with no ended match, a page view does not UPDATE matches (it is not blocked by a SHARE lock)",
      not blocked and answer.get("code") == 200)

# ---------------------------------------------------------------- D-6: birth date
print("\n== D-6  Birth date is private")
person = sql("SELECT user_id, username, birth_date FROM users WHERE birth_date IS NOT NULL AND is_active LIMIT 1")[0]
date_text = person[2].strftime("%d.%m.%Y")
check("D-6", "a guest does not see the birth date", date_text not in client().get(f"/users/{person[0]}").get_data(as_text=True))
viewer = client()
login(viewer, "demo")
check("D-6", "another player does not see the birth date",
      person[1] == "demo" or date_text not in viewer.get(f"/users/{person[0]}").get_data(as_text=True))
owner = client()
login(owner, person[1])
check("D-6", "the owner still sees the own birth date", date_text in owner.get(f"/users/{person[0]}").get_data(as_text=True))

# ---------------------------------------------------------------- the app works with the app role
print("\n== The normal pages work with the least-privilege role")
adm = client()
login(adm, admin_name)
bad = []
for path in ("/", "/users", "/venues/", "/teams/", "/matches/", "/matches/history", "/requests/", "/reviews",
             "/messages/", "/reports/active-players", "/venues/popularity", "/teams/statistics",
             "/matches/finder", "/reports/top-rated", "/admin/users", "/admin/reviews", "/sports/"):
    code = adm.get(path).status_code
    if code >= 500:
        bad.append(f"{path} -> {code}")
check("Y-3", "every main page opens without an error as admin (with the app role)", not bad, "; ".join(bad))

print(f"\n{sum(results)} / {len(results)} checks passed")
sys.exit(0 if all(results) else 1)
