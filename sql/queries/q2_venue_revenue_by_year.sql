-- Q-02 extension: annual revenue, including zero-booking venues and years.
-- Assign the whole booking to the calendar year of its start_time.
WITH eligible_matches AS (
    SELECT * FROM matches WHERE end_time <= CURRENT_TIMESTAMP AND status NOT IN ('pending', 'cancelled')
), years AS (
    SELECT generate_series(LEAST(EXTRACT(YEAR FROM CURRENT_DATE)::int - 1,
          COALESCE(MIN(EXTRACT(YEAR FROM start_time)::int), EXTRACT(YEAR FROM CURRENT_DATE)::int)),
          EXTRACT(YEAR FROM CURRENT_DATE)::int) AS revenue_year FROM eligible_matches
), annual AS (
    SELECT v.venue_id, y.revenue_year, v.name AS venue_name, s.name AS sport_name,
           COUNT(m.match_id) AS completed_matches,
           ROUND(COALESCE(SUM(EXTRACT(EPOCH FROM (m.end_time - m.start_time)) / 3600.0 * COALESCE(bp.booked_hourly_price, v.hourly_price)), 0), 2) AS estimated_revenue,
           COUNT(m.match_id) FILTER (WHERE bp.booked_price_is_estimated OR bp.match_id IS NULL) AS legacy_estimated_matches
    FROM venues v JOIN sports s USING (sport_id) CROSS JOIN years y
    LEFT JOIN eligible_matches m ON m.venue_id = v.venue_id
        AND m.start_time >= make_date(y.revenue_year, 1, 1)
        AND m.start_time < make_date(y.revenue_year + 1, 1, 1)
    LEFT JOIN venue_booking_prices bp ON bp.match_id = m.match_id
    GROUP BY v.venue_id, y.revenue_year, v.name, s.name
)
SELECT *, LAG(estimated_revenue) OVER (PARTITION BY venue_id ORDER BY revenue_year) AS previous_year_revenue
FROM annual ORDER BY revenue_year DESC, sport_name, venue_name, venue_id;
