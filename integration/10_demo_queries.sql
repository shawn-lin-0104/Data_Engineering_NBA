-- Run in pgAdmin Query Tool on the restored/integrated project database.
SET TIME ZONE 'America/New_York';

-- Expected: 41485, 138040, 133014, 3724 respectively.
SELECT 'player_game_context' AS dataset,COUNT(*) AS rows FROM serving.player_game_context
UNION ALL SELECT 'odds_points_outcomes',COUNT(*) FROM serving.odds_points_outcomes
UNION ALL SELECT 'odds_points_evaluation',COUNT(*) FROM serving.odds_points_evaluation
UNION ALL SELECT 'injury_history',COUNT(*) FROM serving.injury_history;

-- Expected: 154 rows with all three sources; 0 future injury leaks.
SELECT COUNT(*) FILTER(WHERE eligible_for_conservative_evaluation AND has_injury_report_at_snapshot) AS three_source_evaluation_rows,
 COUNT(*) FILTER(WHERE has_injury_report_at_snapshot AND injury_report_timestamp>snapshot_time) AS future_injury_leaks
FROM serving.odds_points_outcomes;

-- Display sample joined results, including each bookmaker's line.
SELECT player_name,game_date,bookmaker,line,actual_points,
 injury_status_at_snapshot,snapshot_time,injury_report_timestamp
FROM serving.odds_points_evaluation
WHERE has_injury_report_at_snapshot
ORDER BY game_date DESC,player_name,bookmaker LIMIT 20;
