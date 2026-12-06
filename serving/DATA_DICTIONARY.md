# Data dictionary: serving layer

Grain = what one row represents. "To date" columns use only games **before** the current game
(safe for prediction). "Game" and "final" columns use the current game or the whole season
(descriptive only, never for predicting).

## serving.player_game_features (materialized view): one row per player per game
Created by `serving_features.sql`. 41,485 rows (2025-26 and 2026-27 regular season, play-in and
playoffs, box scores through Nov 20, 2026). Refresh: `REFRESH MATERIALIZED VIEW serving.player_game_features;`

| Column | Meaning | Use |
|---|---|---|
| person_id, player_name, game_id, game_date, season, game_type | identity | all |
| team_id, opponent_team_id, is_home, is_win, is_starter | game context | all |
| is_guard, is_forward, is_center | position flags | Q1, Q3 |
| played, dnp_status, dnp_reason | did the player play, and if not why | all |
| minutes, points, rebounds, assists, steals, blocks, turnovers, threes_made, fg_*, ft_* | box score | all |
| fantasy_points | ESPN points scoring: PTS + 3PM + 2·FGM − FGA + FTM − FTA + REB + 2·AST + 4·STL + 4·BLK − 2·TOV; 0 if did not play | Q1, Q3 |
| fpts_season_avg_final, games_played_final | whole-season average and games played | Q1 (descriptive) |
| fpts_vs_season_avg | this game's fantasy points minus the player's season average (played games only) | **Q1 main measure** |
| games_played_to_date, played_in_last_3 | history before this game | Q3 eligibility |
| fpts_season_avg_to_date, fpts_last5_avg_to_date | fantasy-point averages before this game | **Q3 projections** |
| pts_season_avg_to_date, pts_last5_avg_to_date, minutes_last5_avg_to_date | points and minutes averages before this game | Q2, Q3 |
| rest_days, back_to_back | team's days off before this game (0 = back-to-back) | Q1, Q2 |
| opp_rest_days, opp_back_to_back | same for the opponent | Q1 |
| opp_def_rating_game, game_pace | opponent defensive rating and pace in this game | Q1 (descriptive) |
| opp_def_rating_to_date, opp_pace_to_date, opp_games_to_date | opponent's averages before this game | Q1, Q3 |
| league_def_rating_to_date, league_pace_to_date | league averages before this date | Q3 |
| matchup_factor | opp_def_rating_to_date ÷ league_def_rating_to_date (>1 = weaker defense) | Q3 |
| injury_status, injury_reason, injury_report_timestamp, has_injury_report | latest official report before tip-off (reports collected for Nov 16–22, 2026 only) | Q3 |

## serving.prop_line_features (view): one row per sportsbook points prop line
133,014 rows. Everything in Zipu's `serving.odds_points_evaluation`, plus:

| Column | Meaning |
|---|---|
| miss | actual points − line (positive = finished over) |
| abs_miss | size of the miss |
| line_bucket | <10, 10-14.5, 15-19.5, 20-24.5, 25+ |
| is_home, is_starter, position flags, minutes | from the box score |
| rest_days, back_to_back, opp_rest_days, opp_back_to_back | rest situation |
| opp_def_rating_to_date, opp_pace_to_date, matchup_factor | opponent strength before the game |
| pts_season_avg_to_date, pts_last5_avg_to_date, minutes_last5_avg_to_date | player's form before the game |
| line_vs_season_avg, line_vs_last5_avg | line minus the player's averages (does the line follow recent form?) |

Useful columns already in odds_points_evaluation: `bookmaker`, `line`, `over_odds`, `under_odds`,
`no_vig_over_prob`, `actual_points`, `points_outcome`, `injury_status_at_snapshot`,
`eligible_for_conservative_evaluation` (filter on this).

## Zipu's other serving views
| View | Grain |
|---|---|
| serving.player_game_context | player-game: box score + latest injury status before tip-off (base for player_game_features) |
| serving.odds_points_evaluation | prop line: line, odds, actual points, outcome |
| serving.odds_points_outcomes | every prop line, including unmatched |
| serving.odds_unresolved | prop lines that could not be matched to a player or game (1,919) |
| serving.injury_context, serving.injury_history | injury records with NBA IDs |
