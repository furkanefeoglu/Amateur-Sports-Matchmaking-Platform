-- CRUD operations for users, user_sport_profiles and password_reset_tokens
-- Owner: Furkan Efeoğlu
-- Requirements: FR-01, FR-02, FR-03, FR-16
--
-- In the Flask app the values are passed as %s parameters through psycopg
-- (see app/routes/users.py). The literal values below let the file be run
-- directly in psql or pgAdmin for testing:  psql -d sports_matchmaking -f sql/crud/users_crud.sql
-- Everything runs inside one transaction that is rolled back at the end,
-- so running the file does not change the sample data.

BEGIN;

-- CREATE: register a new user (only a password hash is stored)
INSERT INTO users (username, email, password_hash, full_name, city, birth_date)
VALUES ('demo.player', 'demo.player@example.com', 'scrypt:32768:8:1$example$hash', 'Demo Player', 'İstanbul', '2003-05-14')
RETURNING user_id, username, created_at;

-- CREATE: add a sport profile (the composite primary key blocks a second profile for the same sport)
INSERT INTO user_sport_profiles (user_id, sport_id, skill_level, preferred_position)
SELECT user_id, (SELECT sport_id FROM sports WHERE name = 'Football'), 3, 'midfielder'
FROM users WHERE username = 'demo.player';

-- READ: profile page (user and all sport profiles)
SELECT u.username, u.full_name, u.city, s.name AS sport, p.skill_level, p.preferred_position
FROM users u
LEFT JOIN user_sport_profiles p ON p.user_id = u.user_id
LEFT JOIN sports s ON s.sport_id = p.sport_id
WHERE u.username = 'demo.player';

-- READ: player list with search, city filter and paging (20 per page)
SELECT u.user_id, u.username, u.full_name, u.city, COUNT(p.sport_id) AS sport_count
FROM users u
LEFT JOIN user_sport_profiles p ON p.user_id = u.user_id
WHERE (u.username ILIKE '%kaya%' OR u.full_name ILIKE '%kaya%')
  AND u.city = 'İstanbul'
GROUP BY u.user_id
ORDER BY u.username
LIMIT 20 OFFSET 0;

-- UPDATE: edit profile
UPDATE users SET full_name = 'Demo Player Updated', city = 'Ankara', bio = 'Weekend footballer'
WHERE username = 'demo.player'
RETURNING user_id, full_name, city, bio;

-- UPDATE: change skill level / position
UPDATE user_sport_profiles
SET skill_level = 4, preferred_position = 'forward', updated_at = CURRENT_TIMESTAMP
WHERE user_id = (SELECT user_id FROM users WHERE username = 'demo.player')
  AND sport_id = (SELECT sport_id FROM sports WHERE name = 'Football');

-- UPSERT: failed login for one account and IP address (NFR-06; audit O-2).
-- The 5th failure within 15 minutes locks only this account + IP pair for 15 minutes.
INSERT INTO login_attempts AS a (account_key, ip_address, failed_count, last_failed_at)
SELECT 'user:' || user_id, '203.0.113.7', 1, LOCALTIMESTAMP FROM users WHERE username = 'demo.player'
ON CONFLICT (account_key, ip_address) DO UPDATE
SET failed_count = CASE WHEN a.last_failed_at < LOCALTIMESTAMP - INTERVAL '15 minutes' THEN 1
                        WHEN a.failed_count + 1 >= 5 THEN 0
                        ELSE a.failed_count + 1 END,
    locked_until = CASE WHEN a.last_failed_at >= LOCALTIMESTAMP - INTERVAL '15 minutes' AND a.failed_count + 1 >= 5
                        THEN LOCALTIMESTAMP + INTERVAL '15 minutes' ELSE a.locked_until END,
    last_failed_at = LOCALTIMESTAMP
RETURNING failed_count, locked_until;

-- DELETE: successful login clears the counter for this account + IP pair
DELETE FROM login_attempts
WHERE account_key = (SELECT 'user:' || user_id FROM users WHERE username = 'demo.player')
  AND ip_address = '203.0.113.7';

-- UPDATE: password change or reset ends all old sessions (audit O-3)
UPDATE users SET session_version = session_version + 1 WHERE username = 'demo.player'
RETURNING session_version;

-- UPDATE: admin suspends a user (FR-16)
UPDATE users SET is_active = FALSE WHERE username = 'demo.player';

-- CREATE + UPDATE: password reset token, valid for 30 minutes and usable once
INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
SELECT user_id, 'sha256-of-demo-token', NOW() + INTERVAL '30 minutes' FROM users WHERE username = 'demo.player';

UPDATE password_reset_tokens SET used_at = NOW()
WHERE token_hash = 'sha256-of-demo-token' AND used_at IS NULL AND expires_at > NOW()
RETURNING token_id, used_at;

-- DELETE: remove a sport from the profile
DELETE FROM user_sport_profiles
WHERE user_id = (SELECT user_id FROM users WHERE username = 'demo.player')
  AND sport_id = (SELECT sport_id FROM sports WHERE name = 'Football');

-- DELETE: delete the account (profiles and tokens are removed by ON DELETE CASCADE)
DELETE FROM users WHERE username = 'demo.player' RETURNING user_id;

ROLLBACK;
