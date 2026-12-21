"""Edge-case tests for users, user_sport_profiles, password_reset_tokens, login and admin pages.
Owner: Furkan Efeoğlu

    python tests/test_users_auth.py

The tests build a separate database (<your database>_test) with the tables and sample data,
so your own database is not touched. Every check prints PASS or FAIL; the exit code is 1 if any check fails.
"""
import os
import re
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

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
    return [m for _, m in re.findall(r'class="flash (\w+)">([^<]*)', resp.get_data(as_text=True))]


def login(client, username, password="password123"):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def one(statement, params=None):
    return sql(statement, params)[0][0]


# ---------------------------------------------------------------- database constraints
print("\n== Database constraints (users, user_sport_profiles, password_reset_tokens)")
uid = one("SELECT user_id FROM users WHERE username = 'demo'")
check("duplicate username is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city) VALUES ('demo', 'x1@example.com', 'h', 'X', 'İstanbul')")
      == "UniqueViolation")
check("username differing only in case is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city) VALUES ('DEMO', 'x2@example.com', 'h', 'X', 'İstanbul')")
      == "UniqueViolation")
check("e-mail must be stored in lower case", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city) VALUES ('newone', 'Demo@Example.com', 'h', 'X', 'İstanbul')")
      is not None)
check("blank full name is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city) VALUES ('blank1', 'b1@example.com', 'h', '   ', 'İstanbul')")
      == "CheckViolation")
check("blank city is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city) VALUES ('blank2', 'b2@example.com', 'h', 'X', ' ')")
      == "CheckViolation")
check("invalid role is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city, role) VALUES ('r1', 'r1@example.com', 'h', 'X', 'Ankara', 'owner')")
      == "CheckViolation")
check("birth date in the future is rejected", sql_error(
    "INSERT INTO users (username, email, password_hash, full_name, city, birth_date) VALUES ('f1', 'f1@example.com', 'h', 'X', 'Ankara', '2090-01-01')")
      == "CheckViolation")
check("negative failed_count in login_attempts is rejected", sql_error(
    "INSERT INTO login_attempts (account_key, ip_address, failed_count) VALUES ('user:1', '1.2.3.4', -1)") == "CheckViolation")
check("negative session_version is rejected", sql_error(
    "UPDATE users SET session_version = -1 WHERE user_id = %s", (uid,)) == "CheckViolation")
check("skill level 0 and 6 are rejected",
      sql_error("UPDATE user_sport_profiles SET skill_level = 0 WHERE user_id = %s", (uid,)) == "CheckViolation"
      and sql_error("UPDATE user_sport_profiles SET skill_level = 6 WHERE user_id = %s", (uid,)) == "CheckViolation")
sport_of_demo = one("SELECT sport_id FROM user_sport_profiles WHERE user_id = %s LIMIT 1", (uid,))
check("second profile for the same sport is rejected (composite PK)", sql_error(
    "INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)", (uid, sport_of_demo))
      == "UniqueViolation")
check("profile for a nonexistent sport is rejected (FK)", sql_error(
    "INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, 9999, 3)", (uid,))
      == "ForeignKeyViolation")
check("blank preferred position is rejected", sql_error(
    "UPDATE user_sport_profiles SET preferred_position = '  ' WHERE user_id = %s", (uid,)) == "CheckViolation")
check("token longer than 30 minutes is rejected", sql_error(
    "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (%s, 'h1', NOW() + INTERVAL '2 hours')",
    (uid,)) == "CheckViolation")
check("token used after it expired is rejected", sql_error(
    """INSERT INTO password_reset_tokens (user_id, token_hash, created_at, expires_at, used_at)
       VALUES (%s, 'h2', NOW() - INTERVAL '1 hour', NOW() - INTERVAL '30 minutes', NOW())""", (uid,))
      == "CheckViolation")
check("duplicate token hash is rejected", sql_error(
    """INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
       SELECT user_id, token_hash, NOW() + INTERVAL '10 minutes' FROM password_reset_tokens LIMIT 1""")
      == "UniqueViolation")
captain_id = one("SELECT captain_id FROM teams LIMIT 1")
check("a team captain cannot be deleted directly (FK RESTRICT)", sql_error(
    "DELETE FROM users WHERE user_id = %s", (captain_id,)) == "ForeignKeyViolation")

