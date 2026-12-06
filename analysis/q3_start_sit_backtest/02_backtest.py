"""Q3 backtest on the original pool (season average >= 20). Outputs: results/backtest_summary.csv,
results/backtest_by_month.csv, results/q3_monthly_accuracy.png"""
import os, pandas as pd, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from common import load_features, pool, backtest, summarize, style, BLUE, ORANGE
os.makedirs("results", exist_ok=True)
df = load_features(); el = pool(df, lo=20)
r = backtest(el)
s = summarize(r); s.to_csv("results/backtest_summary.csv")
print(f"Pool: {len(el)} player-games, {el.game_date.nunique()} game days, {len(r)/50:.0f} decisions per run")
print(s)
inj = el.injury_status.isin(["Out", "Doubtful"])
print(f"Listed Out/Doubtful in pool: {inj.sum()}, did not play: {(inj & ~el.played).sum()}, avg season avg {el[inj].season_avg.mean():.1f}")
r["month"] = pd.to_datetime(r.game_date).dt.to_period("M").astype(str)
m = r.groupby("month").apply(lambda x: pd.Series({"baseline_right": (x.baseline == x.best).mean() * 100,
                                                  "data_driven_right": (x.data_driven == x.best).mean() * 100}))
m.round(2).to_csv("results/backtest_by_month.csv"); print(m.round(1))
fig, ax = plt.subplots(figsize=(7.2, 3.4), dpi=200); style(ax)
labels = [pd.Period(p).strftime("%b\n%Y") if pd.Period(p).month == 10 or p == m.index[0] else pd.Period(p).strftime("%b") for p in m.index]
gap = [i if i < 7 else i + 1 for i in range(len(m))]
for col, c, mk, name in [("baseline_right", BLUE, "o", "Season average (baseline)"),
                         ("data_driven_right", ORANGE, "s", "Data-driven (form + matchup + injury)")]:
    ax.plot(gap[:7], m[col][:7], color=c, lw=2, marker=mk, ms=5, label=name)
    ax.plot(gap[7:], m[col][7:], color=c, lw=2, marker=mk, ms=5)
ax.set_xticks(gap); ax.set_xticklabels(labels, fontsize=8)
ax.axvline(7, color="#bbb", lw=1, ls=(0, (2, 2)))
ax.set_ylabel("% of decisions where the\nstarted player scored more", fontsize=8, color="#555")
ax.legend(frameon=False, fontsize=8, loc="lower left")
ax.set_title("Start/sit accuracy by month (players averaging 20+)", fontsize=9.5, loc="left", color="#222")
fig.tight_layout(); fig.savefig("results/q3_monthly_accuracy.png")
