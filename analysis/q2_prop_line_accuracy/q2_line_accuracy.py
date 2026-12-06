"""Q2: how closely do actual points match the points prop line, and where does it miss most?

Writes outputs/q2_situations.csv: for each situation, the number of player-games, mean
absolute miss (points), mean actual-minus-line, % that went over (with 95% CI) and % of
lines missed by 5+ points. Uses the same pre-game feature table as the start/sit model.

    export PG_DSN="postgresql://USER:PASSWORD@HOST:5432/DATABASE"
    python q2_line_accuracy.py
"""
import os
import pathlib
import warnings

import numpy as np
import pandas as pd
import psycopg2

import build_features

warnings.filterwarnings("ignore", category=UserWarning)


def main():
    f = build_features.build(psycopg2.connect(os.environ["PG_DSN"]))
    f["err"] = f["actual_points"] - f["line"]
    f["ae"] = f["err"].abs()
    tercile = lambda col, labels: f.groupby("season")[col].transform(
        lambda s: pd.qcut(s, 3, labels=labels)).astype(str)
    groups = {
        "All": pd.Series("all", index=f.index),
        "Line size": pd.cut(f["line"], [0, 9.5, 19.5, 99], labels=["under 10", "10-19.5", "20+"]),
        "Rest": np.select([f["b2b"] == 1, f["rest_days"] == 2],
                          ["back-to-back", "1 day rest"], "2+ days rest"),
        "Venue": np.where(f["is_home"] == 1, "home", "away"),
        "Opponent defense": tercile("opp_def_rating", ["strong", "average", "weak"]),
        "Opponent pace": tercile("opp_pace", ["slow", "mid", "fast"]),
        "Recent form vs line": np.select(
            [f["pts_l5_minus_line"] >= 3, f["pts_l5_minus_line"] <= -3],
            ["hot (last-5 avg >= line+3)", "cold (last-5 avg <= line-3)"], "near line"),
        "Minutes trend": np.select(
            [f["min_l5"] - f["min_l20"] >= 3, f["min_l5"] - f["min_l20"] <= -3],
            ["rising (+3 min)", "falling (-3 min)"], "stable"),
        "Role": np.where(f["starter_l5"] >= 0.6, "starter", "bench"),
        "Season": f["season"],
    }
    rows = []
    for g, s in groups.items():
        for k, x in f.groupby(pd.Series(s, index=f.index).astype(str)):
            n, o = len(x), x["over"].mean()
            rows.append({"group": g, "situation": k, "player_games": n,
                         "mean_abs_miss": round(x["ae"].mean(), 2),
                         "mean_actual_minus_line": round(x["err"].mean(), 2),
                         "over_pct": round(100 * o, 1),
                         "over_pct_95ci": round(196 * np.sqrt(o * (1 - o) / n), 1),
                         "missed_by_5plus_pct": round(100 * (x["ae"] >= 5).mean(), 1)})
    out = pathlib.Path("outputs")
    out.mkdir(exist_ok=True)
    t = pd.DataFrame(rows)
    t.to_csv(out / "q2_situations.csv", index=False)
    # distribution of misses (actual minus line), one bar per half-point value, for the figure
    bins = f["err"].clip(-25.5, 25.5).value_counts().sort_index()   # lines end in .5
    bins.rename_axis("actual_minus_line").rename("player_games").to_csv(out / "q2_miss_distribution.csv")
    print(t.to_string(index=False))
    print(f"\ncorr(line, actual) = {f[['line', 'actual_points']].corr().iloc[0, 1]:.3f}; "
          f"median actual-minus-line = {f['err'].median()}")


if __name__ == "__main__":
    main()