# ---------------------------------------------------------------- register
print("\n== Register")
c = app.test_client()
form = {"username": "new.player", "email": "New.Player@Example.com ", "password": "secret123",
        "full_name": "New Player", "city": "İstanbul", "birth_date": ""}
r = c.post("/register", data=form, follow_redirects=True)
check("valid registration logs the user in", "Account created" in " ".join(flashes(r)))
check("e-mail is saved trimmed and in lower case",
      one("SELECT email FROM users WHERE username = 'new.player'") == "new.player@example.com")
c.post("/logout")
for label, change, expected in [
    ("same username in other case", {"username": "NEW.PLAYER", "email": "a1@example.com"}, "already registered"),
    ("same e-mail in other case", {"username": "another1", "email": "NEW.player@example.com"}, "already registered"),
    ("username of dots only", {"username": "...", "email": "a2@example.com"}, "Username"),
    ("username with space", {"username": "a b c", "email": "a3@example.com"}, "Username"),
    ("username too long", {"username": "a" * 31, "email": "a4@example.com"}, "Username"),
    ("invalid e-mail", {"username": "okname1", "email": "not-an-email"}, "e-mail"),
    ("short password", {"username": "okname2", "email": "a5@example.com", "password": "1234567"}, "Password"),
    ("blank full name", {"username": "okname3", "email": "a6@example.com", "full_name": "   "}, "Full name"),
    ("unknown city", {"username": "okname4", "email": "a7@example.com", "city": "istanbul"}, "city"),
    ("birth date in the future", {"username": "okname5", "email": "a8@example.com", "birth_date": "2090-01-01"}, "Birth date"),
    ("birth date not a date", {"username": "okname6", "email": "a9@example.com", "birth_date": "abc"}, "Birth date"),
    ("too young (age 10)", {"username": "okname7", "email": "b1@example.com", "birth_date": "2016-06-01"}, "Birth date"),
]:
    data = {**form, **change}
    r = app.test_client().post("/register", data=data, follow_redirects=True)
    text = " ".join(flashes(r))
    check(f"register rejects {label}", r.status_code == 200 and expected.lower() in text.lower(),
          f"status {r.status_code}, flashes: {text[:80]}")
check("no invalid account was created",
      one("SELECT COUNT(*) FROM users WHERE username LIKE 'okname%%' OR username IN ('...', 'another1')") == 0)

# ---------------------------------------------------------------- login and lockout
print("\n== Login, lockout and suspension")
c = app.test_client()
check("wrong password shows a generic message",
      "Wrong username or password." in flashes(login(c, "demo", "bad")))
check("unknown user shows the same message",
      "Wrong username or password." in flashes(login(c, "nobody", "bad")))
check("login works with e-mail in any case", "Welcome back!" in flashes(login(app.test_client(), "DEMO@example.com")))
check("login works with username in other case", "Welcome back!" in flashes(login(app.test_client(), "Demo")))
DEMO_KEY = "user:" + str(one("SELECT user_id FROM users WHERE username = 'demo'"))
LOCK = "SELECT locked_until FROM login_attempts WHERE account_key = %s AND ip_address = '127.0.0.1'"
sql("DELETE FROM login_attempts")
for _ in range(4):
    login(c, "demo", "bad")
check("4 failures do not lock the account", one(LOCK, (DEMO_KEY,)) is None)
r = login(c, "demo", "bad")
check("5th failure locks the account for 15 minutes (for this IP address)",
      one("SELECT locked_until BETWEEN LOCALTIMESTAMP + INTERVAL '14 minutes' AND LOCALTIMESTAMP + INTERVAL '15 minutes' "
          "FROM login_attempts WHERE account_key = %s AND ip_address = '127.0.0.1'", (DEMO_KEY,)))
r = login(c, "demo")
check("correct password is refused while locked", any("Try again" in f for f in flashes(r)))
other_ip = app.test_client()
other_ip.environ_base["REMOTE_ADDR"] = "198.51.100.20"
check("the owner can still log in from another IP address (no lock-out by strangers)",
      "Welcome back!" in flashes(login(other_ip, "demo")))
