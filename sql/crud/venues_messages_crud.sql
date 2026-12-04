-- CRUD operations for sports, venues and messages
-- Owner: Nurhan Aliyev
-- Requirements: FR-04, FR-05, FR-06, FR-17, FR-21
-- Run the whole file on the seeded PostgreSQL database (requires one team).
-- SERIAL generates each primary key. currval reads the last ID generated
-- by this session for the named sequence. ROLLBACK undoes rows, but IDs are consumed.

BEGIN;

-- SPORTS: an admin creates a sport, views it, and edits its usual side size.
INSERT INTO sports (name, players_per_side, is_team_sport)
VALUES ('Demo Indoor Football', 5, TRUE)
RETURNING sport_id;

SELECT sport_id, name, players_per_side, is_team_sport
FROM sports
WHERE sport_id = currval('sports_sport_id_seq');

UPDATE sports
SET players_per_side = 6
WHERE sport_id = currval('sports_sport_id_seq')
RETURNING sport_id, name, players_per_side;

-- VENUES: an admin adds a court for the new sport.
INSERT INTO venues (sport_id, name, address, city, district, hourly_price, is_indoor)
VALUES (currval('sports_sport_id_seq'), 'Demo Campus Court', '12 Campus Road', 'İstanbul', 'Sarıyer', 450.00, TRUE)
RETURNING venue_id, sport_id;

-- A player searches for venues by city and sport.
SELECT v.venue_id, v.name, s.name AS sport_name, v.district, v.hourly_price
FROM venues v
JOIN sports s ON s.sport_id = v.sport_id
WHERE v.city = 'İstanbul' AND s.sport_id = currval('sports_sport_id_seq')
ORDER BY v.name, v.venue_id
LIMIT 20;

UPDATE venues
SET hourly_price = 500.00
WHERE venue_id = currval('venues_venue_id_seq')
RETURNING venue_id, name, hourly_price;

-- MESSAGES: the captain of the first seeded team posts to their own team board.
INSERT INTO messages (sender_id, team_id, body)
VALUES ((SELECT captain_id FROM teams ORDER BY team_id LIMIT 1),
        (SELECT team_id FROM teams ORDER BY team_id LIMIT 1),
        'Practice starts at 18:00. Please bring your team shirt.')
RETURNING message_id;

SELECT message_id, sender_id, body, sent_at
FROM messages
WHERE team_id = (SELECT team_id FROM teams ORDER BY team_id LIMIT 1)
  AND NOT is_hidden
ORDER BY sent_at DESC, message_id DESC
LIMIT 20;

-- An admin moderates a post by hiding it from the team board.
UPDATE messages
SET is_hidden = TRUE
WHERE message_id = currval('messages_message_id_seq')
RETURNING message_id, is_hidden;

-- Physical DELETE for the SQL demonstration only. The app uses moderation.
DELETE FROM messages WHERE message_id = currval('messages_message_id_seq') RETURNING message_id;

-- An admin can remove an unused venue, then the sport it referenced.
DELETE FROM venues WHERE venue_id = currval('venues_venue_id_seq') RETURNING venue_id;
DELETE FROM sports WHERE sport_id = currval('sports_sport_id_seq') RETURNING sport_id;

ROLLBACK;
