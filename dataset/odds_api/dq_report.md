# Odds API data quality report

Run `2a4db6011f9a` at 2026-11-23T18:45:30. Result: **PASSED**

## Row funnel

| Stage | Rows |
|---|---:|
| Raw outcome rows (raw_odds.prop_outcomes) | 780,991 |
| Excluded rows (clean.prop_outcome_excluded) | 690 |
| Usable outcome rows | 780,301 |
| Over/Under pairs incl. alternate lines | 390,355 |
| Final prop lines (clean.prop_line) | 239,776 |
| Games (clean.odds_game) | 2,711 |
| Games with props | 2,705 |

## Critical checks (fail the run above tolerance)

| ID | Issue | Rows | % | Status | Action | Example |
|---|---|---:|---:|---|---|---|
| K0 | Raw outcome table is empty | 0 | 0.0 (tol 0%) | PASS | Stop: nothing was ingested; check ingest_odds.py output. |  |
| K1 | HTTP 200 response without a 'data' object (API response format changed) | 0 | 0.0 (tol 0%) | PASS | Stop: parsing assumptions no longer hold; inspect the raw document. |  |
| K2 | Rows with missing_key_field | 0 | 0.0 (tol 0.5%) | PASS | Up to 0.5% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K3 | Rows with event_id_mismatch | 0 | 0.0 (tol 0.5%) | PASS | Up to 0.5% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K4 | Rows with unparseable_price | 0 | 0.0 (tol 1.0%) | PASS | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K5 | Rows with invalid_price | 0 | 0.0 (tol 1.0%) | PASS | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K6 | Rows with bad_timestamp | 0 | 0.0 (tol 1.0%) | PASS | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K7 | Rows with snapshot_after_tipoff | 268 | 0.034 (tol 2.0%) | HANDLED | Up to 2.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. | Aaron Nesmith / player_points / price=1.77 / point=15.5 |
| K10 | Prop lines whose game is missing from clean.odds_game (orphans) | 0 | 0.0 (tol 0%) | PASS | Stop: join integrity broken. |  |

## Recoverable issues (handled by rule)

| ID | Issue | Rows | % | Status | Action | Example |
|---|---|---:|---:|---|---|---|
| R1 | Odds API calls that failed (non-200) | 6 | 0.221 | HANDLED | Kept in raw and odds_ingest_errors; ingest retries 429/5xx automatically and non-200s on re-run, except 404s (see R25). | 5e417ce3e427637eb5d0697aa947613d_2025-01-11T19:10:00Z -> HTTP 404 |
| R2 | Games where no book had posted props at the snapshot (empty bookmakers) | 3 | 0.11 | HANDLED | Kept: game stays in clean.odds_game with n_prop_lines = 0. | ad75b36adad0af42dea87b9bcdfa91f8 |
| R3 | Rows with missing_player | 0 | 0.0 | PASS | Excluded: a prop without a player can't be joined to box scores. |  |
| R4 | Rows with unexpected_side | 0 | 0.0 | PASS | Excluded: only Over/Under props are in scope. |  |
| R5 | Rows with unexpected_market | 0 | 0.0 | PASS | Excluded: market outside the project's scope (config.MARKETS). |  |
| R6 | Rows with missing_price | 0 | 0.0 | PASS | Excluded: no odds, so no implied probability. |  |
| R7 | Rows with missing_line | 0 | 0.0 | PASS | Excluded: an over/under without a line can't be graded. |  |
| R8 | Rows with unparseable_line | 0 | 0.0 | PASS | Excluded: line is not a number. |  |
| R9 | Rows with implausible_line | 0 | 0.0 | PASS | Excluded: line outside the plausible range for the market. |  |
| R10 | Rows with unknown_team | 0 | 0.0 | PASS | Excluded: not two NBA teams (e.g. All-Star or exhibition game). |  |
| R11 | Rows with duplicate | 93 | 0.012 | HANDLED | Exact repeat of an outcome in the same snapshot; one copy kept. | Anthony Edwards / player_points / price=1.83 / point=28.5 |
| R12 | Rows with conflicting_duplicate | 329 | 0.042 | HANDLED | Same book/player/line/side listed twice with different prices; first kept (lower price), others excluded. | Ace Bailey / player_points / price=1.41 / point=15.5 |
| R13 | Rows with superseded_snapshot | 0 | 0.0 | PASS | Game pulled at more than one snapshot; latest pre-tip-off kept. |  |
| R20 | Outcomes with unexpected JSON fields (schema drift) | 0 | 0.0 | PASS | Kept in raw outcome_json for audit; not used in clean tables. |  |
| R21 | Player names with leading/trailing/double spaces | 0 | 0.0 | PASS | Whitespace trimmed in player_name; raw text kept. |  |
| R22 | Same player spelled differently (accents, suffixes, punctuation) | 6 | 1.113 | HANDLED | Unified on player_key (accent/punctuation/suffix-free); same key is used to match NBA.com player IDs. | Bruce Brown / Bruce Brown Jr |
| R23 | Games listed with more than one tip-off time (postponed/rescheduled) | 0 | 0.0 | PASS | Latest listed time kept; flagged was_rescheduled in clean.odds_game. |  |
| R24 | Listed games that are not two NBA teams (All-Star, exhibitions) | 0 | 0.0 | PASS | Excluded from clean.odds_game. |  |
| R25 | Listed games the API later removed (404 event not found: postponed, makeup game relisted under a new event_id) | 6 | 0.221 | HANDLED | Excluded from clean.odds_game so the original date isn't counted as a game; the makeup game is kept under its new id. Not retried by ingest. | Charlotte Hornets @ Los Angeles Lakers 2025-01-10T03:40:00Z |
| R30 | Player/book/market with several lines (alternate lines) | 40,015 | 16.688 | HANDLED | Main line kept (two-sided, odds closest to even); count kept in n_lines_offered. | Aaron Gordon points 10.5 @ betrivers |
| R31 | Props with only Over or only Under posted | 353 | 0.147 | HANDLED | Kept, flagged is_one_sided; no-vig probability left NULL. | Aaron Gordon points 17.5 @ betmgm |
| R32 | Market not updated in the 6 hours before the snapshot | 0 | 0.0 | PASS | Kept, flagged is_stale so analysis can exclude it. |  |
| R33 | Implied overround outside 1.00-1.20 (likely bad price) | 0 | 0.0 | PASS | Kept, flagged is_odd_vig so analysis can exclude it. |  |

## Profile: missing values and types

| ID | Issue | Rows | % | Status | Action | Example |
|---|---|---:|---:|---|---|---|
| M_event_id | Missing/blank event_id | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_snapshot_timestamp | Missing/blank snapshot_timestamp | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_bookmaker_key | Missing/blank bookmaker_key | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_market_key | Missing/blank market_key | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_market_last_update | Missing/blank market_last_update | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_outcome_name | Missing/blank outcome_name | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_outcome_description | Missing/blank outcome_description | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_outcome_price | Missing/blank outcome_price | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_outcome_point | Missing/blank outcome_point | 0 | 0.0 | INFO | Profile only; handling is in the matching reject rule above. |  |
| T1 | Data types: all raw columns stored as TEXT | 0 | 0.0 | INFO | Cast in clean step with safe casts (try_numeric/try_ts); cast failures are counted under unparseable_* / bad_timestamp instead of crashing the load. |  |