login(c, "demo", "bad")
check("failures while locked do not extend the lock",
      one("SELECT locked_until < LOCALTIMESTAMP + INTERVAL '15 minutes' AND failed_count = 0 FROM login_attempts "
          "WHERE account_key = %s AND ip_address = '127.0.0.1'", (DEMO_KEY,)))
sql("UPDATE login_attempts SET locked_until = LOCALTIMESTAMP - INTERVAL '1 second' WHERE account_key = %s", (DEMO_KEY,))
check("login works again after the lock expires", "Welcome back!" in flashes(login(c, "demo")))
check("successful login resets the counter", one("SELECT COUNT(*) FROM login_attempts WHERE account_key = %s", (DEMO_KEY,)) == 0)
c = app.test_client()
for _ in range(5):
    login(c, "nobody.here", "bad")
check("unknown names are locked the same way (no hint that the account does not exist)",
      any("Try again" in f for f in flashes(login(c, "nobody.here", "bad"))))
import time as _time
def _login_ms(name):
    client = app.test_client(); client.environ_base["REMOTE_ADDR"] = "192.0.2.50"
    t = _time.perf_counter(); login(client, name, "bad")
    return (_time.perf_counter() - t) * 1000
known = sorted(_login_ms("demo") for _ in range(3))[1]
unknown = sorted(_login_ms("no.such.user") for _ in range(3))[1]
check("an unknown name takes about as long as a wrong password (dummy hash check)", unknown > known * 0.5,
      f"known {known:.0f} ms, unknown {unknown:.0f} ms")
sql("DELETE FROM login_attempts")
susp = one("SELECT username FROM users WHERE NOT is_active LIMIT 1")
check("suspended user cannot log in", any("suspended" in f for f in flashes(login(app.test_client(), susp))))
r = app.test_client().post("/login?next=//evil.com", data={"username": "demo", "password": "password123"})
check("next=//evil.com does not redirect outside", r.headers["Location"].startswith("/") and "evil" not in r.headers["Location"])
r = app.test_client().post("/login?next=/%5Cevil.com", data={"username": "demo", "password": "password123"})
check("next=/\\evil.com does not redirect outside", "evil" not in r.headers["Location"])
r = app.test_client().post("/login?next=/users", data={"username": "demo", "password": "password123"})
check("next=/users redirects back to the page", r.headers["Location"] == "/users")
check("logout by GET is not allowed", app.test_client().get("/logout").status_code == 405)
check("session cookie is SameSite=Lax (CSRF protection)", app.config.get("SESSION_COOKIE_SAMESITE") == "Lax")

# ---------------------------------------------------------------- access control
print("\n== Access control")
g = app.test_client()
check("guest is sent to login for /profile", g.get("/profile").status_code == 302)
check("guest is sent to login for /admin/users", g.get("/admin/users").status_code == 302)
u = app.test_client(); login(u, "demo")
check("normal user gets 403 on /admin/users", u.get("/admin/users").status_code == 403)
other = one("SELECT user_id FROM users WHERE username <> 'demo' AND role = 'user' LIMIT 1")
check("user cannot open another user's edit page", u.get(f"/users/{other}/edit").status_code == 403)
check("user cannot post to another user's edit page",
      u.post(f"/users/{other}/edit", data={"full_name": "Hacked", "city": "Ankara"}).status_code == 403)
check("user cannot suspend anyone", u.post(f"/admin/users/{other}/status", data={"active": "0"}).status_code == 403)
check("suspended user's profile is hidden from the public", g.get(
    f"/users/{one('SELECT user_id FROM users WHERE NOT is_active LIMIT 1')}").status_code == 404)
check("nonexistent user gives 404", g.get("/users/999999").status_code == 404)
susp_id = one("SELECT user_id FROM users WHERE username = %s", (susp,))
check("players list hides suspended users", f'href="/users/{susp_id}"'.encode() not in g.get(f"/users?q={susp}").data)
check("invalid page number falls back to page 1", g.get("/users?page=-5").status_code == 200
      and g.get("/users?page=abc").status_code == 200 and g.get("/users?page=99999").status_code == 200)
check("search with % and _ is treated as text", b"No players found" in g.get("/users?q=%25%25_").data)

