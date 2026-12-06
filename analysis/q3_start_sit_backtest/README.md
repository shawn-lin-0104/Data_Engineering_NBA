# Q3: Start/sit backtest (owner: Shawn)

**Question:** Can a data-driven start/sit strategy (recent form, matchup, injury news) consistently
outscore a simple strategy of starting players by season average?

## Prerequisites
- The team database (Zipu's backup) restored, with the `clean`, `integration` and `serving` schemas.
  The backup was made with pg_dump 18, so restore it with pg_restore 18.
- Python 3 with `pandas`, `numpy`, `matplotlib`, `psycopg2-binary` (`pip install -r requirements.txt`).
- Connection settings in environment variables:
  ```
  export PGHOST=<host> PGPORT=5432 PGDATABASE=<db> PGUSER=<user> PGPASSWORD=<password>
  ```

Key columns used: `fantasy_points`, `fpts_season_avg_to_date`, `fpts_last5_avg_to_date`, `games_played_to_date`,
`played_in_last_3`, `matchup_factor`, `injury_status` (all from `serving.player_game_features`; definitions in
[`serving/DATA_DICTIONARY.md`](../../serving/DATA_DICTIONARY.md)).

## Run order
**Prerequisite:** `serving.player_game_features` must exist. Run `serving/serving_features.sql` once on the restored
combined database (see [`serving/README.md`](../../serving/README.md)): `\i serving/serving_features.sql`.
Run order: Kaggle 01–04 → integration 05–09 → `serving/serving_features.sql` → these scripts.

Run the scripts from this folder (`analysis/q3_start_sit_backtest/`); they read and write `results/` relative to it.

| Step | Command | What it does | Output |
|---|---|---|---|
| 2 | `python3 02_backtest.py` | Backtest on players averaging 20+ (5 strategies, 50 random pairings) | `results/backtest_summary.csv`, `backtest_by_month.csv`, `q3_monthly_accuracy.png` |
| 3 | `python3 03_player_tiers.py` | Players' average fantasy points; quartile cut-offs per season; box plot | `results/player_avg_fpts.csv`, `tier_cutoffs.csv`, `player_avg_fpts_boxplot.png` |
| 4 | `python3 04_tier_backtest.py` | Backtest for players within ±5 points of Q1, median and Q3; Q1-tier results by month; how often higher tiers outscore lower tiers | `results/tier_backtest.csv`, `q1_tier_by_month.csv`, `q3_gain_by_tier.png` |
| 5 | `python3 05_save_results.py` | Loads the result CSVs into PostgreSQL schema `results` (for showing in pgAdmin) | `results.q3_*` tables |

Total run time: about 2 minutes. `common.py` holds the shared projection, pairing and summary code.

## Results
Files in `results/` and the report item each supports:

| Files | Supports |
|---|---|
| `q3_gain_by_tier.png`, `tier_backtest.csv` | Report item K: Q3 main table and figure |
| `player_avg_fpts_boxplot.png`, `tier_cutoffs.csv` (from `player_avg_fpts.csv`) | Tier cut-offs (Q1, median, Q3 of players' average fantasy points) |
| `q3_monthly_accuracy.png`, `q1_tier_by_month.csv` (with `backtest_by_month.csv`) | Consistency by month |
| `backtest_summary.csv` | All five strategies on the original pool (players averaging 20+) |

`05_save_results.py` also writes these CSVs to PostgreSQL as `results.q3_backtest_summary`, `results.q3_backtest_by_month`,
`results.q3_tier_cutoffs`, `results.q3_tier_backtest`, `results.q3_q1_tier_by_month` and `results.player_avg_fpts`.

## Method in one paragraph
Projections use only information available before tip-off. **Baseline** = season average so far.
**Data-driven** = (½ last-5-game average + ½ season average) × (opponent defensive rating so far ÷
league average), set to 0 if the player was listed Out or Doubtful on the last injury report before
tip-off. Pool: regular-season player-games where the player has ≥5 games played that season and
played in one of his team's last 3 games. Each game day, eligible players are randomly paired; each
strategy starts the player with the higher projection and earns his actual fantasy points. Repeated
over 50 random pairings; the 95% range is across pairings.
