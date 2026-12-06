# NBA Project — Integration Handoff

Database: `nba_project_zipu`  
Integration owner: Zipu Wang  
Verified from the committed step 08 and step 09 execution reports, November 23, 2026.

## Completed work

The Kaggle NBA data, official injury-report exports, and sportsbook CSV exports are loaded into one PostgreSQL database. Cross-provider game and player mappings are stored in `integration`; analysis-ready views are in `serving`. Existing `raw` and `clean` source tables are retained.

Game mappings use the game date and both home and away team IDs. Player mappings use unique same-game roster matches, explicit nickname equivalences, and separately labelled unique-name fallbacks. Ambiguous identities remain unresolved. The mappings preserve their methods and missing-record statuses.

Earlier injury-report snapshots were reconstructed from the original extracted injury CSV. PDF grouping context was filled only within an individual source report. The history preserves source URLs, report timestamps, source row keys, and reason-continuation lineage. Injury information is joined to a prop only if it was published no later than that prop's snapshot and before the applicable listed game start times.

## Final datasets

| Dataset | Grain / purpose | Rows |
|---|---|---:|
| `clean.games` | Completed NBA game records in the selected seasons and game types | 1,556 |
| `clean.player_games` | One player per NBA game, including flagged non-playing records | 41,485 |
| `clean.injury_reports` | Teammate's original cleaned injury export | 547 |
| `clean.odds_games` | One sportsbook-provider event | 1,480 |
| `clean.odds_prop_lines` | One provider event/player/bookmaker/market line | 138,040 |
| `serving.player_game_context` | Player-game facts with available pregame injury context | 41,485 |
| `serving.injury_context` | Original cleaned injury records plus NBA mappings | 547 |
| `serving.injury_history` | Reconstructed player-report snapshots, including historical statuses | 3,724 |
| `serving.odds_points_outcomes` | Every source prop, mappings, available outcome and as-of injury data | 138,040 |
| `serving.odds_points_evaluation` | Conservative points-comparison subset | 133,014 |

Of all props, **255** have an injury report available by their snapshot. **154** records in the conservative evaluation subset combine all three sources. No attached injury report was later than the relevant odds snapshot in the step 09 check.

These are **prop/bookmaker records**, not counts of independent games or players. Multiple bookmakers may quote the same player in the same game.

## Coverage and limits

- Actual NBA outcomes: **2025-10-21 through 2026-11-20**.
- Odds events: **2025-10-21 through 2026-11-22**.
- Reconstructed injury-history game dates: **2026-11-16 through 2026-11-23**. Report timestamps are separate from game dates.
- The delivered odds export contains **points only**. Rebounds and assists are available in NBA box scores, but corresponding prop markets are not in this export.
- NBA game mappings: **1,465** odds events have box scores, **13** match the schedule without box scores yet, and **2** remain unmatched.
- Three prop records remain without a unique player identity. The original cleaned injury export has four unresolved Richie Saunders records; the broader history has 27 unresolved player-report records.
- **1,662** prop records have different start times in the prop and event exports. Both values remain available. The conservative evaluation subset excludes this timing-conflict group.
- The full odds export has **321** one-sided lines. The conservative evaluation subset requires two-sided lines and also excludes unavailable outcomes and flagged stale/odd-vig rows.
- A missing injury value means no matching report was available at that cutoff. It does **not** mean the player was healthy or officially Available.
- Non-playing records are flagged and are not treated as zero-point performances for points evaluation.
- Injury history retains 1,035 snapshots at or after a known start time for provenance. Such records are not eligible for the pregame as-of joins. Another 262 history records lack an independently supplied injury-export start time; the odds join still requires publication by the snapshot and before both odds-listed start times.
- The source `quality_log.csv` describes a broader run with 239,776 cleaned lines. The delivered season-specific export actually contains **138,040** rows, matching the sum of the delivered event-level `n_prop_lines`.

## Quick queries in pgAdmin Query Tool

Select `nba_project_zipu`, open Query Tool, and run ordinary SQL below. No PSQL Tool is required for these queries.

### Show examples that combine all three sources

```sql
SELECT player_name, game_date, bookmaker, line, actual_points,
       injury_status_at_snapshot, snapshot_time, injury_report_timestamp,
       points_outcome
FROM serving.odds_points_evaluation
WHERE has_injury_report_at_snapshot
ORDER BY game_date DESC, player_name, bookmaker
LIMIT 20;
```

### Count the two-source and three-source evaluation subsets

```sql
SELECT COUNT(*) AS evaluation_prop_rows,
       COUNT(*) FILTER (WHERE has_injury_report_at_snapshot)
           AS evaluation_rows_with_all_three_sources
FROM serving.odds_points_evaluation;
```

Expected from step 09: **133,014** and **154**.

### Inspect retained unresolved records

```sql
SELECT player_name, game_date, home_team, away_team,
       nba_game_id, nba_person_id, player_match_method, points_outcome
FROM serving.odds_unresolved
ORDER BY game_date DESC, player_name
LIMIT 30;
```

### Verify that joined injury information is never newer than the snapshot

```sql
SELECT COUNT(*) AS future_injury_leaks
FROM serving.odds_points_outcomes
WHERE has_injury_report_at_snapshot
  AND injury_report_timestamp > snapshot_time;
```

Expected from step 09: **0**.

## Example verified in the supplied results

For Alperen Sengun on November 20, 2026, the FanDuel record has a **19.5-point line** and **28 actual points**. The linked injury status is **Questionable**, published at **7:45 p.m. Eastern**, before the **9:05:36 p.m. Eastern** odds snapshot. This illustrates joining the official report, market line, and actual performance; it is not evidence of model profitability or predictive improvement.

## Reproduction order

1. `01_load_raw.py`: load Kaggle CSVs.
2. `02_quality_checks.sql`: inspect original data.
3. `03_clean.sql`: create the Kaggle clean layer.
4. `04_show_results.sql`: demonstrate the Kaggle clean results.
5. `05_import_injuries.sql`: import the original extracted/raw and cleaned injury CSVs.
6. `06_import_odds.py`: import the delivered odds CSVs and source quality log.
7. `07_check_integration.sql`: temporary diagnostics; ends in rollback intentionally.
8. `08_build_integration.sql`: persist mappings and serving views; commits.
9. `09_restore_injury_history.py`: restore historical injury snapshots and update the serving views; commits.

`03_clean.sql` rebuilds the entire `clean` schema, so run it before the injury and odds imports. If step 08 is rerun, rerun step 09 afterward to restore the history-based as-of view definitions.

## Source provenance and sharing

The `raw.odds_*_csv` tables retain the CSV exports received from Jack, not the full original API responses. The injury raw CSV is extracted PDF content. Original API JSON and official PDF retention locations should be documented by the source owners separately; these imports do not establish those archive locations.

Sharing the same database **name** on another server does not share this database. Teammates need access to the actual server/database or a portable PostgreSQL backup. Do not include passwords in handoff notes or screenshots.

The integration is complete for the delivered inputs and checked serving datasets. Forecasting models, comparative performance claims, and the full final-project analyses have not been completed by these integration steps.