# ---------------------------------------------------------------- edit profile
print("\n== Edit profile")
r = u.post(f"/users/{uid}/edit", data={"full_name": "  Demo Player  ", "city": "Ankara", "bio": "  "}, follow_redirects=True)
check("valid edit is saved (trimmed, empty bio = NULL)",
      sql("SELECT full_name, city, bio FROM users WHERE user_id = %s", (uid,))[0] == ("Demo Player", "Ankara", None))
r = u.post(f"/users/{uid}/edit", data={"full_name": "X", "city": "ankara"}, follow_redirects=True)
check("edit rejects an unknown city", any("city" in f.lower() for f in flashes(r)))
r = u.post(f"/users/{uid}/edit", data={"full_name": "X", "city": "Ankara", "bio": "a" * 501}, follow_redirects=True)
check("edit rejects a bio longer than 500 characters", any("bio" in f.lower() for f in flashes(r)))
sql("UPDATE users SET city = 'İstanbul' WHERE user_id = %s", (uid,))

# ---------------------------------------------------------------- sport profiles
print("\n== Sport profiles")
free = one("""SELECT sport_id FROM sports WHERE sport_id NOT IN
              (SELECT sport_id FROM user_sport_profiles WHERE user_id = %s) LIMIT 1""", (uid,))
check("add sport works", "Sport added to your profile." in flashes(
    u.post("/profile/sports", data={"sport_id": free, "skill_level": 3}, follow_redirects=True)))
check("adding the same sport twice is rejected", "This sport is already in your profile." in flashes(
    u.post("/profile/sports", data={"sport_id": free, "skill_level": 3}, follow_redirects=True)))
for label, data in [("skill 0", {"sport_id": free, "skill_level": 0}), ("skill 6", {"sport_id": free, "skill_level": 6}),
                    ("skill 3.5", {"sport_id": free, "skill_level": "3.5"}), ("missing sport", {"skill_level": 3}),
                    ("unknown sport", {"sport_id": 9999, "skill_level": 3}),
                    ("position too long", {"sport_id": free, "skill_level": 3, "preferred_position": "x" * 31})]:
    r = u.post("/profile/sports", data=data, follow_redirects=True)
    check(f"add sport rejects {label}", r.status_code == 200 and flashes(r) and "added" not in flashes(r)[0])
check("update of a sport not in the profile reports it", "Sport profile not found." in flashes(
    u.post("/profile/sports/9999", data={"skill_level": 3}, follow_redirects=True)))
u.post(f"/profile/sports/{free}/delete")

# a joined upcoming match that is not a team match: skill must stay in its range, profile cannot be removed
joined = sql("""SELECT m.match_id, v.sport_id, m.min_skill, m.max_skill, p.skill_level
                FROM match_participants mp
                JOIN matches m ON m.match_id = mp.match_id
                JOIN venues v ON v.venue_id = m.venue_id
                JOIN user_sport_profiles p ON p.user_id = mp.user_id AND p.sport_id = v.sport_id
                WHERE mp.user_id = %s AND m.start_time > NOW() AND m.status IN ('open', 'full')
                  AND m.home_team_id IS NULL AND (m.min_skill > 1 OR m.max_skill < 5)
                LIMIT 1""", (uid,))
if not joined:  # make demo join a suitable match so the case can be tested
    row = sql("""SELECT m.match_id, v.sport_id, m.min_skill, m.max_skill FROM matches m
                 JOIN venues v ON v.venue_id = m.venue_id
                 WHERE m.start_time > NOW() AND m.status = 'open' AND m.home_team_id IS NULL
                   AND (m.min_skill > 1 OR m.max_skill < 5) LIMIT 1""")[0]
    sql("""INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, %s)
           ON CONFLICT (user_id, sport_id) DO UPDATE SET skill_level = EXCLUDED.skill_level""", (uid, row[1], row[2]))
    sql("INSERT INTO match_participants (match_id, user_id, side) VALUES (%s, %s, 'home')", (uid and row[0], uid))
    joined = [(row[0], row[1], row[2], row[3], row[2])]
match_id, sport_id, lo, hi, level = joined[0]
outside = lo - 1 if lo > 1 else hi + 1
r = u.post(f"/profile/sports/{sport_id}", data={"skill_level": outside}, follow_redirects=True)
check("skill change outside the range of a joined upcoming match is refused",
      one("SELECT skill_level FROM user_sport_profiles WHERE user_id = %s AND sport_id = %s", (uid, sport_id)) == level,
      " ".join(flashes(r)))
