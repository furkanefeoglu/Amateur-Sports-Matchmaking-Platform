-- CRUD operations for sports, venues and messages
-- Owner: Nurhan Aliyev
-- Requirements: FR-04, FR-05, FR-06, FR-17, FR-21
-- Run the whole file on the seeded PostgreSQL database (requires one team).
-- Negative IDs identify demo rows without advancing the SERIAL sequences.

BEGIN;

-- SPORTS: an admin creates a sport, views it, and edits its usual side size.
INSERT INTO sports (sport_id, name, players_per_side, is_team_sport)
VALUES (-101, 'Demo Indoor Football', 5, TRUE);

SELECT sport_id, name, players_per_side, is_team_sport
FROM sports
WHERE sport_id = -101;

UPDATE sports
SET players_per_side = 6
WHERE sport_id = -101
RETURNING sport_id, name, players_per_side;

-- VENUES: an admin adds a court for the new sport.
INSERT INTO venues (venue_id, sport_id, name, address, city, district, hourly_price, is_indoor)
VALUES (-101, -101, 'Demo Campus Court', '12 Campus Road', 'İstanbul', 'Sarıyer', 450.00, TRUE);

-- A player searches for venues by city and sport.
SELECT v.venue_id, v.name, s.name AS sport_name, v.district, v.hourly_price
FROM venues v
JOIN sports s ON s.sport_id = v.sport_id
WHERE v.city = 'İstanbul' AND s.sport_id = -101
ORDER BY v.name, v.venue_id
LIMIT 20;

UPDATE venues
SET hourly_price = 500.00
WHERE venue_id = -101
RETURNING venue_id, name, hourly_price;

-- MESSAGES: the captain of the first seeded team posts to their own team board.
INSERT INTO messages (message_id, sender_id, team_id, body)
VALUES (-101,
        (SELECT captain_id FROM teams ORDER BY team_id LIMIT 1),
        (SELECT team_id FROM teams ORDER BY team_id LIMIT 1),
        'Practice starts at 18:00. Please bring your team shirt.');

SELECT message_id, sender_id, body, sent_at
FROM messages
WHERE team_id = (SELECT team_id FROM teams ORDER BY team_id LIMIT 1)
  AND NOT is_hidden
ORDER BY sent_at DESC, message_id DESC
LIMIT 20;

-- An admin moderates a post by hiding it from the team board.
UPDATE messages
SET is_hidden = TRUE
WHERE message_id = -101
RETURNING message_id, is_hidden;

-- Physical DELETE for the SQL demonstration only. The app uses moderation.
DELETE FROM messages WHERE message_id = -101 RETURNING message_id;

-- An admin can remove an unused venue, then the sport it referenced.
DELETE FROM venues WHERE venue_id = -101 RETURNING venue_id;
DELETE FROM sports WHERE sport_id = -101 RETURNING sport_id;

ROLLBACK;
