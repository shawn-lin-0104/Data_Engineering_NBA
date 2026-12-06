# Analysis: Q2 and the points start/sit model

**Mission:** help fantasy managers make better start/sit decisions with public data, and test where the betting market's projections can and can't be beaten.

This folder holds the analysis behind **Q2**: how good the sportsbook points line is, and whether public data can beat it. Every number and figure in that report section comes from a script here.

## Where each report number comes from

| Report item | Script | Output |
| --- | --- | --- |
| Q2 Table 1: line accuracy by situation | `q2_line_accuracy.py` | `outputs/q2_situations.csv` |
| Q2 Figure 1: distribution of misses | `make_figures.py` | `outputs/figures/q2_miss_distribution.png` |
| Q2 Table 2 and Figure 2: start/sit model vs. baselines | `train_model.py`, then `make_figures.py` | `outputs/metrics.json`, `outputs/figures/q2_strategies_vs_breakeven.png` |
| Section J: odds quality counts for 2025-26 and 2026-27 | `odds_quality_summary.py` | `outputs/odds_quality_2025_27.csv` |

## Run everything

```bash
pip install -r requirements.txt
export PG_DSN="postgresql://USER:PASSWORD@HOST:5432/DATABASE"   # restored nba_combined_v1
python q2_line_accuracy.py
python train_model.py            # add --write-db to save model.points_predictions
python odds_quality_summary.py
python make_figures.py           # reads outputs/, no database needed
```

Every script reads the team's combined database. They don't modify it, apart from `train_model.py --write-db`, which writes `model.points_predictions`.

## Data used

| Source | Table / view | Used for |
| --- | --- | --- |
| Kaggle box scores | `clean.player_games`, `clean.games` | Recent form, minutes, usage, rest |
| Kaggle team stats | `clean.team_games` | Opponent defensive rating and pace (season-to-date) |
| The Odds API | `serving.odds_points_evaluation` | Points lines from up to 9 books, graded against actual points |

**Scope:** regular-season games from 2025-26 (full season) and 2026-27 through Nov 20, 2026.

**No look-ahead:** every "before the game" value (recent form, season averages, opponent ratings) uses only games played before that game. A spot check of 300 rows against an independent recompute found 0 mismatches.

## Q2: how good is the points line, and can we beat it?

- **Unit:** 19,873 player-games, each with the line most books posted about 60 minutes before tip-off, compared with actual points.
- **Start/sit model:** gradient boosting on pre-game form, minutes, usage, rest, venue and opponent defense and pace.
  - **START** = predicts over the line. **SIT** = predicts under.
  - It makes a call only when it disagrees with the market by 4+ percentage points.
  - **Split:** train on 2025-26 before Mar 1, choose the model and threshold on Mar–Apr 2026, then refit on all of 2025-26 and test once on 2026-27 (3,197 player-games).
  - **Payout:** wins pay at the median price of the books at that line.

**Result:**
- **Accurate on average, wide in single games:** actual minus line averages +0.2, but the average miss is 4.8 points and 39% of lines miss by 5+. High lines miss most (half of 20+ lines miss by 5+).
- **Defense, pace and rest barely move the over rate.** The market already prices them in.
- **No strategy beats the line.** The model's calls were right 51.7% of the time (323 calls), below the 53.4% needed to profit after the sportsbook's margin. Its probabilities were no better than the market's.

| 2026-27 test | Calls | Correct (95% CI) | Break-even | ROI per call |
| --- | ---: | --- | ---: | ---: |
| Model, confident calls | 323 | 51.7% (46.3–57.2%) | 53.4% | −3.2% |
| Always sit (under) | 3,197 | 52.3% (50.5–54.0%) | 53.4% | −2.2% |
| Market's favoured side | 3,197 | 52.7% (50.9–54.4%) | 54.8% | −3.9% |
| Last-10 average vs line | 3,197 | 50.1% (48.3–51.8%) | 53.6% | −6.6% |
| Season average vs line | 3,197 | 48.9% (47.1–50.6%) | 53.5% | −8.8% |

## Notes and limitations

- **Points only:** historical props are priced per market. Points make up about 50% of fantasy scoring and correlate 0.83 with total fantasy points (players with 15+ minutes).
- **Injury reports** cover only Nov 16–22, 2026, so they're not used as model features. Late injury news is the most likely source of the market's edge.
- **The quality log in the odds pipeline** (`dataset/odds_api/`) was run on all three pulled seasons. `odds_quality_summary.py` recounts the issues for 2025-26 and 2026-27 only, so the report's numbers match the data analysed.

## Files

| File | What it does |
| --- | --- |
| `build_features.py` | Builds the pre-game table: consensus line, form, rest, opponent context |
| `train_model.py` | Trains, validates and tests the start/sit model; writes `outputs/metrics.json`, test predictions and an example slate |
| `q2_line_accuracy.py` | Q2 line accuracy by situation, plus the miss distribution |
| `odds_quality_summary.py` | Odds quality counts for 2025-26 and 2026-27 |
| `make_figures.py` | The two Q2 report figures |