r = u.post(f"/profile/sports/{sport_id}/delete", follow_redirects=True)
check("removing a sport with a joined upcoming match is refused",
      one("SELECT COUNT(*) FROM user_sport_profiles WHERE user_id = %s AND sport_id = %s", (uid, sport_id)) == 1,
      " ".join(flashes(r)))
r = u.post(f"/profile/sports/{sport_id}", data={"skill_level": level, "preferred_position": "  "}, follow_redirects=True)
check("blank position is saved as NULL", one(
    "SELECT preferred_position IS NULL FROM user_sport_profiles WHERE user_id = %s AND sport_id = %s", (uid, sport_id)))

# ---------------------------------------------------------------- password reset
print("\n== Password reset")
email = one("SELECT email FROM users WHERE user_id = %s", (uid,))


def request_link(client, address):
    r = client.post("/forgot-password", data={"email": address}, follow_redirects=True)
    m = re.search(r"http://localhost(/reset-password/[^\s<\"]+)", r.get_data(as_text=True))
    return m.group(1) if m else None


app.config["SHOW_RESET_LINK"] = False
check("the reset link is not shown on the page by default (it would let anyone take over an account)",
      request_link(app.test_client(), email) is None)
sql("DELETE FROM password_reset_tokens WHERE user_id = %s", (uid,))
app.config["SHOW_RESET_LINK"] = True  # local demo mode (SHOW_RESET_LINK=1): the rest of the flow
before = one("SELECT COUNT(*) FROM password_reset_tokens WHERE user_id = %s", (uid,))
link1 = request_link(app.test_client(), email.upper())
check("reset link is created for an e-mail in any case", link1 is not None)
check("only the hash of the token is stored", one(
    "SELECT COUNT(*) FROM password_reset_tokens WHERE token_hash = %s", (link1.rsplit("/", 1)[1],)) == 0)
link2 = request_link(app.test_client(), email)
check("a second request within a minute does not create another token",
      one("SELECT COUNT(*) FROM password_reset_tokens WHERE user_id = %s", (uid,)) == before + 1 and link2 is None)
check("unknown e-mail gets the same answer and no token",
      request_link(app.test_client(), "nobody@example.com") is None)
check("suspended user gets no reset token", request_link(
    app.test_client(), one("SELECT email FROM users WHERE NOT is_active LIMIT 1")) is None)
cl = app.test_client()
r = cl.post(link1, data={"password": "short", "confirm": "short"}, follow_redirects=True)
check("reset rejects a short password", any("8 characters" in f for f in flashes(r)))
r = cl.post(link1, data={"password": "newpass123", "confirm": "other1234"}, follow_redirects=True)
check("reset rejects different passwords", any("do not match" in f for f in flashes(r)))
old_session = app.test_client()
login(old_session, "demo")
check("a session is open before the reset", "/login" not in old_session.get("/profile").headers["Location"])
r = cl.post(link1, data={"password": "newpass123", "confirm": "newpass123"}, follow_redirects=True)
check("sessions opened with the old password end after the reset",
      "/login" in old_session.get("/profile").headers["Location"])
check("valid reset changes the password", "Welcome back!" in flashes(login(app.test_client(), "demo", "newpass123")))
r = cl.post(link1, data={"password": "again12345", "confirm": "again12345"}, follow_redirects=True)
check("a used link cannot be used again", any("invalid, expired or already used" in f for f in flashes(r)))
check("after a reset no other unused token stays valid", one(
    "SELECT COUNT(*) FROM password_reset_tokens WHERE user_id = %s AND used_at IS NULL AND expires_at > NOW()", (uid,)) == 0)
sql("UPDATE password_reset_tokens SET created_at = created_at - INTERVAL '2 minutes', expires_at = expires_at - INTERVAL '2 minutes'")
link3 = request_link(app.test_client(), email)
sql("UPDATE password_reset_tokens SET created_at = NOW() - INTERVAL '31 minutes', expires_at = NOW() - INTERVAL '1 minute' WHERE used_at IS NULL")
check("an expired link is refused", app.test_client().get(link3).status_code == 302)
check("a made-up token is refused", app.test_client().get("/reset-password/abc").status_code == 302)
sql("UPDATE users SET password_hash = (SELECT password_hash FROM users WHERE username = 'admin') WHERE user_id = %s", (uid,))

