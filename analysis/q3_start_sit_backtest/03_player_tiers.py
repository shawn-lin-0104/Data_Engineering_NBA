"""Players' average fantasy points per game: quartiles and box plot.
Outputs: results/player_avg_fpts.csv, results/tier_cutoffs.csv, results/player_avg_fpts_boxplot.png"""
import os, numpy as np, pandas as pd, psycopg2, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from common import BLUE
os.makedirs("results", exist_ok=True)
with psycopg2.connect("") as conn:
    d = pd.read_sql("""select person_id, player_name, season, count(*) gp, avg(fantasy_points)::float avg_fpts
                       from serving.player_game_features where played and game_type = 'Regular Season'
                       group by 1,2,3""", conn)
min_gp = {"2025-26": 10, "2026-27": 5}
d = d[d.gp >= d.season.map(min_gp)]; d.to_csv("results/player_avg_fpts.csv", index=False)
q = d.groupby("season").avg_fpts.quantile([.25, .5, .75]).unstack(); q.columns = ["Q1", "Median", "Q3"]
q.round(2).to_csv("results/tier_cutoffs.csv")
print(d.groupby("season").avg_fpts.describe().round(1))
seasons = ["2025-26", "2026-27"]; data = [d[d.season == s].avg_fpts.values for s in seasons]
fig, ax = plt.subplots(figsize=(7.2, 3.6), dpi=200)
for s in ax.spines.values(): s.set_visible(False)
ax.grid(axis="x", color="#e6e6e6", lw=0.8); ax.set_axisbelow(True)
ax.boxplot(data, vert=False, widths=0.45, patch_artist=True,
           boxprops=dict(facecolor="#cce3fd", edgecolor=BLUE, lw=1.5), medianprops=dict(color="#0f4a96", lw=2.5),
           whiskerprops=dict(color=BLUE, lw=1.5), capprops=dict(color=BLUE, lw=1.5),
           flierprops=dict(marker="o", ms=4, mfc="white", mec=BLUE, mew=1.2))
ax.set_yticks([1, 2]); ax.set_yticklabels([f"{s} season\n({len(x)} players, ≥{min_gp[s]} games)" for s, x in zip(seasons, data)], fontsize=8)
ax.invert_yaxis()
for i, x in enumerate(data, start=1):
    q1, med, q3 = np.percentile(x, [25, 50, 75])
    ax.text(med, i - 0.33, f"median {med:.1f}", ha="center", fontsize=7.5)
    ax.text(q1, i + 0.36, f"Q1 {q1:.1f}", ha="center", fontsize=7, color="#555")
    ax.text(q3, i + 0.36, f"Q3 {q3:.1f}", ha="center", fontsize=7, color="#555")
ax.set_xlabel("Average fantasy points per game played (ESPN points scoring)", fontsize=8, color="#555")
ax.tick_params(labelsize=8, colors="#555", length=0)
ax.set_title("Distribution of players' average fantasy points, regular season", fontsize=9.5, loc="left", color="#222")
fig.tight_layout(); fig.savefig("results/player_avg_fpts_boxplot.png")
