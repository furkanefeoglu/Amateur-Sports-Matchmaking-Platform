-- Q-02: Venue popularity (Nurhan Aliyev).
-- Ended bookings excluding cancelled/pending, consistent with the application's
-- display of ended open/full matches as completed. Revenue is an estimate, not payments.
WITH venue_statistics AS (
    SELECT v.venue_id, v.sport_id, v.name AS venue_name, v.city,
           COUNT(m.match_id) AS completed_matches,
           COALESCE(SUM(EXTRACT(EPOCH FROM (m.end_time - m.start_time)) / 3600.0), 0) AS hours_booked,
           COALESCE(SUM(EXTRACT(EPOCH FROM (m.end_time - m.start_time)) / 3600.0 * COALESCE(bp.booked_hourly_price, v.hourly_price)), 0) AS estimated_revenue,
           COUNT(m.match_id) FILTER (WHERE bp.booked_price_is_estimated OR bp.match_id IS NULL) AS legacy_estimated_matches
    FROM venues v
    LEFT JOIN matches m ON m.venue_id = v.venue_id
        AND m.end_time <= CURRENT_TIMESTAMP AND m.status NOT IN ('pending', 'cancelled')
    LEFT JOIN venue_booking_prices bp ON bp.match_id = m.match_id
    GROUP BY v.venue_id, v.sport_id, v.name, v.city
)
SELECT vs.venue_id, vs.venue_name, s.name AS sport_name, vs.city,
       vs.completed_matches, ROUND(vs.hours_booked, 2) AS hours_booked,
       ROUND(vs.estimated_revenue, 2) AS estimated_revenue, vs.legacy_estimated_matches,
       RANK() OVER (PARTITION BY vs.sport_id ORDER BY vs.completed_matches DESC) AS rank_within_sport
FROM venue_statistics vs JOIN sports s ON s.sport_id = vs.sport_id
ORDER BY vs.sport_id, rank_within_sport, vs.venue_id;