# ---------------------------------------------------------------- delete account
print("\n== Delete account")
victim = sql("""SELECT u.user_id, u.username FROM users u
                WHERE u.role = 'user' AND u.is_active
                  AND NOT EXISTS (SELECT 1 FROM teams t WHERE t.captain_id = u.user_id)
                  AND EXISTS (SELECT 1 FROM match_participants mp JOIN matches m ON m.match_id = mp.match_id
                              WHERE mp.user_id = u.user_id AND m.status = 'full' AND m.start_time > NOW()
                                AND m.organizer_id <> u.user_id)
                LIMIT 1""")
if victim:
    vid, vname = victim[0]
    full_matches = [r[0] for r in sql("""SELECT m.match_id FROM match_participants mp JOIN matches m ON m.match_id = mp.match_id
                                          WHERE mp.user_id = %s AND m.status = 'full' AND m.start_time > NOW()
                                            AND m.organizer_id <> %s""", (vid, vid))]
    organized = [r[0] for r in sql("""SELECT match_id FROM matches WHERE organizer_id = %s AND start_time > NOW()
                                      AND status IN ('pending', 'open', 'full')""", (vid,))]
    past_org = [r[0] for r in sql("SELECT match_id FROM matches WHERE organizer_id = %s AND end_time < NOW()", (vid,))]
    vc = app.test_client(); login(vc, vname)
    check("wrong password does not delete the account", "Wrong password." in flashes(
        vc.post("/profile/delete", data={"password": "nope"}, follow_redirects=True)))
    vc.post("/profile/delete", data={"password": "password123"}, follow_redirects=True)
    check("account is deleted", one("SELECT COUNT(*) FROM users WHERE user_id = %s", (vid,)) == 0)
    check("full matches the user had joined become open again",
          all(one("SELECT status FROM matches WHERE match_id = %s", (m,)) == "open" for m in full_matches))
    check("upcoming matches the user organized are cancelled",
          all(one("SELECT status FROM matches WHERE match_id = %s", (m,)) == "cancelled" for m in organized))
    check("past matches the user organized stay without an organizer",
          all(sql("SELECT organizer_id FROM matches WHERE match_id = %s", (m,))[0][0] is None for m in past_org))
    check("no participants, reviews or messages of the user remain", one(
        """SELECT (SELECT COUNT(*) FROM match_participants WHERE user_id = %(u)s)
                + (SELECT COUNT(*) FROM player_reviews WHERE reviewer_id = %(u)s OR reviewed_id = %(u)s)
                + (SELECT COUNT(*) FROM messages WHERE sender_id = %(u)s OR recipient_id = %(u)s)""", {"u": vid}) == 0)
    check("the deleted user's session no longer works", vc.get("/profile").status_code == 302)
cap_name = one("SELECT username FROM users WHERE user_id = %s", (captain_id,))
cc = app.test_client(); login(cc, cap_name)
cc.post("/profile/delete", data={"password": "password123"})
check("a team captain cannot delete their account", one("SELECT COUNT(*) FROM users WHERE user_id = %s", (captain_id,)) == 1)
ac = app.test_client(); login(ac, "admin")
sql("UPDATE users SET role = 'user' WHERE role = 'admin' AND username <> 'admin'")
ac.post("/profile/delete", data={"password": "password123"})
check("the last admin cannot delete their account", one("SELECT COUNT(*) FROM users WHERE username = 'admin'") == 1)

# ---------------------------------------------------------------- admin: suspend / reactivate
print("\n== Admin: suspend and reactivate")
target = one("SELECT user_id FROM users WHERE role = 'user' AND is_active LIMIT 1")
tname = one("SELECT username FROM users WHERE user_id = %s", (target,))
tc = app.test_client(); login(tc, tname)
ac.post(f"/admin/users/{target}/status", data={"active": "0"})
check("admin can suspend a user", one("SELECT is_active FROM users WHERE user_id = %s", (target,)) is False)
check("a suspended user's open session ends immediately", tc.get("/profile").status_code == 302)
ac.post(f"/admin/users/{target}/status", data={"active": "1"})
check("admin can reactivate a user", one("SELECT is_active FROM users WHERE user_id = %s", (target,)) is True)
r = ac.post(f"/admin/users/{target}/status", data={"active": "maybe"}, follow_redirects=True)
check("an invalid status value changes nothing", one("SELECT is_active FROM users WHERE user_id = %s", (target,)) is True)
admin_id = one("SELECT user_id FROM users WHERE username = 'admin'")
ac.post(f"/admin/users/{admin_id}/status", data={"active": "0"})
check("admin cannot suspend themselves", one("SELECT is_active FROM users WHERE user_id = %s", (admin_id,)) is True)
r = ac.post("/admin/users/999999/status", data={"active": "0"}, follow_redirects=True)
check("suspending a nonexistent user says so", any("not found" in f.lower() for f in flashes(r)), " ".join(flashes(r)))

