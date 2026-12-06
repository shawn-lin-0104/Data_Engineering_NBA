# Q1: Matchup, pace, and rest

**Question:** How does a player's fantasy output change with the opponent's defense, pace of play, and rest (including back-to-backs)?

This analysis uses the team's frozen [Kaggle NBA snapshot](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/kaggle-snapshot-2026-11-23), which contains player box scores and team game statistics for the 2025-26 season and 2026-27 through November 20, 2026. Data files are not duplicated in this folder.

## Run

1. Download `kaggle_nba_2026-11-23.zip` from the linked GitHub release and extract it to a local folder.
2. Install Python dependencies: `python3 -m pip install -r requirements.txt`.
3. From the repository root, run:

   ```bash
   python3 analysis/q1_matchup_rest/analyze_q1.py --data-dir /path/to/extracted/snapshot
   python3 analysis/q1_matchup_rest/write_report.py
   ```

   The analysis accepts `--through-date YYYY-MM-DD` to extend or shorten the cutoff when a newer snapshot is available.

## Method

- Restricts the data to NBA regular-season games in seasons 2025-26 and 2026-27 through November 20, 2026 (the snapshot cutoff).
- Calculates ESPN fantasy points as `PTS + 3PM + 2*FGM - FGA + FTM - FTA + REB + 2*AST + 4*STL + 4*BLK - 2*TOV`.
- Builds opponent defensive-rating and pace averages from that team's completed earlier games only. The current game is excluded from every context feature.
- Defines team rest as the calendar-day gap from its previous completed game minus one; zero rest days is a back-to-back.
- Main comparisons condition on playing and having at least five prior played games. The outcome is current fantasy points minus that player's prior played-game average. This centers performance on each player's own baseline.
- Compares season-specific opponent-defense and pace quintiles, and rest buckets. The 95% intervals cluster repeated player observations by player.
- Fits a player fixed-effects association model using opponent defense, pace, rest, back-to-back status, and season, with player-clustered standard errors. These are observational associations, not causal effects.
- Separately reports DNP rate and average fantasy points including DNP zeroes by rest bucket, so on-court production is not confused with availability.

The NBA injury-report pipeline covers a short historical window only, so this Q1 analysis does not claim to estimate full-season injury effects.

## Outputs

- `outputs/q1_context_summary.csv`: player-game counts, mean score, and mean deviation from prior player average with player-clustered 95% intervals, by defense, pace, and rest.
- `outputs/q1_adjusted_associations.csv`: player fixed-effects estimates and clustered confidence intervals.
- `outputs/q1_availability_check.csv`: DNP rate and fantasy points including DNPs, by rest bucket.
- `outputs/q1_sample_overview.json`: scope, sample sizes, and timing rules.
- `Q1_matchup_pace_rest.docx`: project-ready written answer.

All generated outputs are derived by `analyze_q1.py` and `write_report.py`.
