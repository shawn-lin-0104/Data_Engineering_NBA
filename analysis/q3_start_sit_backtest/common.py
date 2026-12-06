"""Shared helpers. Connection settings come from PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD."""
import numpy as np, pandas as pd, psycopg2, warnings
warnings.filterwarnings("ignore")
BLUE, ORANGE = "#257de0", "#f47230"

def load_features():
    with psycopg2.connect("") as conn:
        df = pd.read_sql("""select person_id, player_name, game_id, game_date, season, played, injury_status,
                   fantasy_points as fpts, fpts_season_avg_to_date as season_avg, fpts_last5_avg_to_date as last5_avg,
                   games_played_to_date as n_played_prior, played_in_last_3 as played_recently, matchup_factor as matchup
                   from serving.player_game_features where game_type = 'Regular Season'""", conn)
    df = df.sort_values(["game_date", "person_id"]).reset_index(drop=True)   # fixed order -> reproducible pairings
    for c in ["fpts", "season_avg", "last5_avg", "matchup"]:
        df[c] = df[c].astype(float)
    injured = df.injury_status.isin(["Out", "Doubtful"])
    df["proj_baseline"]     = df.season_avg
    df["proj_form"]         = 0.5 * df.last5_avg + 0.5 * df.season_avg
    df["proj_matchup"]      = df.season_avg * df.matchup
    df["proj_form_matchup"] = df.proj_form * df.matchup
    df["proj_data_driven"]  = df.proj_form_matchup.where(~injured, 0.0)   # Out/Doubtful -> sit
    return df

STRATS = ["baseline", "form", "matchup", "form_matchup", "data_driven"]

def pool(df, lo=None, hi=None):
    """Players with >=5 games played this season who played in one of their team's last 3 games."""
    p = df[(df.n_played_prior >= 5) & (df.played_recently == True)]
    if lo is not None: p = p[p.season_avg >= lo]
    if hi is not None: p = p[p.season_avg <= hi]
    return p

def backtest(el, runs=50):
    """Each game day, randomly pair eligible players; each strategy starts the higher projection
    and earns that player's actual fantasy points (0 if he did not play)."""
    out = []
    for s in range(runs):
        rng = np.random.default_rng(s)
        for d, g in el.groupby("game_date"):
            g = g.iloc[rng.permutation(len(g))]; n = len(g) // 2 * 2
            a, b = g.iloc[0:n:2], g.iloc[1:n:2]
            r = pd.DataFrame({"seed": s, "game_date": d, "season": a.season.values,
                              "best": np.maximum(a.fpts.values, b.fpts.values)})
            for k in STRATS:
                r[k] = np.where(a["proj_" + k].values >= b["proj_" + k].values, a.fpts.values, b.fpts.values)
            out.append(r)
    return pd.concat(out)

def summarize(r):
    rows = {}
    for k in STRATS:
        diff = r[k] - r.baseline; dis = diff != 0
        per_seed = r.assign(d=diff).groupby("seed").d.mean()
        rows[k] = {"right_pct": (r[k] == r.best).mean() * 100, "avg_pts": r[k].mean(), "gain": diff.mean(),
                   "gain_lo95": np.percentile(per_seed, 2.5), "gain_hi95": np.percentile(per_seed, 97.5),
                   "pct_differs": dis.mean() * 100,
                   "win_when_differs": (diff[dis] > 0).mean() * 100 if dis.any() else np.nan}
    return pd.DataFrame(rows).T.round(2)

def style(ax):
    for s in ax.spines.values(): s.set_visible(False)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8); ax.set_axisbelow(True)
    ax.tick_params(labelsize=8, colors="#555", length=0)
