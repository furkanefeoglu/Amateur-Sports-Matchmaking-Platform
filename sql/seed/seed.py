"""Fill the database with realistic sample data.

Run it through scripts/setup_db.py (which creates the tables first), or alone:
    python sql/seed/seed.py

Every row respects the constraints in sql/tables: foreign keys, CHECKs, UNIQUE
indexes, the venue time-overlap EXCLUDE constraint and the captain-is-member
deferred foreign key. All dates are relative to the moment the script runs, so
"last 30 days" and "upcoming" data always exist. The random seed is fixed, so
every run produces the same data.
"""
import hashlib
import os
import random
import secrets
import sys
from datetime import datetime, timedelta

import psycopg
from dotenv import load_dotenv
from faker import Faker
from werkzeug.security import generate_password_hash

RNG = random.Random(302)
fake = Faker("tr_TR")
Faker.seed(302)

NOW = None  # the database's current local time, read when seeding starts
DEMO_PASSWORD = "password123"  # every demo account uses this password

# name, players per side, team sport, popularity weight, positions
SPORTS = [
    ("Football", 7, True, 40, ["goalkeeper", "defender", "midfielder", "forward"]),
    ("Basketball", 5, True, 20, ["point guard", "shooting guard", "forward", "center"]),
    ("Volleyball", 6, True, 12, ["setter", "libero", "outside hitter", "middle blocker"]),
    ("Tennis", 1, False, 12, [None]),
    ("Table tennis", 1, False, 8, [None]),
    ("Padel", 2, False, 8, ["left side", "right side"]),
]
CITIES = {  # city: (share of users, districts)
    "İstanbul": (85, ["Kadıköy", "Beşiktaş", "Şişli", "Üsküdar", "Ataşehir", "Sarıyer", "Bakırköy", "Maltepe"]),
    "Ankara": (6, ["Çankaya", "Yenimahalle", "Keçiören"]),
    "İzmir": (5, ["Bornova", "Karşıyaka", "Konak"]),
    "Bursa": (4, ["Nilüfer", "Osmangazi"]),
}
VENUES_PER_CITY = {"İstanbul": 32, "Ankara": 3, "İzmir": 3, "Bursa": 2}
FIRST_NAMES = ["Ahmet", "Mehmet", "Mustafa", "Ali", "Emre", "Can", "Burak", "Mert", "Kerem", "Onur", "Furkan",
               "Yusuf", "Eren", "Berk", "Kaan", "Oğuz", "Serkan", "Hakan", "Cem", "Barış", "Tolga", "Umut",
               "Arda", "Deniz", "Efe", "Murat", "Selim", "Ozan", "Batuhan", "Alper",
               "Ayşe", "Fatma", "Zeynep", "Elif", "Merve", "Esra", "Selin", "Ece", "Buse", "Gizem",
               "İrem", "Derya", "Seda", "Nazlı", "Cansu", "Damla", "Pınar", "Ezgi", "Melis", "Defne"]
LAST_NAMES = ["Yılmaz", "Kaya", "Demir", "Şahin", "Çelik", "Yıldız", "Yıldırım", "Öztürk", "Aydın", "Özdemir",
              "Arslan", "Doğan", "Kılıç", "Aslan", "Çetin", "Kara", "Koç", "Kurt", "Özkan", "Şimşek",
              "Polat", "Korkmaz", "Erdem", "Güneş", "Aksoy", "Tekin", "Ünal", "Uçar", "Taş", "Bulut"]
TR = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def pick_weighted(items, weights):
    return RNG.choices(items, weights=weights, k=1)[0]


def ascii_slug(text):
    return "".join(ch for ch in text.translate(TR).lower() if ch.isalnum())


def score(sport):
    """A realistic final score for the sport."""
    if sport == "Football":
        return RNG.randint(0, 7), RNG.randint(0, 7)
    if sport == "Basketball":
        return RNG.randint(45, 95), RNG.randint(45, 95)
    # set-based sports: the winner takes 2 (or 3 in volleyball) sets
    best_of = 3 if sport == "Volleyball" else 2
    loser = RNG.randint(0, best_of - 1)
    return (best_of, loser) if RNG.random() < 0.5 else (loser, best_of)


