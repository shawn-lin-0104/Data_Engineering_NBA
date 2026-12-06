"""Draw the report figures from the CSV/JSON outputs (no database needed).

Run after q2_line_accuracy.py and train_model.py:
    python make_figures.py      # writes outputs/figures/*.png
"""
import json
import pathlib

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import MultipleLocator  # noqa: E402

OUT = pathlib.Path("outputs")
FIG = OUT / "figures"
BLUE, ORANGE = "#257de0", "#f47230"          # categorical slots 1 and 2
GRAY, INK, INK2, GRID = "#9c9c9c", "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": ["Inter", "DejaVu Sans"], "font.size": 10, "axes.edgecolor": GRID,
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK, "axes.spines.top": False,
    "axes.spines.right": False, "axes.spines.left": False, "figure.dpi": 200,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.15,
})


def title(ax, main, sub):
    ax.set_title(main, loc="left", fontsize=12, fontweight="bold", color=INK, pad=22)
    ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=9, color=INK2, va="bottom")


def q2_misses():
    d = pd.read_csv(OUT / "q2_miss_distribution.csv")
    s = pd.read_csv(OUT / "q2_situations.csv")
    allrow = s[s.group == "All"].iloc[0]
    total = d.player_games.sum()
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    far = d.actual_minus_line.abs() >= 5
    ax.bar(d.actual_minus_line[~far], d.player_games[~far] / total * 100, width=0.8, color=BLUE)
    ax.bar(d.actual_minus_line[far], d.player_games[far] / total * 100, width=0.8, color=GRAY)
    ax.axvline(0, color=INK, lw=1)
    ax.text(0.4, ax.get_ylim()[1] * 0.95, "line", fontsize=8.5, color=INK, va="top")
    ax.text(7, ax.get_ylim()[1] * 0.9,
            f'{allrow.missed_by_5plus_pct:.0f}% of lines miss by 5+ points (gray)\n'
            f'average miss: {allrow.mean_abs_miss:.1f} points\n'
            f'average actual minus line: {allrow.mean_actual_minus_line:+.1f}',
            fontsize=8.5, color=INK2, va="top")
    ax.set_xlim(-26, 26)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", colors=INK2)
    ax.set_xlabel("Actual points minus the points line (capped at ±25)")
    ax.set_ylabel("Share of player-games")
    title(ax, "Lines are right on average but miss single games widely",
          f"19,873 player-games, 2025-26 and 2026-27")
    fig.savefig(FIG / "q2_miss_distribution.png")
    plt.close(fig)


def q2_strategies():
    m = json.load(open(OUT / "metrics.json"))
    rows = [("Our model (confident calls)", m["test_chosen_edge"], BLUE)]
    names = {"always_sit_under": "Always sit (under)",
             "market_favourite_side": "Follow the market's favoured side",
             "recent_form_l10_vs_line": "Last-10 average vs line",
             "season_avg_vs_line": "Season average vs line"}
    rows += [(names[k], m["test_baselines"][k], GRAY) for k in names]
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    for i, (lab, r, col) in enumerate(rows):
        lo, hi = r["hit_rate_95ci"]
        hr, be = r["hit_rate"] * 100, r["breakeven_hit_rate"] * 100
        ax.plot([lo * 100, hi * 100], [i, i], color=col, lw=2, solid_capstyle="round")
        ax.plot(hr, i, "o", color=col, ms=7, mec="white", mew=1.5)
        ax.plot(be, i, "|", color=INK, ms=14, mew=2)
        ax.text(57.6, i, f'{hr:.1f}% correct, break-even {be:.1f}%  ({r["picks"]:,} calls)',
                va="center", fontsize=8.5, color=INK)
    ax.axvline(50, color=INK2, lw=1, ls=(0, (3, 3)))
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(44, 58)
    ax.xaxis.set_major_locator(MultipleLocator(2))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Calls correct on 2026-27 test games (dot, 95% CI)    | = break-even after the sportsbook margin")
    title(ax, "No strategy clears break-even against the points line",
          f'Start/sit calls on {m["data"]["test_rows"]:,} unseen 2026-27 player-games')
    fig.savefig(FIG / "q2_strategies_vs_breakeven.png")
    plt.close(fig)


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    q2_misses()
    q2_strategies()
    print("figures written to", FIG)
