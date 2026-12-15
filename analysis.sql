-- Run in the monetization PostgreSQL database.
-- Always aggregate additive metrics before dividing; do not average daily eCPMs.
SELECT device, format, ad_unit,
       SUM(requests) AS requests,
       SUM(impressions)::numeric / NULLIF(SUM(requests),0) AS fill_rate,
       1000 * SUM(revenue) / NULLIF(SUM(impressions),0) AS ecpm,
       SUM(timeouts) AS timeouts
FROM daily_metrics
WHERE dataset = 'demo-v1'
GROUP BY device, format, ad_unit
ORDER BY requests DESC;

SELECT day, SUM(requests-impressions) AS unfilled,
       SUM(timeouts) AS timeouts, SUM(no_bids) AS no_bids,
       SUM(below_floor) AS below_floor
FROM daily_metrics WHERE dataset = 'demo-v1'
GROUP BY day ORDER BY day;

-- Count conservation should return zero failing groups.
SELECT COUNT(*) AS invalid_groups FROM daily_metrics
WHERE requests <> impressions + timeouts + no_bids + below_floor;
