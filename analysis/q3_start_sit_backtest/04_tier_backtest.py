"""Backtest by player tier (+-5 fantasy points around Q1, median, Q3), Q1-tier detail, and
cross-tier comparison. Run 03_player_tiers.py first.
Outputs: results/tier_backtest.csv, results/q1_tier_by_month.csv, results/q3_gain_by_tier.png"""
import os, numpy as np, pandas as pd, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from common import load_features, pool, backtest, summarize, style, BLUE
df = load_features()
q = pd.read_csv("results/tier_cutoffs.csv", index_col=0)
base = pool(df)
rows, results = {}, {}
for band in ["Q1", "Median", "Q3"]:
    c = base.season.map(q[band])
    el = base[(base.season_avg >= c - 5) & (base.season_avg <= c + 5)]
    r = backtest(el); results[band] = r
    s = summarize(r)
    rows[band] = {"player_games": len(el), "decisions_per_run": len(r) / 50, **s.loc["baseline"].add_prefix("baseline_"),
                  **s.loc["data_driven"].add_prefix("dd_")}
    print(f"\n{band} +-5:\n", s)
el = base[base.season_avg >= 20]; r = backtest(el); s = summarize(r)
rows["Original (>=20)"] = {"player_games": len(el), "decisions_per_run": len(r) / 50,
                           **s.loc["baseline"].add_prefix("baseline_"), **s.loc["data_driven"].add_prefix("dd_")}
t = pd.DataFrame(rows).T; t.to_csv("results/tier_backtest.csv"); print("\n", t.round(2).to_string())

r = results["Q1"]; r["month"] = pd.to_datetime(r.game_date).dt.to_period("M").astype(str)
m = r.groupby("month").apply(lambda x: pd.Series({"baseline_right": (x.baseline == x.best).mean() * 100,
     "data_driven_right": (x.data_driven == x.best).mean() * 100, "gain": (x.data_driven - x.baseline).mean()}))
m.round(2).to_csv("results/q1_tier_by_month.csv"); print("\nQ1 tier by month:\n", m.round(2))
print("Months data-driven ahead:", (m.data_driven_right > m.baseline_right).sum(), "of", len(m))

# Cross-tier: how often does a higher-tier player outscore a lower-tier player on the same night?
cq = lambda k: base.season.map(q[k])
base = base.assign(tier=np.select([base.season_avg >= cq("Q3"), base.season_avg >= cq("Median"), base.season_avg >= cq("Q1")],
                                  ["Q3+", "Mid", "Q1-Mid"], "below Q1"))
for hi, lo in [("Q3+", "Q1-Mid"), ("Q3+", "Mid"), ("Mid", "Q1-Mid")]:
    w = t_ = 0
    for _, g in base.groupby("game_date"):
        a, b = g[g.tier == hi].fpts.values, g[g.tier == lo].fpts.values
        w += (a[:, None] > b[None, :]).sum(); t_ += len(a) * len(b)
    print(f"{hi} outscores {lo}: {w / t_ * 100:.1f}%")

names = ["Q1 ± 5\n(bench / fringe)", "Median ± 5\n(mid-tier)", "Q3 ± 5\n(solid starters)", "≥ 20 avg\n(original pool)"]
g = t.dd_gain.astype(float).values; lo95 = t.dd_gain_lo95.astype(float).values; hi95 = t.dd_gain_hi95.astype(float).values
b = t.baseline_avg_pts.astype(float).values
fig, ax = plt.subplots(figsize=(7.2, 3.4), dpi=200); style(ax)
ax.bar(range(4), g, width=0.5, color=BLUE, zorder=2)
ax.errorbar(range(4), g, yerr=[g - lo95, hi95 - g], fmt="none", ecolor="#333", elinewidth=1.2, capsize=4, zorder=3)
ax.axhline(0, color="#999", lw=1)
for i in range(4): ax.text(i, hi95[i] + 0.05, f"{g[i]:+.2f}\n({g[i] / b[i] * 100:.1f}%)", ha="center", fontsize=7.5)
ax.set_xticks(range(4)); ax.set_xticklabels(names, fontsize=8)
ax.set_ylabel("Fantasy points gained per decision\nvs. starting by season average", fontsize=8, color="#555")
ax.set_title("Data-driven start/sit gain by player tier", fontsize=9.5, loc="left", color="#222")
fig.tight_layout(); fig.savefig("results/q3_gain_by_tier.png")
