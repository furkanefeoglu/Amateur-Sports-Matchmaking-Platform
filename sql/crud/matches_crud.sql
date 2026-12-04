-- CRUD operations for matches, match_participants and match_results
-- Owner: Ege Kucuk
-- Requirements: FR-10, FR-11, FR-12
-- Run on the seeded database in pgAdmin or psql.
-- Demo data is rolled back at the end.

BEGIN;

-- Setup: two demo players and their football profiles
INSERT INTO users (username, email, password_hash, full_name, city)
VALUES ('demo.match.host', 'demo.match.host@example.com', 'scrypt:32768:8:1$example$hash', 'Demo Host', 'İstanbul'),
       ('demo.match.player', 'demo.match.player@example.com', 'scrypt:32768:8:1$example$hash', 'Demo Player', 'İstanbul');

INSERT INTO user_sport_profiles (user_id, sport_id, skill_level)
SELECT user_id, (SELECT sport_id FROM sports WHERE name = 'Football'), 3
FROM users WHERE username IN ('demo.match.host', 'demo.match.player');

-- Setup: a demo venue avoids overlapping bookings
INSERT INTO venues (sport_id, name, address, city, district, hourly_price)
VALUES ((SELECT sport_id FROM sports WHERE name = 'Football'),
        'CRUD Match Demo Venue', 'Demo Address', 'İstanbul', 'Maslak', 500);

-- CREATE: organize an upcoming match
INSERT INTO matches (venue_id, organizer_id, title, start_time, end_time, capacity, min_skill, max_skill)
VALUES ((SELECT venue_id FROM venues WHERE name = 'CRUD Match Demo Venue'),
        (SELECT user_id FROM users WHERE username = 'demo.match.host'),
        'CRUD Demo Upcoming Match', NOW() + INTERVAL '1 day',
        NOW() + INTERVAL '25 hours', 14, 1, 5)
RETURNING match_id, title, status;

-- CREATE: the organizer and another player join the match
INSERT INTO match_participants (match_id, user_id, side)
SELECT (SELECT match_id FROM matches WHERE title = 'CRUD Demo Upcoming Match'),
       user_id, CASE WHEN username = 'demo.match.host' THEN 'home' ELSE 'away' END
FROM users WHERE username IN ('demo.match.host', 'demo.match.player')
RETURNING match_id, user_id, side, status;

-- READ: match details and participants
SELECT m.title, m.capacity, m.status, u.username, p.side
FROM matches m
JOIN match_participants p ON p.match_id = m.match_id
JOIN users u ON u.user_id = p.user_id
WHERE m.title = 'CRUD Demo Upcoming Match';

-- UPDATE: change the capacity
UPDATE matches SET capacity = 16
WHERE title = 'CRUD Demo Upcoming Match'
RETURNING match_id, title, capacity;

-- DELETE: the regular player leaves before the match starts
DELETE FROM match_participants
WHERE match_id = (SELECT match_id FROM matches WHERE title = 'CRUD Demo Upcoming Match')
  AND user_id = (SELECT user_id FROM users WHERE username = 'demo.match.player')
RETURNING match_id, user_id;

-- UPDATE: cancel the match instead of deleting its history
UPDATE matches SET status = 'cancelled'
WHERE title = 'CRUD Demo Upcoming Match'
RETURNING match_id, status;

-- Setup: a completed match for the result and attendance demo
INSERT INTO matches (venue_id, organizer_id, title, start_time, end_time, capacity, min_skill, max_skill, status)
VALUES ((SELECT venue_id FROM venues WHERE name = 'CRUD Match Demo Venue'),
        (SELECT user_id FROM users WHERE username = 'demo.match.host'),
        'CRUD Demo Completed Match', NOW() - INTERVAL '3 hours',
        NOW() - INTERVAL '2 hours', 14, 1, 5, 'completed');

INSERT INTO match_participants (match_id, user_id, side, joined_at)
SELECT (SELECT match_id FROM matches WHERE title = 'CRUD Demo Completed Match'),
       user_id, CASE WHEN username = 'demo.match.host' THEN 'home' ELSE 'away' END,
       NOW() - INTERVAL '4 hours'
FROM users WHERE username IN ('demo.match.host', 'demo.match.player');

-- UPDATE: record attendance
UPDATE match_participants SET status = 'attended'
WHERE match_id = (SELECT match_id FROM matches WHERE title = 'CRUD Demo Completed Match')
RETURNING match_id, user_id, status;

-- CREATE: record the score of the completed match
INSERT INTO match_results (match_id, home_score, away_score, recorded_by)
SELECT match_id, 3, 2, organizer_id FROM matches
WHERE title = 'CRUD Demo Completed Match' AND status = 'completed'
  AND NOW() BETWEEN end_time AND end_time + INTERVAL '48 hours'
RETURNING *;

-- UPDATE: correct the score within 48 hours
UPDATE match_results SET home_score = 4, updated_at = CURRENT_TIMESTAMP
WHERE match_id = (SELECT match_id FROM matches WHERE title = 'CRUD Demo Completed Match'
                  AND NOW() BETWEEN end_time AND end_time + INTERVAL '48 hours')
RETURNING *;

-- READ: match history and final score
SELECT m.title, r.home_score, r.away_score
FROM matches m JOIN match_results r ON r.match_id = m.match_id
WHERE m.title = 'CRUD Demo Completed Match';

-- Matches and results are kept as history, not directly deleted.
-- This is a CRUD demo, not the full join logic (capacity checks and row locking).
ROLLBACK;
