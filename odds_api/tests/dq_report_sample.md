# Odds API data quality report

Run `f279761f6fa0` at 2026-11-23T16:16:07. Result: **PASSED**

## Row funnel

| Stage | Rows |
|---|---:|
| Raw outcome rows (raw_odds.prop_outcomes) | 8,967 |
| Excluded rows (clean.prop_outcome_excluded) | 471 |
| Usable outcome rows | 8,496 |
| Over/Under pairs incl. alternate lines | 4,301 |
| Final prop lines (clean.prop_line) | 4,120 |
| Games (clean.odds_game) | 25 |
| Games with props | 23 |

## Critical checks (fail the run above tolerance)

| ID | Issue | Rows | % | Status | Action | Example |
|---|---|---:|---:|---|---|---|
| K0 | Raw outcome table is empty | 0 | 0.0 (tol 0%) | PASS | Stop: nothing was ingested; check ingest_odds.py output. |  |
| K1 | HTTP 200 response without a 'data' object (API response format changed) | 0 | 0.0 (tol 0%) | PASS | Stop: parsing assumptions no longer hold; inspect the raw document. |  |
| K2 | Rows with missing_key_field | 0 | 0.0 (tol 0.5%) | PASS | Up to 0.5% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K3 | Rows with event_id_mismatch | 0 | 0.0 (tol 0.5%) | PASS | Up to 0.5% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K4 | Rows with unparseable_price | 10 | 0.112 (tol 1.0%) | HANDLED | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. | Anfernee Simons / player_assists / price=N/A / point=7.5 |
| K5 | Rows with invalid_price | 0 | 0.0 (tol 1.0%) | PASS | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K6 | Rows with bad_timestamp | 0 | 0.0 (tol 1.0%) | PASS | Up to 1.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K7 | Rows with snapshot_after_tipoff | 0 | 0.0 (tol 2.0%) | PASS | Up to 2.0% quarantined to clean.prop_outcome_excluded; above that the run stops because it signals a pipeline or API-format problem. |  |
| K10 | Prop lines whose game is missing from clean.odds_game (orphans) | 0 | 0.0 (tol 0%) | PASS | Stop: join integrity broken. |  |

## Recoverable issues (handled by rule)

| ID | Issue | Rows | % | Status | Action | Example |
|---|---|---:|---:|---|---|---|
| R1 | Odds API calls that failed (non-200) | 1 | 3.846 | HANDLED | Kept in raw and odds_ingest_errors; re-running ingest retries only these. | ev11022_2024-11-03T00:30:00Z -> HTTP 422 |
| R2 | Games where no book had posted props at the snapshot (empty bookmakers) | 1 | 3.846 | HANDLED | Kept: game stays in clean.odds_game with n_prop_lines = 0. | ev11071 |
| R3 | Rows with missing_player | 0 | 0.0 | PASS | Excluded: a prop without a player can't be joined to box scores. |  |
| R4 | Rows with unexpected_side | 0 | 0.0 | PASS | Excluded: only Over/Under props are in scope. |  |
| R5 | Rows with unexpected_market | 0 | 0.0 | PASS | Excluded: market not in the project's points/rebounds/assists scope. |  |
| R6 | Rows with missing_price | 10 | 0.112 | HANDLED | Excluded: no odds, so no implied probability. | Anfernee Simons / player_assists / price=<null> / point=9.5 |
| R7 | Rows with missing_line | 29 | 0.323 | HANDLED | Excluded: an over/under without a line can't be graded. | Bogdan Bogdanovic / player_points / price=1.76 / point=<null> |
| R8 | Rows with unparseable_line | 0 | 0.0 | PASS | Excluded: line is not a number. |  |
| R9 | Rows with implausible_line | 12 | 0.134 | HANDLED | Excluded: line outside the plausible range for the market. | Anfernee Simons / player_rebounds / price=1.96 / point=85.5 |
| R10 | Rows with unknown_team | 375 | 4.182 | HANDLED | Excluded: not two NBA teams (e.g. All-Star or exhibition game). | De'Aaron Fox / player_assists / price=1.77 / point=6.5 |
| R11 | Rows with duplicate | 30 | 0.335 | HANDLED | Exact repeat of an outcome in the same snapshot; one copy kept. | Anfernee Simons / player_assists / price=1.96 / point=8.5 |
| R12 | Rows with conflicting_duplicate | 5 | 0.056 | HANDLED | Same book/player/line/side listed twice with different prices; first kept (lower price), others excluded. | Anfernee Simons / player_rebounds / price=1.97 / point=7.5 |
| R13 | Rows with superseded_snapshot | 0 | 0.0 | PASS | Game pulled at more than one snapshot; latest pre-tip-off kept. |  |
| R20 | Outcomes with unexpected JSON fields (schema drift) | 13 | 0.145 | HANDLED | Kept in raw outcome_json for audit; not used in clean tables. | {"name": "Over", "description": "Anfernee Simons", "price": 2.02, "point": 9.5, "link": "https://sportsbook.example/bet"} |
| R21 | Player names with leading/trailing/double spaces | 164 | 1.829 | HANDLED | Whitespace trimmed in player_name; raw text kept. | "Anfernee Simons " |
| R22 | Same player spelled differently (accents, suffixes, punctuation) | 9 | 45.0 | HANDLED | Unified on player_key (accent/punctuation/suffix-free); same key is used to match NBA.com player IDs. | Bogdan Bogdanovic / Bogdan Bogdanović |
| R23 | Games listed with more than one tip-off time (postponed/rescheduled) | 1 | 3.846 | HANDLED | Latest listed time kept; flagged was_rescheduled in clean.odds_game. | evPOSTPONED: 2024-11-03T23:00:00Z -> 2024-11-05T23:00:00Z |
| R24 | Listed games that are not two NBA teams (All-Star, exhibitions) | 1 | 3.846 | HANDLED | Excluded from clean.odds_game. | Team LeBron vs Team Giannis |
| R30 | Player/book/market with several lines (alternate lines) | 91 | 2.209 | HANDLED | Main line kept (two-sided, odds closest to even); count kept in n_lines_offered. | Anfernee Simons points 18.5 @ fanduel |
| R31 | Props with only Over or only Under posted | 99 | 2.403 | HANDLED | Kept, flagged is_one_sided; no-vig probability left NULL. | Anfernee Simons assists 7.5 @ draftkings |
| R32 | Market not updated in the 6 hours before the snapshot | 130 | 3.155 | HANDLED | Kept, flagged is_stale so analysis can exclude it. | Anfernee Simons assists 3.5 @ bovada |
| R33 | Implied overround outside 1.00-1.20 (likely bad price) | 625 | 15.17 | HANDLED | Kept, flagged is_odd_vig so analysis can exclude it. | Anfernee Simons assists 2.5 @ betrivers |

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
| M_outcome_price | Missing/blank outcome_price | 10 | 0.112 | INFO | Profile only; handling is in the matching reject rule above. |  |
| M_outcome_point | Missing/blank outcome_point | 29 | 0.323 | INFO | Profile only; handling is in the matching reject rule above. |  |
| T1 | Data types: all raw columns stored as TEXT | 0 | 0.0 | INFO | Cast in clean step with safe casts (try_numeric/try_ts); cast failures are counted under unparseable_* / bad_timestamp instead of crashing the load. |  |
