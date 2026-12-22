-- Q-04: Match finder
-- Owner: Ege Kucuk
-- Requirements: FR-11, NFR-07
-- Find open matches in the user's city with free spots and a matching skill level.
-- Parameters: %(user_id)s and %(sport)s (empty string shows all eligible sports).

SELECT m.match_id,
       m.title,
       v.name AS venue_name,
       v.city,
       s.name AS sport_name,
       m.start_time,
       m.end_time,
       m.capacity,
       COUNT(mp.user_id) AS participant_count,
       m.capacity - COUNT(mp.user_id) AS free_spots
FROM matches m
JOIN venues v ON v.venue_id = m.venue_id
JOIN sports s ON s.sport_id = v.sport_id
JOIN users u ON u.user_id = %(user_id)s
JOIN users org ON org.user_id = m.organizer_id AND org.is_active  -- nobody can join a suspended organizer's match
JOIN user_sport_profiles usp ON usp.user_id = u.user_id
                            AND usp.sport_id = v.sport_id
LEFT JOIN match_participants mp ON mp.match_id = m.match_id
WHERE m.status = 'open'
  AND m.start_time > CURRENT_TIMESTAMP
  AND v.city = u.city
  AND (%(sport)s = '' OR s.name = %(sport)s)
  AND usp.skill_level BETWEEN m.min_skill AND m.max_skill
  AND NOT EXISTS (
      SELECT 1 FROM match_participants mine
      WHERE mine.match_id = m.match_id AND mine.user_id = u.user_id
  )
  AND NOT EXISTS (
      SELECT 1 FROM match_participants booked
      JOIN matches other ON other.match_id = booked.match_id
      WHERE booked.user_id = u.user_id AND other.status <> 'cancelled'
        AND other.start_time < m.end_time AND other.end_time > m.start_time
  )
  AND (
      (m.home_team_id IS NULL AND m.away_team_id IS NULL)
      OR (m.home_team_id IS NOT NULL AND m.away_team_id IS NOT NULL AND EXISTS (
          SELECT 1 FROM team_members tm
          WHERE tm.user_id = u.user_id
            AND tm.team_id IN (m.home_team_id, m.away_team_id)
            -- the last free place is kept for the side that is still empty
            AND ((SELECT COUNT(*) FROM match_participants p WHERE p.match_id = m.match_id) < m.capacity - 1
                 OR EXISTS (SELECT 1 FROM match_participants p
                            WHERE p.match_id = m.match_id
                              AND p.side <> CASE WHEN tm.team_id = m.home_team_id THEN 'home' ELSE 'away' END))
      ))
  )
GROUP BY m.match_id, v.venue_id, v.name, v.city, s.sport_id, s.name
HAVING COUNT(mp.user_id) < m.capacity
ORDER BY m.start_time, free_spots DESC, m.match_id;
