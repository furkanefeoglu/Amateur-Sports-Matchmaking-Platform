"""Edge-case tests for teams, team_members, captaincy and team-match proposals.
Owner: Abdullah Eren Erentürk

    python tests/test_teams.py

Builds a separate database (<your database>_test) so the development data is not changed.
"""
import os
import re
import sys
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


PW = generate_password_hash("password123")
ids = {}
for name in ("e.captain", "e.member", "e.other", "e.stranger"):
    ids[name] = one("""INSERT INTO users (username, email, password_hash, full_name, city)
                       VALUES (%s, %s, %s, %s, 'İstanbul') RETURNING user_id""",
                    (name, name + "@example.com", PW, name.title()))
CAP, MEM, OTH, STR = (ids[n] for n in ("e.captain", "e.member", "e.other", "e.stranger"))

with psycopg.connect(TEST_URL) as conn:
    sports = conn.execute("SELECT sport_id, name FROM sports ORDER BY sport_id").fetchall()
    SPORT_A, SPORT_B = sports[0][0], sports[1][0]
    venue_a = conn.execute(
        "SELECT venue_id FROM venues WHERE sport_id = %s ORDER BY venue_id LIMIT 1", (SPORT_A,)).fetchone()[0]
    venue_b = conn.execute(
        "SELECT venue_id FROM venues WHERE sport_id = %s ORDER BY venue_id LIMIT 1", (SPORT_B,)).fetchone()[0]
    HOME = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                           VALUES (%s, %s, 'Eren Home FC', 'İstanbul') RETURNING team_id""",
                        (SPORT_A, CAP)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (HOME, CAP))
    conn.execute("INSERT INTO team_members (team_id, user_id, position) VALUES (%s, %s, 'forward')",
                 (HOME, MEM))
    AWAY = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                           VALUES (%s, %s, 'Eren Away FC', 'İstanbul') RETURNING team_id""",
                        (SPORT_A, OTH)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (AWAY, OTH))
    OTHER_SPORT = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                                  VALUES (%s, %s, 'Eren Other Sport', 'Ankara') RETURNING team_id""",
                               (SPORT_B, STR)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (OTHER_SPORT, STR))
    SOLO = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                           VALUES (%s, %s, 'Eren Solo FC', 'İzmir') RETURNING team_id""",
                        (SPORT_A, STR)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (SOLO, STR))
    PENDING_DELETE = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                                     VALUES (%s, %s, 'Eren Pending Delete', 'İstanbul') RETURNING team_id""",
                                  (SPORT_A, CAP)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (PENDING_DELETE, CAP))
    OPEN_DELETE = conn.execute("""INSERT INTO teams (sport_id, captain_id, name, city)
                                  VALUES (%s, %s, 'Eren Open Delete', 'İstanbul') RETURNING team_id""",
                               (SPORT_A, CAP)).fetchone()[0]
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (OPEN_DELETE, CAP))
    # captains play in their team matches, so they need a profile for the sport (same rule as joining)
    for uid in (CAP, MEM, OTH, STR):
        conn.execute("""INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)
                        ON CONFLICT DO NOTHING""", (uid, SPORT_A))


print("\n== Database constraints (teams, team_members)")
check("blank team name is rejected", sql_error(
    "INSERT INTO teams (sport_id, captain_id, name, city) VALUES (%s, %s, '  ', 'İstanbul')",
    (SPORT_A, CAP)) == "CheckViolation")
check("duplicate name in the same sport (different case) is rejected", sql_error(
    "INSERT INTO teams (sport_id, captain_id, name, city) VALUES (%s, %s, 'eren home fc', 'Ankara')",
    (SPORT_A, CAP)) == "UniqueViolation")
check("same name in a different sport is allowed", sql_error(
    """INSERT INTO teams (sport_id, captain_id, name, city) VALUES (%s, %s, 'Eren Home FC', 'Ankara')""",
    (SPORT_B, CAP)) is None)
check("duplicate membership is rejected", sql_error(
    "INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (HOME, MEM)) == "UniqueViolation")
check("removing the captain while they are still captain is rejected", sql_error(
    "DELETE FROM team_members WHERE team_id = %s AND user_id = %s", (HOME, CAP))
      in ("RestrictViolation", "ForeignKeyViolation"))


print("\n== Browse, create, edit (FR-07, FR-08, FR-09)")
guest = client()
check("guests can browse teams", guest.get("/teams/").status_code == 200)
check("team list accepts an optional sport filter",
      guest.get(f"/teams/?sport_id={SPORT_A}").status_code == 200)
check("team page shows members and statistics",
      b"Eren Home FC" in guest.get(f"/teams/{HOME}").data and b"members" in guest.get(f"/teams/{HOME}").data)
check("unknown team is 404", guest.get("/teams/2147483646").status_code == 404)
check("Q-03 page loads", b"Q-03" in guest.get("/teams/statistics").data)
check("Q-03 accepts an optional sport filter",
      guest.get(f"/teams/statistics?sport_id={SPORT_A}").status_code == 200)
check("search terms with % do not break the list",
      guest.get("/teams/?city=%").status_code == 200)
r = guest.get("/teams/?q=eren away")
check("name search is case-insensitive and finds the team",
      b"Eren Away FC" in r.data and b"Eren Other Sport" not in r.data)
r = guest.get("/teams/?q=%25")
check("% in the name search is a literal character, not a wildcard",
      r.status_code == 200 and b"Eren Away FC" not in r.data)
r = guest.get("/teams/?q=Eren_Away")
check("_ in the name search is a literal character, not a wildcard",
      r.status_code == 200 and b"Eren Away FC" not in r.data)
check("name search is combined with the sport filter",
      b"Eren Other Sport" not in guest.get(f"/teams/?q=eren&sport_id={SPORT_A}").data)

c = client("e.captain")
r = guest.get("/teams/new", follow_redirects=True)
check("guest cannot open create form", "log in" in flashes(r).lower() or b"Log in" in r.data)
r = guest.post("/teams/new", data={"sport_id": SPORT_A, "name": "Nope", "city": "İstanbul"}, follow_redirects=True)
check("guest create is redirected to login", "log in" in flashes(r).lower() or b"Log in" in r.data)

r = c.post("/teams/new", data={"sport_id": SPORT_A, "name": "  ", "city": "İstanbul"}, follow_redirects=True)
check("blank name is refused", "Enter a team name" in flashes(r))
r = c.post("/teams/new", data={"sport_id": SPORT_A, "name": "Eren Created FC", "city": "NotACity"},
           follow_redirects=True)
check("unknown city is refused", "city" in flashes(r).lower())
r = c.post("/teams/new", data={"sport_id": SPORT_A, "name": "Eren Created FC", "city": "İstanbul",
                               "description": "Test", "position": "keeper"}, follow_redirects=True)
created_id = one("SELECT team_id FROM teams WHERE name = 'Eren Created FC'")
check("create team adds captain as first member",
      "captain" in flashes(r).lower() and one(
          "SELECT COUNT(*) FROM team_members WHERE team_id = %s AND user_id = %s",
          (created_id, CAP)) == 1)
r = c.post("/teams/new", data={"sport_id": SPORT_A, "name": "eren created fc", "city": "Ankara"},
           follow_redirects=True)
check("same name different case in the same sport is refused", "already exists" in flashes(r).lower())

other = client("e.member")
r = other.post(f"/teams/{HOME}/edit", data={"name": "Hacked", "city": "İstanbul"}, follow_redirects=True)
check("non-captain cannot edit the team", r.status_code == 403)
r = c.post(f"/teams/{HOME}/edit", data={"name": "Eren Home SK", "city": "İstanbul",
                                        "description": "Updated"}, follow_redirects=True)
check("captain can edit team details",
      "saved" in flashes(r).lower() and one("SELECT name FROM teams WHERE team_id = %s", (HOME,)) == "Eren Home SK")


print("\n== Membership, leave, captaincy (FR-08, FR-19)")
r = c.post(f"/teams/{HOME}/leave", follow_redirects=True)
check("captain cannot leave while other members remain", "transfer captaincy" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/members/{CAP}/remove", follow_redirects=True)
check("captain cannot remove themselves", "cannot remove yourself" in flashes(r).lower())
r = other.post(f"/teams/{HOME}/members/{MEM}/remove", follow_redirects=True)
check("non-captain cannot remove a member", r.status_code == 403)
r = c.post(f"/teams/{HOME}/transfer", data={"user_id": STR}, follow_redirects=True)
check("transfer to a non-member is refused", "current member" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/transfer", data={"user_id": MEM}, follow_redirects=True)
check("captaincy transfers to a current member",
      "e.member is now the captain" in flashes(r).lower()
      and one("SELECT captain_id FROM teams WHERE team_id = %s", (HOME,)) == MEM)
r = c.post(f"/teams/{HOME}/leave", follow_redirects=True)
check("former captain can leave after transferring",
      "left" in flashes(r).lower()
      and one("SELECT COUNT(*) FROM team_members WHERE team_id = %s AND user_id = %s", (HOME, CAP)) == 0)

# restore CAP as member and captain for later match tests
with psycopg.connect(TEST_URL) as conn:
    conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (HOME, CAP))
    conn.execute("UPDATE teams SET captain_id = %s WHERE team_id = %s", (CAP, HOME))

mem_client = client("e.member")
r = mem_client.post(f"/teams/{HOME}/members/{MEM}/remove", follow_redirects=True)
check("member cannot remove people after captaincy moved back", r.status_code == 403)
r = c.post(f"/teams/{HOME}/members/{MEM}/remove", follow_redirects=True)
check("captain can remove another member",
      "removed" in flashes(r).lower()
      and one("SELECT COUNT(*) FROM team_members WHERE team_id = %s AND user_id = %s", (HOME, MEM)) == 0)

stranger = client("e.stranger")
with psycopg.connect(TEST_URL) as conn:
    solo_pending_match = conn.execute("""INSERT INTO matches
                                         (venue_id, organizer_id, home_team_id, away_team_id, title,
                                          start_time, end_time, capacity, min_skill, max_skill, status)
                                         VALUES (%s, %s, %s, %s, 'Solo leave pending',
                                                 '2030-03-01T22:10', '2030-03-01T23:10',
                                                 10, 1, 5, 'pending') RETURNING match_id""",
                                      (venue_a, STR, SOLO, AWAY)).fetchone()[0]
r = stranger.post(f"/teams/{SOLO}/leave", follow_redirects=True)
check("last member leaving deletes the team",
      "deleted" in flashes(r).lower()
      and one("SELECT COUNT(*) FROM teams WHERE team_id = %s", (SOLO,)) == 0)
check("last-member leave cancels upcoming team matches",
      one("SELECT status FROM matches WHERE match_id = %s", (solo_pending_match,)) == "cancelled")


print("\n== Team matches (FR-20)")
start = "2030-01-15T22:10"
end = "2030-01-15T23:10"
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": HOME, "venue_id": venue_a, "start_time": start, "end_time": end,
    "capacity": 10, "min_skill": 1, "max_skill": 5,
}, follow_redirects=True)
check("proposing against own team is refused", "own team" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": OTHER_SPORT, "venue_id": venue_a, "start_time": start, "end_time": end,
    "capacity": 10, "min_skill": 1, "max_skill": 5,
}, follow_redirects=True)
check("proposing against a team of another sport is refused",
      "same sport" in flashes(r).lower() or "opponent" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_b, "start_time": start, "end_time": end,
    "capacity": 10, "min_skill": 1, "max_skill": 5,
}, follow_redirects=True)
check("venue of another sport is refused", "venue" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_a, "start_time": end, "end_time": start,
    "capacity": 10, "min_skill": 1, "max_skill": 5,
}, follow_redirects=True)
check("end before start is refused", "end after it starts" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_a, "start_time": start, "end_time": end,
    "capacity": 10, "min_skill": 4, "max_skill": 2,
}, follow_redirects=True)
check("inverted skill range is refused", "skill range" in flashes(r).lower())
r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_a, "start_time": start, "end_time": end,
    "capacity": 10, "min_skill": 1, "max_skill": 5, "title": "Eren derby",
}, follow_redirects=True)
mid = one("SELECT match_id FROM matches WHERE title = 'Eren derby'")
check("valid proposal is pending with home captain as participant",
      "pending" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid,)) == "pending"
      and one("SELECT side FROM match_participants WHERE match_id = %s AND user_id = %s", (mid, CAP)) == "home")

r = c.post(f"/teams/matches/{mid}/accept", follow_redirects=True)
check("home captain cannot accept their own proposal", r.status_code == 403)
away = client("e.other")
r = away.post(f"/teams/matches/{mid}/accept", follow_redirects=True)
check("opponent captain accept opens the match",
      "accepted" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid,)) == "open")

r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_a,
    "start_time": "2030-02-01T22:10", "end_time": "2030-02-01T23:10",
    "capacity": 10, "min_skill": 1, "max_skill": 5, "title": "Eren reject me",
}, follow_redirects=True)
mid2 = one("SELECT match_id FROM matches WHERE title = 'Eren reject me'")
r = away.post(f"/teams/matches/{mid2}/reject", follow_redirects=True)
check("opponent captain reject cancels the match",
      "rejected" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid2,)) == "cancelled")

r = c.post(f"/teams/{HOME}/propose", data={
    "away_team_id": AWAY, "venue_id": venue_a,
    "start_time": "2030-02-15T22:10", "end_time": "2030-02-15T23:10",
    "capacity": 10, "min_skill": 1, "max_skill": 5, "title": "Eren withdraw me",
}, follow_redirects=True)
mid3 = one("SELECT match_id FROM matches WHERE title = 'Eren withdraw me'")
check("sent proposal is listed on the home team page",
      b"Sent match proposals" in c.get(f"/teams/{HOME}").data)
home_page = c.get(f"/teams/{HOME}").get_data(as_text=True)
away_page = away.get(f"/teams/{AWAY}").get_data(as_text=True)
check("sent proposal links to its match and to the opponent team",
      f'href="/matches/{mid3}"' in home_page and f'href="/teams/{AWAY}"' in home_page)
check("incoming proposal links to its match and to the proposing team",
      f'href="/matches/{mid3}"' in away_page and f'href="/teams/{HOME}"' in away_page)
check("upcoming team match links to its match page", f'href="/matches/{mid}"' in home_page)
check("match page of a pending proposal opens", c.get(f"/matches/{mid3}").status_code == 200)
r = away.post(f"/teams/matches/{mid3}/withdraw", follow_redirects=True)
check("opponent captain cannot withdraw the proposal", r.status_code == 403)
r = guest.post(f"/teams/matches/{mid3}/withdraw", follow_redirects=True)
check("guest cannot withdraw the proposal",
      one("SELECT status FROM matches WHERE match_id = %s", (mid3,)) == "pending")
r = c.post(f"/teams/matches/{mid3}/withdraw", follow_redirects=True)
check("home captain can withdraw a pending proposal",
      "withdrew" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid3,)) == "cancelled")
r = c.post(f"/teams/matches/{mid3}/withdraw", follow_redirects=True)
check("withdrawing twice is refused", "no longer pending" in flashes(r).lower())
r = away.post(f"/teams/matches/{mid3}/accept", follow_redirects=True)
check("a withdrawn proposal cannot be accepted",
      "no longer pending" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid3,)) == "cancelled")
r = c.post(f"/teams/matches/{mid}/withdraw", follow_redirects=True)
check("an accepted match cannot be withdrawn",
      "no longer pending" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (mid,)) == "open")
check("unknown proposal is 404", c.post("/teams/matches/2147483646/withdraw").status_code == 404)

with psycopg.connect(TEST_URL) as conn:
    # own venue, so the running match cannot overlap a sample match (EXCLUDE constraint)
    test_venue = conn.execute("""INSERT INTO venues (sport_id, name, address, city, district, hourly_price)
                                 VALUES (%s, 'Eren Test Pitch', 'Test St. 1', 'İstanbul', 'Kadıköy', 100)
                                 RETURNING venue_id""", (SPORT_A,)).fetchone()[0]
    expired = conn.execute("""INSERT INTO matches
                              (venue_id, organizer_id, home_team_id, away_team_id, title,
                               start_time, end_time, capacity, min_skill, max_skill, status)
                              VALUES (%s, %s, %s, %s, 'Eren expired proposal',
                                      LOCALTIMESTAMP - INTERVAL '30 minutes', LOCALTIMESTAMP + INTERVAL '30 minutes',
                                      10, 1, 5, 'pending') RETURNING match_id""",
                           (test_venue, CAP, HOME, AWAY)).fetchone()[0]
home_page = c.get(f"/teams/{HOME}").get_data(as_text=True)
away_page = away.get(f"/teams/{AWAY}").get_data(as_text=True)
check("expired proposal is not listed as sent or upcoming", f'href="/matches/{expired}"' not in home_page)
check("expired proposal is not listed as incoming", f'href="/matches/{expired}"' not in away_page)
r = away.post(f"/teams/matches/{expired}/accept", follow_redirects=True)
check("expired proposal still cannot be accepted directly", "expired" in flashes(r).lower())

with psycopg.connect(TEST_URL) as conn:
    incoming = conn.execute("""INSERT INTO matches
                               (venue_id, organizer_id, home_team_id, away_team_id, title,
                                start_time, end_time, capacity, min_skill, max_skill, status)
                               VALUES (%s, %s, %s, %s, 'Eren confirm reject',
                                       '2030-06-01T22:10', '2030-06-01T23:10', 10, 1, 5, 'pending')
                               RETURNING match_id""", (test_venue, CAP, HOME, AWAY)).fetchone()[0]
away_page = away.get(f"/teams/{AWAY}").get_data(as_text=True)
reject_form = re.search(rf'action="/teams/matches/{incoming}/reject"[^>]*>', away_page)
check("reject asks for confirmation", reject_form is not None and "confirm(" in reject_form.group(0))

r = other.post(f"/teams/{HOME}/delete", follow_redirects=True)
check("non-captain cannot delete the team", r.status_code in (403, 405) or other.get(f"/teams/{HOME}/delete").status_code == 403)

with psycopg.connect(TEST_URL) as conn:
    pending_delete_match = conn.execute("""INSERT INTO matches
                                           (venue_id, organizer_id, home_team_id, away_team_id, title,
                                            start_time, end_time, capacity, min_skill, max_skill, status)
                                           VALUES (%s, %s, %s, %s, 'Pending delete match',
                                                   '2030-04-01T22:10', '2030-04-01T23:10',
                                                   10, 1, 5, 'pending') RETURNING match_id""",
                                        (venue_a, CAP, PENDING_DELETE, AWAY)).fetchone()[0]
    open_delete_match = conn.execute("""INSERT INTO matches
                                        (venue_id, organizer_id, home_team_id, away_team_id, title,
                                         start_time, end_time, capacity, min_skill, max_skill, status)
                                        VALUES (%s, %s, %s, %s, 'Open delete match',
                                                '2030-05-01T22:10', '2030-05-01T23:10',
                                                10, 1, 5, 'open') RETURNING match_id""",
                                     (venue_a, CAP, OPEN_DELETE, AWAY)).fetchone()[0]

r = c.post(f"/teams/{PENDING_DELETE}/delete", follow_redirects=True)
check("deleting a team cancels pending matches",
      "deleted" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (pending_delete_match,)) == "cancelled"
      and one("SELECT COUNT(*) FROM teams WHERE team_id = %s", (PENDING_DELETE,)) == 0)
check("pending match remains valid after team deletion",
      one("""SELECT COUNT(*) FROM matches
             WHERE match_id = %s AND status = 'cancelled'
               AND home_team_id IS NULL AND away_team_id = %s""",
          (pending_delete_match, AWAY)) == 1)

r = c.post(f"/teams/{OPEN_DELETE}/delete", follow_redirects=True)
check("deleting a team cancels open matches",
      "deleted" in flashes(r).lower()
      and one("SELECT status FROM matches WHERE match_id = %s", (open_delete_match,)) == "cancelled"
      and one("SELECT COUNT(*) FROM teams WHERE team_id = %s", (OPEN_DELETE,)) == 0)
check("open match has no deleted team reference",
      one("""SELECT COUNT(*) FROM matches
             WHERE match_id = %s AND status = 'cancelled'
               AND home_team_id IS NULL AND away_team_id = %s""",
          (open_delete_match, AWAY)) == 1)

print("\n== Pagination")
page = guest.get("/teams/?page=1")
check("list is paginated (20 per page)", b"Page 1" in page.data)


failed = sum(1 for ok in results if not ok)
print(f"\n{len(results) - failed}/{len(results)} checks passed.")
sys.exit(1 if failed else 0)
