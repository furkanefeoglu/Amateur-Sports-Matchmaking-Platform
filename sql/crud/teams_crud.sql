-- CRUD examples for: teams, team_members
-- Owner: Abdullah Eren Erentürk
-- Requirements: FR-07, FR-08, FR-09, FR-19, FR-20, NFR-03
-- Run safely without persisting changes using BEGIN ... ROLLBACK.

BEGIN;

-- 1. CREATE (INSERT): Create a team and add its captain as the first member (FR-07)
WITH ins_team AS (
    INSERT INTO teams (sport_id, captain_id, name, city, description)
    SELECT s.sport_id, u.user_id, 'İTÜ Hornets', 'İstanbul', 'Hafta sonu halı saha takımı'
    FROM sports s
    CROSS JOIN LATERAL (
        SELECT user_id FROM users ORDER BY user_id LIMIT 1
    ) u
    WHERE s.name = 'Football'
    RETURNING team_id, captain_id
)
INSERT INTO team_members (team_id, user_id, position)
SELECT team_id, captain_id, 'midfielder'
FROM ins_team;

-- Add a second member to the newly created team (if a second user exists)
INSERT INTO team_members (team_id, user_id, position)
SELECT t.team_id, u.user_id, 'forward'
FROM teams t
CROSS JOIN LATERAL (
    SELECT user_id FROM users WHERE user_id <> t.captain_id ORDER BY user_id LIMIT 1
) u
WHERE t.name = 'İTÜ Hornets'
ON CONFLICT (team_id, user_id) DO NOTHING;

-- 2. READ (SELECT): Browse teams in İstanbul with member counts and list members of İTÜ Hornets (FR-08, FR-09)
SELECT t.team_id,
       t.name,
       t.city,
       s.name AS sport_name,
       u.username AS captain_username,
       COUNT(tm.user_id) AS member_count
FROM teams t
JOIN sports s ON s.sport_id = t.sport_id
JOIN users u ON u.user_id = t.captain_id
LEFT JOIN team_members tm ON tm.team_id = t.team_id
WHERE LOWER(t.city) = LOWER('İstanbul')
GROUP BY t.team_id, t.name, t.city, s.name, u.username
ORDER BY t.name
LIMIT 20 OFFSET 0;

SELECT tm.user_id,
       u.username,
       u.full_name,
       tm.position,
       tm.joined_at
FROM team_members tm
JOIN users u ON u.user_id = tm.user_id
JOIN teams t ON t.team_id = tm.team_id
WHERE t.name = 'İTÜ Hornets'
ORDER BY tm.joined_at;

-- 3. UPDATE: Update team details and a non-captain member's position (FR-08, FR-19)
UPDATE teams t
SET name = 'İTÜ Hornets SK',
    city = 'İstanbul',
    description = 'Güncellenmiş takım açıklaması'
FROM sports s
WHERE t.sport_id = s.sport_id
  AND s.name = 'Football'
  AND t.name = 'İTÜ Hornets';

UPDATE team_members tm
SET position = 'defender'
FROM teams t
WHERE tm.team_id = t.team_id
  AND t.name = 'İTÜ Hornets SK'
  AND tm.user_id <> t.captain_id;

-- 4. DELETE: Remove a non-captain member from the team (FR-08)
-- Note: Deleting a team while its captain is still in team_members is blocked
-- by fk_teams_captain_is_member (ON DELETE RESTRICT).
DELETE FROM team_members tm
USING teams t
WHERE tm.team_id = t.team_id
  AND t.name = 'İTÜ Hornets SK'
  AND tm.user_id <> t.captain_id;

ROLLBACK;