def seed(conn):
    global NOW
    cur = conn.cursor()
    # use the database clock, so "now" matches NOW() in the SQL queries whatever the time zones are
    NOW = cur.execute("SELECT LOCALTIMESTAMP(0)").fetchone()[0]

    # ---------- sports ----------
    sport_ids = {}
    for name, per_side, is_team, _, _ in SPORTS:
        cur.execute(
            "INSERT INTO sports (name, players_per_side, is_team_sport) VALUES (%s, %s, %s) RETURNING sport_id",
            (name, per_side, is_team))
        sport_ids[name] = cur.fetchone()[0]
    sport_info = {name: (per_side, is_team, weight, positions) for name, per_side, is_team, weight, positions in SPORTS}

    # ---------- users ----------
    pw_hash = generate_password_hash(DEMO_PASSWORD)
    users = []  # dicts with id, city, created
    used_names = set()
    city_names = list(CITIES)
    city_weights = [CITIES[c][0] for c in city_names]
    for i in range(300):
        first, last = RNG.choice(FIRST_NAMES), RNG.choice(LAST_NAMES)
        base = ascii_slug(first) + "." + ascii_slug(last)
        username = base[:26]
        if i == 0:  # fixed demo accounts: "admin" (administrator) and "demo" (regular player)
            first, last, username = "Site", "Admin", "admin"
        elif i == 10:
            username = "demo"
        while username in used_names:
            username = f"{base[:24]}{RNG.randint(10, 99)}"
        used_names.add(username)
        city = pick_weighted(city_names, city_weights)
        if i in (0, 10):
            city = "İstanbul"
        # older than every match (at most 180 days ago), so nobody plays or writes before having an account
        created = NOW - timedelta(days=RNG.randint(200, 420), minutes=RNG.randint(0, 1440))
        role = "admin" if i < 2 else "user"
        is_active = not (5 <= i < 9)  # 4 suspended users
        birth = fake.date_of_birth(minimum_age=18, maximum_age=45) if RNG.random() < 0.8 else None
        bio = fake.sentence(nb_words=10) if RNG.random() < 0.4 else None
        cur.execute(
            """INSERT INTO users (username, email, password_hash, full_name, city, birth_date, bio, role,
                                  is_active, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING user_id""",
            (username, f"{username}@example.com", pw_hash, f"{first} {last}", city, birth, bio, role,
             is_active, created))
        users.append({"id": cur.fetchone()[0], "city": city, "created": created, "active": is_active})
        if i in (20, 21):  # one account locked for one IP address right now, one with a few failed attempts
            cur.execute(
                """INSERT INTO login_attempts (account_key, ip_address, failed_count, locked_until, last_failed_at)
                   VALUES (%s, '203.0.113.7', %s, %s, %s)""",
                (f"user:{users[-1]['id']}", 0 if i == 20 else 2,
                 NOW + timedelta(minutes=10) if i == 20 else None, NOW - timedelta(minutes=2)))
    user_by_id = {u["id"]: u for u in users}

    # ---------- user_sport_profiles ----------
    names = [s[0] for s in SPORTS]
    weights = [s[3] for s in SPORTS]
    skill = {}  # (user_id, sport) -> level
    for u in users:
        chosen = set()
        for _ in range(pick_weighted([1, 2, 3], [30, 45, 25])):
            chosen.add(pick_weighted(names, weights))
        for sport in chosen:
            level = pick_weighted([1, 2, 3, 4, 5], [8, 25, 35, 24, 8])
            position = RNG.choice(sport_info[sport][3])
            updated = u["created"] + timedelta(days=RNG.randint(0, 60))
            cur.execute(
                """INSERT INTO user_sport_profiles (user_id, sport_id, skill_level, preferred_position, updated_at)
                   VALUES (%s, %s, %s, %s, %s)""",
                (u["id"], sport_ids[sport], level, position, min(updated, NOW)))
            skill[(u["id"], sport)] = level

    def players(city, sport, lo=1, hi=5):
        return [u["id"] for u in users
                if u["city"] == city and u["active"] and lo <= skill.get((u["id"], sport), 0) <= hi]

    # ---------- password_reset_tokens ----------
    for _ in range(50):
        u = RNG.choice(users)
        kind = pick_weighted(["used", "expired", "valid"], [50, 40, 10])
        created = NOW - timedelta(minutes=10) if kind == "valid" else NOW - timedelta(days=RNG.randint(1, 60))
        used = created + timedelta(minutes=RNG.randint(1, 25)) if kind == "used" else None
        token_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        cur.execute(
            """INSERT INTO password_reset_tokens (user_id, token_hash, created_at, expires_at, used_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (u["id"], token_hash, created, created + timedelta(minutes=30), used))

    # ---------- venues ----------
    venues = []  # dicts with id, sport, city, price
    prefixes = {"Football": "Halı Saha", "Basketball": "Basketbol Sahası", "Volleyball": "Voleybol Salonu",
                "Tennis": "Tenis Kulübü", "Table tennis": "Masa Tenisi Salonu", "Padel": "Padel Kortu"}
    price_range = {"Football": (1500, 3000), "Basketball": (800, 1800), "Volleyball": (800, 1600),
                   "Tennis": (600, 1400), "Table tennis": (200, 500), "Padel": (900, 1800)}
    used_venue_names = set()
    for city, count in VENUES_PER_CITY.items():
        for k in range(count):
            sport = names[k % len(names)] if k < len(names) else pick_weighted(names, weights)
            district = RNG.choice(CITIES[city][1])
            name = f"{district} {prefixes[sport]}"
            n = 2
            while name in used_venue_names:
                name = f"{district} {prefixes[sport]} {n}"
                n += 1
            used_venue_names.add(name)
            lo, hi = price_range[sport]
            price = RNG.randrange(lo, hi + 1, 50)
            indoor = sport in ("Basketball", "Volleyball", "Table tennis") or RNG.random() < 0.3
            cur.execute(
                """INSERT INTO venues (sport_id, name, address, city, district, hourly_price, is_indoor)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING venue_id""",
                (sport_ids[sport], name, fake.street_address(), city, district, price, indoor))
            venues.append({"id": cur.fetchone()[0], "sport": sport, "city": city})

    # ---------- teams + team_members (one transaction, the captain FK is checked at COMMIT) ----------
    teams = []  # dicts with id, sport, city, captain, members
    team_words = ["Kartallar", "Aslanlar", "Yıldızlar", "Fırtına", "Şimşekler", "Kurtlar", "Boğaziçi",
                  "Anadolu", "Martılar", "Kaplanlar", "Rüzgar", "Yıldırım", "Atmaca", "Gece Kuşları", "Kuzey"]
    plan = [("Football", "İstanbul", 12), ("Basketball", "İstanbul", 7), ("Volleyball", "İstanbul", 5),
            ("Football", "Ankara", 2), ("Football", "İzmir", 2), ("Basketball", "İzmir", 1), ("Football", "Bursa", 1)]
    member_of = {}  # user_id -> set(team_id)
    for sport, city, count in plan:
        pool = players(city, sport)
        names_left = team_words[:]
        RNG.shuffle(names_left)
        for _ in range(count):
            size = min(len(pool), RNG.randint(6, 10) if sport == "Football" else RNG.randint(5, 8))
            if size < 2:
                continue
            members = RNG.sample(pool, size)
            captain = members[0]
            created = max(user_by_id[m]["created"] for m in members) + timedelta(days=RNG.randint(1, 30))
            created = min(created, NOW - timedelta(days=40))
            tname = f"{city.split()[0]} {names_left.pop()}" if city != "İstanbul" else names_left.pop()
            cur.execute(
                """INSERT INTO teams (sport_id, captain_id, name, city, description, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s) RETURNING team_id""",
                (sport_ids[sport], captain, tname, city,
                 fake.sentence(nb_words=8) if RNG.random() < 0.7 else None, created))
            tid = cur.fetchone()[0]
            joined_at = {}
            for j, m in enumerate(members):
                joined = created if j == 0 else created + timedelta(days=RNG.randint(1, 30))
                joined_at[m] = min(joined, NOW)
                cur.execute(
                    "INSERT INTO team_members (team_id, user_id, position, joined_at) VALUES (%s, %s, %s, %s)",
                    (tid, m, RNG.choice(sport_info[sport][3]), joined_at[m]))
                member_of.setdefault(m, set()).add(tid)
            teams.append({"id": tid, "sport": sport, "city": city, "captain": captain,
                          "members": members, "joined_at": joined_at, "created": created})

    # ---------- matches, match_participants, match_results ----------
    busy = set()  # (venue_id, date, block) -> 2-hour blocks already booked by a match that is not cancelled
    busy_players = {}  # (date, block) -> players of the matches in that block (a match never leaves its block)
    matches = []

    def free_slot(venue, day_offset):
        for _ in range(20):
            block = RNG.randint(4, 11)  # blocks start at 08:00 ... 22:00
            day = (NOW + timedelta(days=day_offset)).date()
            if (venue["id"], day, block) not in busy:
                start = datetime(day.year, day.month, day.day, block * 2, 0)
                return start, (venue["id"], day, block)
        return None, None

    def add_match(venue, start, key, status, team_pair=None):
        sport = venue["sport"]
        per_side, is_team, _, _ = sport_info[sport]
        capacity = 2 * per_side + (RNG.choice([0, 2]) if per_side >= 5 else 0)
        duration = timedelta(minutes=RNG.choice([60, 90, 120]) if per_side >= 5 else RNG.choice([60, 90]))
        playing = busy_players.setdefault(key[1:], set())  # they cannot play in another match at the same time
        if team_pair:
            home, away = team_pair
            if home["captain"] in playing or (status != "pending" and away["captain"] in playing):
                return None
            lo, hi = 1, 5
            organizer = home["captain"]
            title = f"{home['name_db']} vs {away['name_db']}"
        else:
            lo = RNG.randint(1, 3)
            hi = RNG.randint(lo + 1, 5)
            pool = [p for p in players(venue["city"], sport, lo, hi) if p not in playing]
            if len(pool) < 2:
                return None
            organizer = RNG.choice(pool)
            title = RNG.choice([f"{sport} – {venue['city']} pickup game", f"Weekly {sport.lower()} match",
                                f"{sport} after work", f"Weekend {sport.lower()}", f"{sport} level {lo}-{hi}"])
        cur.execute(
            """INSERT INTO matches (venue_id, organizer_id, home_team_id, away_team_id, title, start_time, end_time,
                                    capacity, min_skill, max_skill, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open') RETURNING match_id""",
            (venue["id"], organizer, team_pair[0]["id"] if team_pair else None,
             team_pair[1]["id"] if team_pair else None, title, start, start + duration, capacity, lo, hi))
        mid = cur.fetchone()[0]
        if status != "cancelled":
            busy.add(key)

        # participants: the organizer first, then players who fit the match
        if team_pair:
            if status == "pending":
                roster = [(organizer, "home")]
            else:
                roster = [(m, "home") for m in home["members"][:per_side + 1] if m not in playing]
                roster += [(m, "away") for m in away["members"][:per_side + 1]
                           if m not in home["members"] and m not in playing]
                roster = roster[:capacity]
        else:
            pool = [p for p in pool if p != organizer]
            if status in ("full", "completed"):
                n = capacity if status == "full" else RNG.randint(max(2, int(capacity * 0.6)), capacity)
            else:
                n = RNG.randint(2, max(2, capacity - 1))
            others = RNG.sample(pool, min(len(pool), n - 1))
            everyone = [organizer] + others
            roster = [(p, "home" if k % 2 == 0 else "away") for k, p in enumerate(everyone)]
        if status == "full" and len(roster) < capacity:
            status = "open"
        if status == "open" and len(roster) >= capacity:
            status = "full"
        if status != "cancelled":
            playing.update(p for p, _ in roster)
        # everybody joined some days ago, also for a match that is still weeks away; the organizer was the first
        joined_base = min(start, NOW) - timedelta(days=RNG.randint(2, 10))
        joined_at = {}
        for k, (p, side) in enumerate(roster):
            if status == "completed":
                st = "attended" if RNG.random() < 0.9 else "no_show"
            else:
                st = "joined"
            joined_at[p] = joined_base + timedelta(hours=RNG.randint(1, 40) if k else 0)
            cur.execute(
                """INSERT INTO match_participants (match_id, user_id, side, status, joined_at)
                   VALUES (%s, %s, %s, %s, %s)""",
                (mid, p, side, st, joined_at[p]))
        cur.execute("UPDATE matches SET status = %s WHERE match_id = %s", (status, mid))
        m = {"id": mid, "sport": sport, "status": status, "start": start, "end": start + duration,
             "organizer": organizer, "roster": [p for p, _ in roster], "joined_at": joined_at, "venue": venue}
        if status == "completed" and RNG.random() < 0.9:
            # A score means the match was played: at least one player attended on each side
            # (the same rule the result form uses).
            cur.execute(
                """UPDATE match_participants mp SET status = 'attended'
                   WHERE mp.match_id = %s
                     AND mp.user_id = (SELECT MIN(x.user_id) FROM match_participants x
                                       WHERE x.match_id = mp.match_id AND x.side = mp.side)
                     AND NOT EXISTS (SELECT 1 FROM match_participants y
                                     WHERE y.match_id = mp.match_id AND y.side = mp.side
                                       AND y.status = 'attended')""", (mid,))
            h, a = score(sport)
            recorded = m["end"] + timedelta(minutes=RNG.randint(10, 600))
            updated = recorded + timedelta(hours=RNG.randint(1, 20)) if RNG.random() < 0.1 else recorded
            cur.execute(
                """INSERT INTO match_results (match_id, home_score, away_score, recorded_by, recorded_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (mid, h, a, organizer, recorded, updated))
        elif status == "completed":
            # The other completed matches were not played: the away side did not show up,
            # so attendance is recorded without a score.
            cur.execute("""UPDATE match_participants SET status = 'no_show'
                           WHERE match_id = %s AND side = 'away'""", (mid,))
        matches.append(m)
        return m

    for t in teams:
        cur.execute("SELECT name FROM teams WHERE team_id = %s", (t["id"],))
        t["name_db"] = cur.fetchone()[0]

    # individual matches: past (completed / cancelled) and upcoming (open / full / cancelled)
    venue_weights = [sport_info[v["sport"]][2] * (3 if v["city"] == "İstanbul" else 1) for v in venues]
    attempts = 0
    while len(matches) < 430 and attempts < 5000:
        attempts += 1
        venue = pick_weighted(venues, venue_weights)
        if RNG.random() < 0.75:  # past; 40% of them in the last 30 days (Q-01 needs recent activity)
            offset = -RNG.randint(1, 30) if RNG.random() < 0.4 else -RNG.randint(31, 180)
            status = "cancelled" if RNG.random() < 0.08 else "completed"
        else:
            offset = RNG.randint(1, 21)
            status = pick_weighted(["open", "full", "cancelled"], [70, 20, 10])
        start, key = free_slot(venue, offset)
        if start is None or start + timedelta(hours=2) > NOW and offset < 0:
            continue
        add_match(venue, start, key, status)

    # team matches: two teams of the same sport and city
    for _ in range(70):
        sport = pick_weighted(["Football", "Basketball", "Volleyball"], [60, 25, 15])
        city = "İstanbul" if RNG.random() < 0.85 else RNG.choice(["Ankara", "İzmir"])
        pair = [t for t in teams if t["sport"] == sport and t["city"] == city]
        vs = [v for v in venues if v["sport"] == sport and v["city"] == city]
        if len(pair) < 2 or not vs:
            continue
        home, away = RNG.sample(pair, 2)
        venue = RNG.choice(vs)
        if RNG.random() < 0.7:
            offset, status = -RNG.randint(1, 35), "completed"
        else:
            offset, status = RNG.randint(1, 14), pick_weighted(["open", "pending"], [60, 40])
        start, key = free_slot(venue, offset)
        if start is None or start < max(home["created"], away["created"]):
            continue
        if offset < 0 and start + timedelta(hours=2) > NOW:  # a past match must already be over
            continue
        add_match(venue, start, key, status, (home, away))

    # ---------- team_requests ----------
    requests = 0
    tries = 0
    pending_pairs = set()
    while requests < 80 and tries < 2000:
        tries += 1
        t = RNG.choice(teams)
        status = pick_weighted(["pending", "accepted", "rejected", "cancelled"], [25, 50, 20, 5])
        rtype = pick_weighted(["join", "invite"], [60, 40])
        if status == "accepted":
            # an accepted request is how a non-captain member joined: reuse that membership
            candidates = [m for m in t["members"][1:]]
            if not candidates:
                continue
            uid = RNG.choice(candidates)
            cur.execute("SELECT joined_at FROM team_members WHERE team_id = %s AND user_id = %s", (t["id"], uid))
            responded = cur.fetchone()[0]
            created = max(responded - timedelta(days=RNG.randint(0, 5), hours=RNG.randint(1, 20)), t["created"])
        else:
            pool = [p for p in players(t["city"], t["sport"]) if p not in t["members"]]
            if not pool:
                continue
            uid = RNG.choice(pool)
            if status == "pending":
                if (t["id"], uid) in pending_pairs:
                    continue
                pending_pairs.add((t["id"], uid))
                created = NOW - timedelta(days=RNG.randint(0, 10), hours=RNG.randint(1, 20))
                responded = None
            else:
                created = NOW - timedelta(days=RNG.randint(11, 60))
                responded = created + timedelta(days=RNG.randint(0, 5), hours=RNG.randint(1, 20))
        if rtype == "join":  # written by the player
            msg = RNG.choice([None, "Takıma katılmak isterim.", "Hafta içi akşamları müsaitim."])
        else:  # written by the captain
            msg = RNG.choice([None, "Bizimle oynamak ister misin?"] +
                             (["Kaleci arıyoruz, ilgilenir misin?"] if t["sport"] == "Football" else []))
        cur.execute(
            """INSERT INTO team_requests (team_id, user_id, request_type, status, message, created_at, responded_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (t["id"], uid, rtype, status, msg, created, responded))
        requests += 1

    # ---------- player_reviews ----------
    comments = ["Çok iyi takım oyuncusu.", "Zamanında geldi, keyifli maçtı.", "Pas oyunu çok iyi.",
                "Biraz sert oynadı.", "Tekrar oynamak isterim.", "Harika savunma.", "Fair play örneği."]
    done = 0
    completed = [m for m in matches if m["status"] == "completed"]
    RNG.shuffle(completed)
    for m in completed:
        if done >= 1450:
            break
        roster = m["roster"]
        if len(roster) < 2:
            continue
        for _ in range(RNG.randint(2, min(8, len(roster) * (len(roster) - 1)))):
            a, b = RNG.sample(roster, 2)
            created = m["end"] + timedelta(hours=RNG.randint(1, 160))
            if created > NOW:
                continue
            rating = pick_weighted([1, 2, 3, 4, 5], [3, 7, 20, 40, 30])
            cur.execute(
                """INSERT INTO player_reviews (match_id, reviewer_id, reviewed_id, rating, comment, is_hidden, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (match_id, reviewer_id, reviewed_id) DO NOTHING""",
                (m["id"], a, b, rating, RNG.choice(comments) if RNG.random() < 0.4 else None,
                 RNG.random() < 0.02, created))
            done += cur.rowcount

    # ---------- messages ----------
    board_lines = ["Herkes saat kaçta orada olur?", "Ben 10 dakika geç kalabilirim.", "Topu ben getiriyorum.",
                   "Yedek forma olan var mı?", "Hava yağmurlu görünüyor, maç yine de var mı?",
                   "Harika maçtı, herkese teşekkürler!", "Bir sonraki maç ne zaman?", "Otopark sahanın arkasında.",
                   "Su ve havlu getirmeyi unutmayın.", "Bu hafta antrenman yapıyor muyuz?"]
    direct_lines = ["Merhaba, maça katılabilir miyim?", "Seviye aralığı benim için uygun mu?",
                    "Takımınıza katılmak istiyorum.", "Maç saati değişebilir mi?", "Teşekkürler, görüşmek üzere!"]
    sent = 0
    while sent < 3000:
        kind = pick_weighted(["match", "team", "direct"], [55, 30, 15])
        if kind == "match":
            m = RNG.choice(matches)
            if not m["roster"]:
                continue
            when = m["start"] - timedelta(days=RNG.randint(0, 5), minutes=RNG.randint(0, 600))
            if m["status"] == "completed":
                when = m["end"] + timedelta(minutes=RNG.randint(5, 600)) if RNG.random() < 0.3 else when
            if when > NOW:
                when = NOW - timedelta(minutes=RNG.randint(1, 600))
            sender = RNG.choice(m["roster"])
            row = (sender, m["id"], None, None, RNG.choice(board_lines), max(when, m["joined_at"][sender]))
        elif kind == "team":
            t = RNG.choice(teams)
            when = NOW - timedelta(days=RNG.randint(0, 40), minutes=RNG.randint(0, 1440))
            sender = RNG.choice(t["members"])
            row = (sender, None, t["id"], None, RNG.choice(board_lines), max(when, t["joined_at"][sender]))
        else:
            target = RNG.choice(matches)["organizer"] if RNG.random() < 0.6 else RNG.choice(teams)["captain"]
            sender = RNG.choice(users)["id"]
            if sender == target:
                continue
            when = NOW - timedelta(days=RNG.randint(0, 60), minutes=RNG.randint(0, 1440))
            row = (sender, None, None, target, RNG.choice(direct_lines), when)
        cur.execute(
            """INSERT INTO messages (sender_id, match_id, team_id, recipient_id, body, is_hidden, sent_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (*row[:5], RNG.random() < 0.01, row[5]))
        sent += 1

    # One report-ready demo match after all random data has been generated.
    # Keep existing records and choose a free interval within the reporting window.
    demo_id, demo_city = cur.execute("SELECT user_id, city FROM users WHERE username = 'demo'").fetchone()
    demo_venues = [v for v in venues if v["city"] == demo_city and (demo_id, v["sport"]) in skill]
    demo_venues.sort(key=lambda v: (v["sport"] != "Tennis", sport_info[v["sport"]][0] != 1, v["id"]))
    for hours in range(1, 47):
        end = NOW - timedelta(hours=hours)
        start = end - timedelta(hours=1)
        overlapping = [m for m in matches if m["status"] != "cancelled" and m["start"] < end and m["end"] > start]
        busy_players = {p for m in overlapping for p in m["roster"]}
        busy_venues = {m["venue"]["id"] for m in overlapping}
        if demo_id in busy_players:
            continue
        for venue in demo_venues:
            if venue["id"] in busy_venues:
                continue
            sport = venue["sport"]
            opponents = [p for p in players(demo_city, sport) if p != demo_id and p not in busy_players]
            if not opponents:
                continue
            opponent = opponents[0]
            levels = (skill[(demo_id, sport)], skill[(opponent, sport)])
            cur.execute(
                """INSERT INTO matches (venue_id, organizer_id, title, start_time, end_time,
                                         capacity, min_skill, max_skill, status)
                   VALUES (%s, %s, 'Demo - Match awaiting report', %s, %s, 2, %s, %s, 'completed')
                   RETURNING match_id""",
                (venue["id"], demo_id, start, end, min(levels), max(levels)))
            match_id = cur.fetchone()[0]
            cur.executemany(
                """INSERT INTO match_participants (match_id, user_id, side, status, joined_at)
                   VALUES (%s, %s, %s, 'joined', %s)""",
                [(match_id, demo_id, "home", start - timedelta(hours=1)),
                 (match_id, opponent, "away", start - timedelta(hours=1))])
            return
    raise RuntimeError("No available demo match within the 48-hour reporting window.")


def main():
    load_dotenv()
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")
    with psycopg.connect(url) as conn:  # one transaction: all rows or nothing
        seed(conn)
        cur = conn.execute(
            """SELECT 'users', COUNT(*) FROM users UNION ALL SELECT 'user_sport_profiles', COUNT(*) FROM user_sport_profiles
               UNION ALL SELECT 'password_reset_tokens', COUNT(*) FROM password_reset_tokens
               UNION ALL SELECT 'sports', COUNT(*) FROM sports UNION ALL SELECT 'venues', COUNT(*) FROM venues
               UNION ALL SELECT 'teams', COUNT(*) FROM teams UNION ALL SELECT 'team_members', COUNT(*) FROM team_members
               UNION ALL SELECT 'matches', COUNT(*) FROM matches
               UNION ALL SELECT 'match_participants', COUNT(*) FROM match_participants
               UNION ALL SELECT 'match_results', COUNT(*) FROM match_results
               UNION ALL SELECT 'team_requests', COUNT(*) FROM team_requests
               UNION ALL SELECT 'player_reviews', COUNT(*) FROM player_reviews
               UNION ALL SELECT 'messages', COUNT(*) FROM messages
               UNION ALL SELECT 'venue_booking_prices', COUNT(*) FROM venue_booking_prices
               UNION ALL SELECT 'message_reads', COUNT(*) FROM message_reads
               UNION ALL SELECT 'login_attempts', COUNT(*) FROM login_attempts""")
        for table, n in cur.fetchall():
            print(f"  {table:<22} {n:>6}")
    print(f"Sample data inserted. Every demo account's password is '{DEMO_PASSWORD}'.")


if __name__ == "__main__":
    main()
