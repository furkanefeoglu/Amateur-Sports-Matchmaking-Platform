"""Focused PostgreSQL + Flask tests. No mocks and no application database rebuild.

Run: python tests/test_matches.py
Use MATCH_TEST_ADMIN_URL (or DATABASE_URL) for a server role with CREATEDB.
A uniquely named test database is created and dropped; existing databases are untouched.
These checks use the existing shared profile routes. Concurrent profile changes and
team-match profile protection require the separate profile integration.
"""
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")
from app import create_app


class MatchesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = os.environ.get("MATCH_TEST_ADMIN_URL") or os.environ.get("DATABASE_URL")
        if not base:
            raise RuntimeError("Set MATCH_TEST_ADMIN_URL to a PostgreSQL server role with CREATEDB.")
        info = psycopg.conninfo.conninfo_to_dict(base)
        info["connect_timeout"] = "5"
        info["options"] = "-c statement_timeout=20000 -c lock_timeout=15000"
        info["dbname"] = "postgres"
        cls.admin_url = psycopg.conninfo.make_conninfo(**info)
        cls.dbname = "match_test_" + uuid4().hex[:16]
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(cls.dbname)))
        cls.addClassCleanup(cls.drop_database)
        info["dbname"] = cls.dbname
        cls.url = psycopg.conninfo.make_conninfo(**info)
        with psycopg.connect(cls.url) as conn:
            for path in sorted((ROOT / "sql/tables").glob("*.sql")):
                conn.execute(path.read_text(encoding="utf-8"))
        previous_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = cls.url
        try:
            cls.app = create_app()
        finally:
            if previous_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_url
        cls.app.config.update(TESTING=True, SECRET_KEY="match-tests")

    @classmethod
    def drop_database(cls):
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.dbname)))

    def db(self, statement, params=None):
        with psycopg.connect(self.url, row_factory=dict_row) as conn:
            cur = conn.execute(statement, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def one(self, statement, params=None):
        return self.db(statement, params)[0]

    def setUp(self):
        self.db("TRUNCATE users, sports CASCADE")
        self.sport = self.one("INSERT INTO sports (name, players_per_side) VALUES ('Football', 5) RETURNING sport_id")["sport_id"]
        self.other_sport = self.one("INSERT INTO sports (name, players_per_side) VALUES ('Tennis', 1) RETURNING sport_id")["sport_id"]
        self.users = []
        for index in range(5):
            uid = self.one("""INSERT INTO users (username, email, password_hash, full_name, city)
                              VALUES (%s, %s, 'test', 'Test Player', 'İstanbul') RETURNING user_id""",
                           (f"player{index}", f"p{index}@example.com"))["user_id"]
            self.users.append(uid)
            self.db("INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)", (uid, self.sport))
        self.host, self.p1, self.p2, self.p3, self.p4 = self.users
        self.venues = [self.one("""INSERT INTO venues (sport_id, name, address, city, district, hourly_price)
                                    VALUES (%s, %s, 'Address', 'İstanbul', 'Maslak', 100) RETURNING venue_id""",
                                (self.sport, f"Court {i}"))["venue_id"] for i in range(3)]
        self.start = self.one("SELECT (clock_timestamp()::timestamp + INTERVAL '2 days')::timestamp(0) AS t")["t"]

    def client(self, uid=None):
        client = self.app.test_client()
        if uid:
            with client.session_transaction() as session:
                session["user_id"] = uid
        return client

    def form(self, **changes):
        data = dict(title="Practice", venue_id=self.venues[0], start_time=self.start.isoformat(),
                    end_time=(self.start + timedelta(hours=1)).isoformat(), capacity=3, min_skill=2, max_skill=4)
        data.update(changes)
        return data

    def post(self, path, data=None, uid=None):
        return self.client(uid or self.host).post(path, data=data or {}, follow_redirects=True)

    def create(self, uid=None, **changes):
        response = self.post("/matches/new", self.form(**changes), uid)
        self.assertIn(b"Match created.", response.data)
        return self.one("SELECT MAX(match_id) AS id FROM matches")["id"]

    def match(self, mid):
        return self.one("SELECT * FROM matches WHERE match_id = %s", (mid,))

    def join(self, mid, uid=None):
        return self.post(f"/matches/{mid}/join", {"side": "away"}, uid or self.p1)

    def count(self, mid):
        return self.one("SELECT COUNT(*) AS n FROM match_participants WHERE match_id = %s", (mid,))["n"]

    def past(self, mid, hours=1):
        self.db("""UPDATE matches SET start_time = clock_timestamp()::timestamp - (%s + 1) * INTERVAL '1 hour',
                   end_time = clock_timestamp()::timestamp - %s * INTERVAL '1 hour' WHERE match_id = %s""", (hours, hours, mid))

    def scores(self, **changes):
        values = {"home_score": 2, "away_score": 1, f"attendance_{self.host}": "attended"}
        values.update(changes)
        return values

    def assert_db_error(self, error_type, statement, params=None):
        with self.assertRaises(error_type):
            with psycopg.connect(self.url) as conn:
                conn.execute(statement, params)

    def race(self, lock_sql, lock_params, actions):
        """Hold a row until both independent HTTP requests demonstrably wait for a DB lock."""
        with psycopg.connect(self.url) as blocker, ThreadPoolExecutor(max_workers=2) as pool:
            blocker.execute(lock_sql, lock_params)
            futures = [pool.submit(action) for action in actions]
            deadline = time.monotonic() + 10
            waiting = 0
            try:
                while time.monotonic() < deadline:
                    waiting = self.one("""SELECT COUNT(*) AS n FROM pg_stat_activity
                                          WHERE datname = current_database() AND wait_event_type = 'Lock'""")["n"]
                    if waiting >= 2:
                        break
                    time.sleep(0.03)
            finally:
                blocker.commit()
            responses = [f.result(timeout=15) for f in futures]
        self.assertGreaterEqual(waiting, 2, "The requests must actually contend on locks")
        self.assertTrue(all(r.status_code == 200 for r in responses))
        return responses

    def test_create_and_all_pages(self):
        mid = self.create()
        self.assertEqual(self.count(mid), 1)
        self.assertEqual(self.match(mid)["organizer_id"], self.host)
        for path in ("/matches/", "/matches/new", f"/matches/{mid}", f"/matches/{mid}/edit", "/matches/finder", "/matches/history"):
            self.assertEqual(self.client(self.host).get(path).status_code, 200, path)
        self.assertIn(b"Practice", self.client().get("/matches/?sport=Football&city=%C4%B0stanbul&skill=3").data)
        self.assertNotIn(b"Practice", self.client().get("/matches/?skill=5").data)
        self.assertEqual(self.client().get("/matches/?date=bad&page=999999999999999999").status_code, 200)

    def test_list_controls_and_history_filters(self):
        self.create(title="Host practice")
        self.db("UPDATE venues SET city = 'Ankara' WHERE venue_id = %s", (self.venues[1],))
        joined_id = self.create(uid=self.p1, title="Away practice", venue_id=self.venues[1],
                                start_time=(self.start + timedelta(hours=2)).isoformat(),
                                end_time=(self.start + timedelta(hours=3)).isoformat())
        self.join(joined_id, uid=self.host)
        client = self.client(self.host)
        page = client.get("/matches/", query_string={"sport": "Football", "city": "Ankara"}).data
        self.assertIn(b'<select name="sport">', page)
        self.assertIn(b'<select name="city">', page)
        self.assertIn(b'value="Football" selected', page)
        self.assertIn(b'value="Ankara" selected', page)
        self.assertIn(b"Organize a match", page)
        self.assertIn(b"Away practice", page)
        self.assertNotIn(b"Host practice", page)
        self.assertNotIn(b"Organize a match", client.get("/matches/finder").data)
        all_matches = client.get("/matches/history").data
        self.assertNotIn(b"Organize a match", all_matches)
        self.assertEqual(all_matches.count(b"Host practice"), 1)
        self.assertIn(b"Away practice", all_matches)
        organized = client.get("/matches/history?view=organized").data
        self.assertIn(b"Host practice", organized)
        self.assertNotIn(b"Away practice", organized)
        joined = client.get("/matches/history?view=joined").data
        self.assertIn(b"Away practice", joined)
        self.assertNotIn(b"Host practice", joined)

    def test_invalid_creation_is_atomic(self):
        for change in ({"min_skill": 4, "max_skill": 5}, {"capacity": 0}, {"capacity": -1}, {"capacity": "abc"},
                       {"venue_id": 999999}, {"title": " "}, {"min_skill": 5, "max_skill": 1},
                       {"start_time": "bad"}, {"start_time": (self.start - timedelta(days=3)).isoformat()},
                       {"end_time": self.start.isoformat()}, {"end_time": (self.start - timedelta(hours=1)).isoformat()}):
            with self.subTest(change=change):
                self.assertEqual(self.post("/matches/new", self.form(**change)).status_code, 200)
                self.assertEqual(self.one("SELECT COUNT(*) AS n FROM matches")["n"], 0)
        self.db("DELETE FROM user_sport_profiles WHERE user_id = %s", (self.host,))
        self.assertIn(b"needs a profile", self.post("/matches/new", self.form()).data)
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_participants")["n"], 0)

    def test_venue_exclusion_boundaries_and_cancel(self):
        mid = self.create()
        for start, end in [(0, 2), (0.25, 0.75), (-0.5, 2), (0.5, 1.5)]:
            with self.subTest(start=start, end=end):
                response = self.post("/matches/new", self.form(start_time=(self.start + timedelta(hours=start)).isoformat(),
                                    end_time=(self.start + timedelta(hours=end)).isoformat()), self.p1)
                self.assertIn(b"already booked", response.data)
        self.create(uid=self.p1, start_time=(self.start + timedelta(hours=1)).isoformat(), end_time=(self.start + timedelta(hours=2)).isoformat())
        self.create(uid=self.p2, venue_id=self.venues[1])
        self.post(f"/matches/{mid}/cancel")
        self.assertEqual(self.match(mid)["status"], "cancelled")
        self.create(uid=self.p3)
        self.assertEqual(self.count(mid), 1)

    def test_edit_overlap_and_organizer_validation(self):
        mid = self.create()
        self.create(uid=self.p1, venue_id=self.venues[1])
        self.assertIn(b"already booked", self.post(f"/matches/{mid}/edit", self.form(venue_id=self.venues[1])).data)
        self.assertEqual(self.match(mid)["venue_id"], self.venues[0])
        self.assertIn(b"skill range", self.post(f"/matches/{mid}/edit", self.form(min_skill=4, max_skill=5)).data)
        self.assertIn(b"Match updated", self.post(f"/matches/{mid}/edit", self.form(title="Changed", venue_id=self.venues[2])).data)
        self.assertEqual(self.match(mid)["title"], "Changed")

    def test_join_leave_and_capacity(self):
        mid = self.create(capacity=2)
        self.assertIn(b"You joined the match", self.join(mid).data)
        self.assertEqual(self.match(mid)["status"], "full")
        self.assertIn(b"already joined", self.join(mid).data)
        self.assertIn(b"match is full", self.join(mid, self.p2).data)
        self.assertIn(b"organizer cannot leave", self.post(f"/matches/{mid}/leave").data)
        self.assertIn(b"You left the match", self.post(f"/matches/{mid}/leave", uid=self.p1).data)
        self.assertEqual(self.match(mid)["status"], "open")
        self.assertIn(b"not joined", self.post(f"/matches/{mid}/leave", uid=self.p1).data)

    def test_two_player_match_requires_opposite_sides(self):
        mid = self.create(capacity=2)
        page = self.client(self.p1).get(f"/matches/{mid}").data
        self.assertIn(b'<option value="away">Away</option>', page)
        self.assertNotIn(b'<option value="home">Home</option>', page)
        self.assertIn(b"one player on each side", self.post(f"/matches/{mid}/join", {"side": "home"}, self.p1).data)
        self.assertEqual(self.count(mid), 1)
        self.assertEqual(self.match(mid)["status"], "open")
        self.assertIn(b"You joined the match", self.join(mid).data)
        self.assertEqual(self.count(mid), 2)
        self.assertEqual(self.match(mid)["status"], "full")

    def test_two_player_capacity_cannot_create_single_sided_match(self):
        mid = self.create(capacity=3)
        self.assertIn(b"You joined the match", self.post(f"/matches/{mid}/join", {"side": "home"}, self.p1).data)
        response = self.post(f"/matches/{mid}/edit", self.form(capacity=2))
        self.assertIn(b"one player on each side", response.data)
        self.assertEqual(self.match(mid)["capacity"], 3)
        self.assertEqual(self.match(mid)["status"], "open")

    def test_capacity_edit_and_schedule_with_participants(self):
        mid = self.create(capacity=4)
        self.join(mid)
        self.join(mid, self.p2)
        self.assertIn(b"current participant count", self.post(f"/matches/{mid}/edit", self.form(capacity=2)).data)
        self.assertEqual(self.match(mid)["capacity"], 4)
        self.post(f"/matches/{mid}/edit", self.form(capacity=3))
        self.assertEqual(self.match(mid)["status"], "full")
        self.post(f"/matches/{mid}/edit", self.form(capacity=5))
        self.assertEqual(self.match(mid)["status"], "open")
        self.assertIn(b"cannot change", self.post(f"/matches/{mid}/edit", self.form(venue_id=self.venues[1])).data)
        self.db("UPDATE user_sport_profiles SET skill_level = 4 WHERE user_id = %s", (self.p1,))
        self.assertIn(b"skill range", self.post(f"/matches/{mid}/edit", self.form(max_skill=3)).data)

    def test_join_eligibility_and_missing_match(self):
        mid = self.create()
        self.db("UPDATE user_sport_profiles SET skill_level = 5 WHERE user_id = %s", (self.p1,))
        self.assertIn(b"skill range", self.join(mid).data)
        self.db("DELETE FROM user_sport_profiles WHERE user_id = %s", (self.p1,))
        self.assertIn(b"needs a profile", self.join(mid).data)
        self.assertEqual(self.join(999999).status_code, 404)
        self.assertIn(b"Choose the home or away", self.post(f"/matches/{mid}/join", {"side": "invalid"}, self.p2).data)

    def test_player_overlaps_and_q04(self):
        first = self.create(title="First")
        second = self.create(uid=self.p2, venue_id=self.venues[1], title="Conflicting match")
        self.join(first)
        self.assertIn(b"overlapping time", self.join(second).data)
        self.assertIn(b"overlapping time", self.post("/matches/new", self.form(venue_id=self.venues[2]), self.p1).data)
        self.assertNotIn(b"Conflicting match", self.client(self.p1).get("/matches/finder").data)
        self.post(f"/matches/{first}/cancel")
        self.assertIn(b"Conflicting match", self.client(self.p1).get("/matches/finder").data)
        self.assertIn(b"You joined the match", self.join(second).data)

    def test_finder_filters_eligible_matches_by_sport(self):
        self.create(uid=self.p1, title="Football practice")
        for uid in (self.host, self.p2):
            self.db("INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)",
                    (uid, self.other_sport))
        self.db("UPDATE venues SET sport_id = %s WHERE venue_id = %s", (self.other_sport, self.venues[1]))
        self.create(uid=self.p2, title="Tennis practice", venue_id=self.venues[1])

        client = self.client(self.host)
        unfiltered = client.get("/matches/finder").data
        self.assertIn(b"Football practice", unfiltered)
        self.assertIn(b"Tennis practice", unfiltered)
        tennis = client.get("/matches/finder?sport=Tennis").data
        self.assertIn(b'value="Tennis" selected', tennis)
        self.assertIn(b"Tennis practice", tennis)
        self.assertNotIn(b"Football practice", tennis)
        football_only = self.client(self.p3).get("/matches/finder?sport=Tennis").data
        self.assertNotIn(b'value="Tennis"', football_only)
        self.assertNotIn(b"Tennis practice", football_only)

    def test_player_boundary_and_rescheduling(self):
        first = self.create()
        second = self.create(venue_id=self.venues[1], start_time=(self.start + timedelta(hours=1)).isoformat(),
                             end_time=(self.start + timedelta(hours=2)).isoformat())
        self.assertIn(b"overlapping time", self.post(f"/matches/{second}/edit", self.form(venue_id=self.venues[1])).data)
        self.join(first)
        self.assertIn(b"You joined the match", self.join(second).data)

    def test_profile_change_and_removal(self):
        mid = self.create()
        self.post(f"/profile/sports/{self.sport}", {"skill_level": 5})
        self.assertEqual(self.one("SELECT skill_level FROM user_sport_profiles WHERE user_id = %s", (self.host,))["skill_level"], 3)
        self.post(f"/profile/sports/{self.sport}/delete")
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM user_sport_profiles WHERE user_id = %s", (self.host,))["n"], 1)
        self.post(f"/matches/{mid}/cancel")
        self.post(f"/profile/sports/{self.sport}", {"skill_level": 5})
        self.assertEqual(self.one("SELECT skill_level FROM user_sport_profiles WHERE user_id = %s", (self.host,))["skill_level"], 5)

    def test_permissions_and_terminal_states(self):
        mid = self.create()
        self.assertEqual(self.client().post(f"/matches/{mid}/join").status_code, 302)
        for action in ("edit", "cancel", "result"):
            self.assertEqual(self.post(f"/matches/{mid}/{action}", self.form(), self.p1).status_code, 403)
        for state in ("cancelled", "completed"):
            self.db("UPDATE matches SET status = %s WHERE match_id = %s", (state, mid))
            for action in ("join", "leave", "cancel", "edit"):
                self.assertIn(b"have not started", self.post(f"/matches/{mid}/{action}", self.form()).data)
        self.db("UPDATE matches SET status = 'open' WHERE match_id = %s", (mid,))
        self.past(mid)
        for action in ("join", "leave", "cancel", "edit"):
            self.assertIn(b"have not started", self.post(f"/matches/{mid}/{action}", self.form()).data)

    def test_result_and_correction(self):
        mid = self.create()
        self.join(mid)
        self.join(mid, self.p2)
        self.past(mid)
        data = self.scores(**{f"attendance_{self.p1}": "no_show", f"attendance_{self.p2}": "attended"})
        self.assertEqual(self.client(self.host).get(f"/matches/{mid}/result").status_code, 200)
        self.assertIn(b"Result and attendance saved", self.post(f"/matches/{mid}/result", data).data)
        first = self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,))
        data["home_score"] = 4
        data[f"attendance_{self.p1}"] = "attended"
        self.post(f"/matches/{mid}/result", data)
        after = self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,))
        self.assertEqual(after["home_score"], 4)
        self.assertEqual(after["recorded_at"], first["recorded_at"])
        self.assertGreaterEqual(after["updated_at"], first["recorded_at"])
        self.assertEqual(self.match(mid)["status"], "completed")
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 1)
        self.assertEqual(self.one("SELECT status FROM match_participants WHERE match_id = %s AND user_id = %s", (mid, self.p1))["status"], "attended")
        self.assertIn(b"4 : 1", self.client(self.p1).get("/matches/history").data)

    def test_one_on_one_no_show_and_attendance_only_correction(self):
        for uid in (self.host, self.p1):
            self.db("INSERT INTO user_sport_profiles (user_id, sport_id, skill_level) VALUES (%s, %s, 3)",
                    (uid, self.other_sport))
        self.db("UPDATE venues SET sport_id = %s WHERE venue_id = %s", (self.other_sport, self.venues[0]))
        mid = self.create(capacity=2)
        self.join(mid)
        self.past(mid)
        path = f"/matches/{mid}/result"
        invalid = self.scores(**{f"attendance_{self.host}": "no_show", f"attendance_{self.p1}": "attended"})
        self.assertIn(b"A score requires at least one Attended player on each side", self.post(path, invalid).data)
        self.assertEqual(self.db("SELECT * FROM match_results WHERE match_id = %s", (mid,)), [])
        self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"joined"})
        played = self.scores(**{f"attendance_{self.p1}": "attended"})
        self.assertIn(b"Result and attendance saved", self.post(path, played).data)
        saved = self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,))
        invalid = self.scores(**{f"attendance_{self.p1}": "no_show"})
        self.assertIn(b"A score requires at least one Attended player on each side", self.post(path, invalid).data)
        self.assertEqual(self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,)), saved)
        self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"attended"})

        invalid.update(home_score="", away_score="")
        self.assertIn(b"Attendance saved. No score was recorded.", self.post(path, invalid).data)
        self.assertEqual(self.db("SELECT * FROM match_results WHERE match_id = %s", (mid,)), [])
        self.assertEqual(self.match(mid)["status"], "completed")
        self.assertEqual(self.one("SELECT status FROM match_participants WHERE match_id = %s AND user_id = %s", (mid, self.p1))["status"], "no_show")
        self.assertIn(b"Match not played", self.client(self.host).get(f"/matches/{mid}").data)
        history = self.client(self.host).get("/matches/history").data
        self.assertIn(b"Match not played", history)
        self.assertNotIn(b"Report pending", history)
        self.assertNotIn(b"Result not recorded", history)

        both_absent = self.scores(home_score="", away_score="", **{
            f"attendance_{self.host}": "no_show", f"attendance_{self.p1}": "no_show"})
        self.assertIn(b"Attendance saved. No score was recorded.", self.post(path, both_absent).data)
        self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"no_show"})
        self.assertEqual(self.db("SELECT * FROM match_results WHERE match_id = %s", (mid,)), [])

        self.assertIn(b"Result and attendance saved", self.post(path, played).data)
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results WHERE match_id = %s", (mid,))["n"], 1)
        self.assertNotIn(b"Match not played", self.client(self.p1).get("/matches/history").data)
        self.past(mid, 49)
        self.assertIn(b"48 hours", self.post(path, invalid).data)
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results WHERE match_id = %s", (mid,))["n"], 1)

    def test_result_without_opponent(self):
        mid = self.create(capacity=2)
        self.past(mid)
        path = f"/matches/{mid}/result"
        self.assertIn(b"A score requires at least one Attended player on each side", self.post(path, self.scores()).data)
        self.assertEqual(self.db("SELECT * FROM match_results WHERE match_id = %s", (mid,)), [])
        self.assertIn(b"Report pending", self.client(self.host).get("/matches/history").data)
        data = self.scores(home_score="", away_score="")
        self.assertIn(b"Attendance saved. No score was recorded.", self.post(path, data).data)
        self.assertEqual(self.match(mid)["status"], "completed")
        self.assertEqual(self.one("SELECT status FROM match_participants WHERE match_id = %s", (mid,))["status"], "attended")
        self.assertNotIn(b"Report pending", self.client(self.host).get("/matches/history").data)

    def test_result_with_players_on_only_one_side(self):
        mid = self.create(capacity=3)
        self.post(f"/matches/{mid}/join", {"side": "home"}, self.p1)
        self.past(mid)
        path = f"/matches/{mid}/result"
        data = self.scores(**{f"attendance_{self.p1}": "attended"})
        self.assertIn(b"A score requires at least one Attended player on each side", self.post(path, data).data)
        self.assertEqual(self.db("SELECT * FROM match_results WHERE match_id = %s", (mid,)), [])
        data.update(home_score="", away_score="")
        self.assertIn(b"Attendance saved. No score was recorded.", self.post(path, data).data)
        self.assertEqual(self.match(mid)["status"], "completed")

    def test_history_prioritizes_actionable_reports_for_organizer(self):
        mid = self.create(title="Finished practice")
        self.join(mid)
        self.past(mid)
        self.create(title="Upcoming practice")
        host = self.client(self.host)
        history = host.get("/matches/history").data
        self.assertIn(b"Results and attendance due", history)
        self.assertIn(f'/matches/{mid}/result'.encode(), history)
        self.assertLess(history.index(b"Finished practice"), history.index(b"Upcoming practice"))
        self.assertNotIn(b"Report pending", self.client(self.p1).get("/matches/history").data)

        self.past(mid, 49)
        self.assertNotIn(b"Report pending", host.get("/matches/history").data)
        self.past(mid)
        self.db("UPDATE matches SET status = 'cancelled' WHERE match_id = %s", (mid,))
        self.assertNotIn(b"Report pending", host.get("/matches/history").data)
        self.db("UPDATE matches SET status = 'open' WHERE match_id = %s", (mid,))
        self.post(f"/matches/{mid}/result", self.scores(**{f"attendance_{self.p1}": "attended"}))
        history = host.get("/matches/history").data
        self.assertIn(b"2 : 1", history)
        self.assertNotIn(b"Report pending", history)

    def test_finished_match_is_completed_without_a_result(self):
        mid = self.create(capacity=2)
        self.join(mid)
        host = self.client(self.host)
        participant = self.client(self.p1)
        detail_path = f"/matches/{mid}"
        self.assertIn(b"Status: <b>Full</b>", host.get(detail_path).data)
        self.past(mid)
        for client in (host, participant):
            details = client.get(detail_path).data
            self.assertIn(b"Status: <b>Completed</b>", details)
            self.assertIn(b"Result not recorded", details)
            self.assertIn("Completed · Result not recorded".encode(), client.get("/matches/history").data)
        self.assertEqual(self.match(mid)["status"], "completed")
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 0)

        self.teams(mid)
        # a proposal that nobody answered before the match time ends as cancelled
        for stored, status in (("pending", "cancelled"), ("cancelled", "cancelled")):
            self.db("UPDATE matches SET status = %s WHERE match_id = %s", (stored, mid))
            details = host.get(detail_path).data
            self.assertIn(f"Status: <b>{status.capitalize()}</b>".encode(), details)
            self.assertEqual(self.match(mid)["status"], status)
            self.assertNotIn(b"Result not recorded", details)
            history = host.get("/matches/history").data
            self.assertIn(status.capitalize().encode(), history)
            self.assertNotIn(b"Result not recorded", history)

    def test_finished_matches_complete_before_non_match_pages(self):
        first = self.create(title="Ended open match")
        second = self.create(uid=self.p1, venue_id=self.venues[1], capacity=2, title="Ended full match")
        self.join(second, self.p2)
        future = self.create(uid=self.p3, venue_id=self.venues[2], title="Future match")
        self.past(first, 2)
        self.past(second)
        self.assertEqual(self.match(first)["status"], "open")
        self.assertEqual(self.match(second)["status"], "full")

        # Opening the home page also persists the elapsed match statuses.
        self.assertEqual(self.client().get("/").status_code, 200)
        self.assertEqual(self.match(first)["status"], "completed")
        self.assertEqual(self.match(second)["status"], "completed")
        self.assertEqual(self.match(future)["status"], "open")
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 0)
        self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id IN (%s, %s)", (first, second))}, {"joined"})
        history = self.client(self.host).get("/matches/history").data
        self.assertIn(b"Report pending", history)
        self.assertIn(f'/matches/{first}/result'.encode(), history)
        self.assertEqual(self.match(first)["status"], "completed")

    def test_result_rejections_are_atomic(self):
        mid = self.create()
        self.join(mid)
        valid = self.scores(**{f"attendance_{self.p1}": "attended"})
        self.assertIn(b"48 hours", self.post(f"/matches/{mid}/result", valid).data)
        self.past(mid)
        for data in ({**valid, "home_score": -1}, {**valid, "away_score": "bad"}, {**valid, "home_score": 32768},
                     {**valid, "home_score": ""}, {**valid, "away_score": ""},
                     {**valid, f"attendance_{self.p2}": "attended"},
                     {**valid, f"attendance_{self.host}": "joined"}, self.scores(), {"home_score": 1, "away_score": 1}):
            self.post(f"/matches/{mid}/result", data)
            self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 0)
            self.assertEqual(self.match(mid)["status"], "completed")
            self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"joined"})
        self.past(mid, 49)
        self.assertIn(b"48 hours", self.post(f"/matches/{mid}/result", valid).data)
        self.past(mid)
        self.db("UPDATE matches SET status = 'cancelled' WHERE match_id = %s", (mid,))
        self.assertIn(b"48 hours", self.post(f"/matches/{mid}/result", valid).data)

    def test_database_constraints_and_cascade(self):
        mid = self.create()
        checks = [(psycopg.errors.CheckViolation, "UPDATE matches SET capacity = 0 WHERE match_id = %s", (mid,)),
                  (psycopg.errors.CheckViolation, "UPDATE matches SET end_time = start_time WHERE match_id = %s", (mid,)),
                  (psycopg.errors.CheckViolation, "UPDATE matches SET min_skill = 5 WHERE match_id = %s", (mid,)),
                  (psycopg.errors.NotNullViolation, "UPDATE matches SET capacity = NULL WHERE match_id = %s", (mid,)),
                  (psycopg.errors.ForeignKeyViolation, "UPDATE matches SET venue_id = 999999 WHERE match_id = %s", (mid,)),
                  (psycopg.errors.ForeignKeyViolation, "UPDATE matches SET organizer_id = 999999 WHERE match_id = %s", (mid,)),
                  (psycopg.errors.ForeignKeyViolation, "DELETE FROM venues WHERE venue_id = %s", (self.venues[0],)),
                  (psycopg.errors.UniqueViolation, "INSERT INTO match_participants (match_id, user_id, side) VALUES (%s, %s, 'away')", (mid, self.host)),
                  (psycopg.errors.ForeignKeyViolation, "INSERT INTO match_results (match_id, home_score, away_score) VALUES (999999, 0, 0)", None),
                  (psycopg.errors.CheckViolation, "INSERT INTO match_results (match_id, home_score, away_score) VALUES (%s, -1, 0)", (mid,))]
        for error, statement, params in checks:
            with self.subTest(statement=statement):
                self.assert_db_error(error, statement, params)
        self.join(mid)
        self.past(mid)
        self.assertIn(b"Result and attendance saved", self.post(f"/matches/{mid}/result", self.scores(**{f"attendance_{self.p1}": "attended"})).data)
        self.assert_db_error(psycopg.errors.UniqueViolation,
                             "INSERT INTO match_results (match_id, home_score, away_score) VALUES (%s, 1, 1)", (mid,))
        self.db("DELETE FROM matches WHERE match_id = %s", (mid,))
        self.assertEqual(self.count(mid), 0)
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 0)

    def test_concurrent_last_place(self):
        mid = self.create(capacity=2)
        responses = self.race("SELECT 1 FROM matches WHERE match_id = %s FOR UPDATE", (mid,),
                              [lambda: self.join(mid, self.p1), lambda: self.join(mid, self.p2)])
        self.assertEqual(sum(b"You joined the match" in r.data for r in responses), 1)
        self.assertEqual(self.count(mid), 2)
        self.assertEqual(self.match(mid)["status"], "full")

    def test_concurrent_capacity_and_join(self):
        mid = self.create(capacity=3)
        self.join(mid)
        self.race("SELECT 1 FROM matches WHERE match_id = %s FOR UPDATE", (mid,),
                  [lambda: self.join(mid, self.p2), lambda: self.post(f"/matches/{mid}/edit", self.form(capacity=2))])
        match = self.match(mid)
        self.assertLessEqual(self.count(mid), match["capacity"])
        self.assertEqual(match["status"], "full")

    def test_concurrent_player_overlaps(self):
        first = self.create()
        second = self.create(uid=self.p2, venue_id=self.venues[1])
        responses = self.race("SELECT 1 FROM users WHERE user_id = %s FOR UPDATE", (self.p1,),
                              [lambda: self.join(first), lambda: self.join(second)])
        self.assertEqual(sum(b"You joined the match" in r.data for r in responses), 1)

    def test_concurrent_venue_reservation(self):
        # Hold an uncommitted booking. Both HTTP creates must wait on EXCLUDE, then fail.
        with psycopg.connect(self.url) as blocker, ThreadPoolExecutor(max_workers=2) as pool:
            blocker.execute("""INSERT INTO matches (venue_id, organizer_id, title, start_time, end_time, capacity, min_skill, max_skill)
                               VALUES (%s, %s, 'Blocking booking', %s, %s, 3, 1, 5)""",
                            (self.venues[0], self.host, self.start, self.start + timedelta(hours=1)))
            futures = [pool.submit(self.post, "/matches/new", self.form(), uid) for uid in (self.p1, self.p2)]
            deadline = time.monotonic() + 10
            waiting = 0
            try:
                while time.monotonic() < deadline:
                    waiting = self.one("SELECT COUNT(*) AS n FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")["n"]
                    if waiting >= 2:
                        break
                    time.sleep(0.03)
            finally:
                blocker.commit()
            responses = [f.result(timeout=15) for f in futures]
        self.assertGreaterEqual(waiting, 2)
        self.assertTrue(all(b"already booked" in r.data for r in responses))
        self.assertEqual(self.one("SELECT COUNT(*) AS n FROM matches")["n"], 1)

    def teams(self, mid):
        ids = []
        for uid, name in ((self.host, "Home team"), (self.p1, "Away team")):
            with psycopg.connect(self.url) as conn:
                tid = conn.execute("INSERT INTO teams (sport_id, captain_id, name, city) VALUES (%s, %s, %s, 'İstanbul') RETURNING team_id",
                                   (self.sport, uid, name)).fetchone()[0]
                conn.execute("INSERT INTO team_members (team_id, user_id) VALUES (%s, %s)", (tid, uid))
                ids.append(tid)
        self.db("UPDATE matches SET home_team_id = %s, away_team_id = %s WHERE match_id = %s", (*ids, mid))
        return ids

    def test_team_membership_side_and_pending_status(self):
        mid = self.create()
        self.teams(mid)
        self.assertIn(b"must belong to the team", self.join(mid, self.p2).data)
        self.assertIn(b"must belong to the team", self.post(f"/matches/{mid}/join", {"side": "home"}, self.p1).data)
        self.db("UPDATE matches SET status = 'pending' WHERE match_id = %s", (mid,))
        self.assertIn(b"have not started", self.join(mid).data)
        self.db("UPDATE matches SET status = 'open' WHERE match_id = %s", (mid,))
        self.assertIn(b"You joined the match", self.join(mid).data)

    def test_team_deletion_documented_schema_issue(self):
        mid = self.create()
        home, away = self.teams(mid)
        self.db("UPDATE matches SET status = 'pending' WHERE match_id = %s", (mid,))
        self.assert_db_error(psycopg.errors.CheckViolation, "DELETE FROM teams WHERE team_id = %s", (home,))
        self.db("DELETE FROM teams WHERE team_id = %s", (away,))
        self.assertIsNone(self.match(mid)["away_team_id"])
        self.assertEqual(self.match(mid)["status"], "pending")
        # Even if another component accepts this broken proposal, our join / Q-04 reject it.
        self.db("UPDATE matches SET status = 'open' WHERE match_id = %s", (mid,))
        self.assertIn(b"missing team", self.join(mid).data)
        self.assertNotIn(b"Practice", self.client(self.p1).get("/matches/finder").data)

    def test_historical_price_is_preserved(self):
        mid = self.create()
        self.past(mid)
        statement = (ROOT / "sql/queries/q2_venue_popularity.sql").read_text(encoding="utf-8")
        before = next(row for row in self.db(statement) if row["venue_id"] == self.venues[0])
        self.db("UPDATE venues SET hourly_price = 200 WHERE venue_id = %s", (self.venues[0],))
        after = next(row for row in self.db(statement) if row["venue_id"] == self.venues[0])
        self.assertEqual(after["estimated_revenue"], before["estimated_revenue"])  # booked price is kept (venue_booking_prices)

    def test_concurrent_duplicate_join_and_cancel(self):
        mid = self.create()
        responses = self.race("SELECT 1 FROM users WHERE user_id = %s FOR UPDATE", (self.p1,),
                              [lambda: self.join(mid), lambda: self.join(mid)])
        self.assertEqual(sum(b"You joined the match" in r.data for r in responses), 1)
        self.race("SELECT 1 FROM matches WHERE match_id = %s FOR UPDATE", (mid,),
                  [lambda: self.join(mid, self.p2), lambda: self.post(f"/matches/{mid}/cancel")])
        self.assertEqual(self.match(mid)["status"], "cancelled")
        self.assertLessEqual(self.count(mid), self.match(mid)["capacity"])

    def test_result_rollback_after_database_error(self):
        mid = self.create()
        self.join(mid)
        self.past(mid)
        path = f"/matches/{mid}/result"
        valid = self.scores(**{f"attendance_{self.p1}": "attended"})
        trigger = """CREATE TRIGGER test_attendance_error BEFORE UPDATE ON match_participants
                     FOR EACH ROW EXECUTE FUNCTION test_attendance_error()"""
        with psycopg.connect(self.url) as conn:
            conn.execute("""CREATE FUNCTION test_attendance_error() RETURNS trigger LANGUAGE plpgsql AS $$
                            BEGIN RAISE check_violation USING MESSAGE = 'Test failure during attendance update'; END $$""")
            conn.execute(trigger)
        try:
            self.post(path, valid)
            self.assertEqual(self.one("SELECT COUNT(*) AS n FROM match_results")["n"], 0)
            self.assertEqual(self.match(mid)["status"], "completed")
            self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"joined"})

            self.db("DROP TRIGGER test_attendance_error ON match_participants")
            self.assertIn(b"Result and attendance saved", self.post(path, valid).data)
            saved = self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,))
            self.db(trigger)
            attendance_only = self.scores(home_score="", away_score="", **{f"attendance_{self.p1}": "no_show"})
            self.post(path, attendance_only)
            self.assertEqual(self.one("SELECT * FROM match_results WHERE match_id = %s", (mid,)), saved)
            self.assertEqual(self.match(mid)["status"], "completed")
            self.assertEqual({p["status"] for p in self.db("SELECT status FROM match_participants WHERE match_id = %s", (mid,))}, {"attended"})
        finally:
            self.db("DROP TRIGGER IF EXISTS test_attendance_error ON match_participants")
            self.db("DROP FUNCTION test_attendance_error()")

    def test_result_uses_account_deletion_lock_order(self):
        mid = self.create()
        self.join(mid)
        self.past(mid)
        with psycopg.connect(self.url) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
            blocker.execute("SELECT 1 FROM users WHERE user_id = %s FOR UPDATE", (self.host,))
            future = pool.submit(self.post, f"/matches/{mid}/result", self.scores(**{f"attendance_{self.p1}": "attended"}))
            waiting = 0
            deadline = time.monotonic() + 10
            try:
                while time.monotonic() < deadline:
                    waiting = self.one("SELECT COUNT(*) AS n FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")["n"]
                    if waiting:
                        break
                    time.sleep(0.03)
                # Account deletion can now lock its matches: result must not hold the match yet.
                blocker.execute("SET LOCAL lock_timeout = '1s'")
                blocker.execute("SELECT 1 FROM matches WHERE match_id = %s FOR UPDATE", (mid,))
            finally:
                blocker.commit()
            response = future.result(timeout=15)
        self.assertGreaterEqual(waiting, 1)
        self.assertIn(b"Result and attendance saved", response.data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