# ---------------------------------------------------------------- profile page links
print("\n== Profile page: teams, matches and reviews")
pc = app.test_client()
member = one("""SELECT tm.user_id FROM team_members tm JOIN users u USING (user_id)
                WHERE u.is_active AND EXISTS (SELECT 1 FROM player_reviews pr
                                               WHERE pr.reviewed_id = tm.user_id AND NOT pr.is_hidden)
                LIMIT 1""")
_resp = pc.get(f"/users/{member}"); page = _resp.get_data(as_text=True)
check("profile page opens (200)", _resp.status_code == 200, str(_resp.status_code))
team_ids = [r[0] for r in sql("SELECT team_id FROM team_members WHERE user_id = %s", (member,))]
check("profile links to every team of the player", all(f"/teams/{t}\"" in page for t in team_ids))
done = sql("""SELECT m.match_id FROM match_participants mp JOIN matches m USING (match_id)
              WHERE mp.user_id = %s AND m.status = 'completed' ORDER BY m.start_time DESC LIMIT 5""", (member,))
check("profile lists the 5 latest completed matches", all(f"/matches/{m[0]}\"" in page for m in done))
upcoming = sql("""SELECT m.match_id FROM match_participants mp JOIN matches m USING (match_id)
                  WHERE mp.user_id = %s AND m.status IN ('open','full') AND m.start_time > LOCALTIMESTAMP
                  ORDER BY m.start_time LIMIT 5""", (member,))
check("profile lists upcoming joined matches", all(f"/matches/{m[0]}\"" in page for m in upcoming))
cancelled = sql("""SELECT m.match_id FROM match_participants mp JOIN matches m USING (match_id)
                   WHERE mp.user_id = %s AND m.status = 'cancelled'""", (member,))
check("cancelled matches are not listed", not any(f"/matches/{m[0]}\"" in page for m in cancelled))
hidden_id = one("SELECT review_id FROM player_reviews WHERE reviewed_id = %s AND NOT is_hidden ORDER BY created_at DESC LIMIT 1", (member,))
sql("UPDATE player_reviews SET is_hidden = TRUE, comment = 'HIDDEN-REVIEW-XYZ' WHERE review_id = %s", (hidden_id,))
check("hidden reviews are not shown on the profile", "HIDDEN-REVIEW-XYZ" not in pc.get(f"/users/{member}").get_data(as_text=True))
check("profile links to the full review page", f"/players/{member}/reviews" in page)
loner = one("""SELECT user_id FROM users u WHERE is_active AND NOT EXISTS (SELECT 1 FROM team_members tm WHERE tm.user_id = u.user_id)
               AND NOT EXISTS (SELECT 1 FROM match_participants mp WHERE mp.user_id = u.user_id) LIMIT 1""")
if loner:
    lp = pc.get(f"/users/{loner}").get_data(as_text=True)
    check("a player without teams or matches sees empty-state messages",
          "Not a member of any team" in lp and "No completed matches yet" in lp)

# ---------------------------------------------------------------- Q-01
print("\n== Q-01 active players")
active_sql = (ROOT / "sql" / "queries" / "q1_active_players.sql").read_text(encoding="utf-8")
names = set()
for (sid,) in sql("SELECT sport_id FROM sports"):
    names |= {row[0] for row in sql(active_sql, {"sport_id": sid})}
check("Q-01 does not list suspended users",
      not names & {r[0] for r in sql("SELECT username FROM users WHERE NOT is_active")})

print(f"\n{sum(results)} / {len(results)} checks passed")
sys.exit(0 if all(results) else 1)
