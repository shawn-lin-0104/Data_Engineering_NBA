#!/usr/bin/env python3
"""Reproducible Q1 analysis: fantasy output by opponent defense, pace, and rest.

Inputs are the team's fixed Kaggle NBA snapshot (2026-11-23 release).
All matchup and rest features use only games before the player's current game.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import numpy as np
import pandas as pd

START_DATE = "2025-10-01"
DEFAULT_END_DATE = "2026-11-20"  # last date in the team's Kaggle snapshot
PLAYER_COLS = ["firstName", "lastName", "personId", "gameId", "gameDateTimeEst", "gameType", "numMinutes", "points", "threePointersMade", "fieldGoalsMade", "fieldGoalsAttempted", "freeThrowsMade", "freeThrowsAttempted", "reboundsTotal", "assists", "steals", "blocks", "turnovers", "playerteamId", "opponentteamId", "comment"]
TEAM_COLS = ["gameId", "gameDateTimeEst", "gameType", "teamId", "opponentTeamId", "defensiveRating", "pace"]


def read_player_games(path: Path, end_date: str) -> pd.DataFrame:
    chunks = []
    for c in pd.read_csv(path, usecols=PLAYER_COLS, dtype={"gameId": str, "personId": str, "playerteamId": str, "opponentteamId": str}, chunksize=200_000, low_memory=False):
        c["game_date"] = pd.to_datetime(c["gameDateTimeEst"], errors="coerce").dt.normalize()
        c = c[(c["gameType"] == "Regular Season") & c["gameId"].str[:3].isin(["225", "226"]) & (c["game_date"] >= START_DATE) & (c["game_date"] <= end_date)]
        if len(c): chunks.append(c)
    if not chunks:
        raise ValueError("No in-scope player games found. Check --data-dir and --through-date.")
    df = pd.concat(chunks, ignore_index=True)
    numeric = ["numMinutes", "points", "threePointersMade", "fieldGoalsMade", "fieldGoalsAttempted", "freeThrowsMade", "freeThrowsAttempted", "reboundsTotal", "assists", "steals", "blocks", "turnovers"]
    for col in numeric: df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    df["player_id"] = df["personId"].fillna("")
    df["player_name"] = (df["firstName"].fillna("").str.strip() + " " + df["lastName"].fillna("").str.strip()).str.replace(r"\s+", " ", regex=True)
    df["team_id"] = df["playerteamId"].fillna("")
    df["opponent_id"] = df["opponentteamId"].fillna("")
    df["season"] = np.where(df["gameId"].str.startswith("225"), "2025-26", "2026-27")
    df["played"] = df["numMinutes"] > 0
    # ESPN scoring: points + 3PM + 2*FGM - FGA + FTM - FTA + REB + 2*AST + 4*STL + 4*BLK - 2*TOV.
    df["fantasy_points"] = (df.points + df.threePointersMade + 2*df.fieldGoalsMade - df.fieldGoalsAttempted + df.freeThrowsMade - df.freeThrowsAttempted + df.reboundsTotal + 2*df.assists + 4*df.steals + 4*df.blocks - 2*df.turnovers)
    return df


def context_tables(path: Path, end_date: str) -> pd.DataFrame:
    t = pd.read_csv(path, usecols=TEAM_COLS, dtype={"gameId": str, "teamId": str, "opponentTeamId": str}, low_memory=False)
    t["date"] = pd.to_datetime(t["gameDateTimeEst"], errors="coerce").dt.normalize()
    t = t[(t.gameType == "Regular Season") & t.gameId.str[:3].isin(["225", "226"]) & (t.date >= START_DATE) & (t.date <= end_date)].copy()
    t["season"] = np.where(t.gameId.str.startswith("225"), "2025-26", "2026-27")
    for col in ["defensiveRating", "pace"]: t[col] = pd.to_numeric(t[col], errors="coerce")
    t = t.sort_values(["season", "teamId", "date", "gameId"])
    g = t.groupby(["season", "teamId"], sort=False)
    for source, out in [("defensiveRating", "def_to_date"), ("pace", "pace_to_date")]:
        t[out] = g[source].transform(lambda s: s.shift().expanding(min_periods=1).mean())
    t["previous_game_date"] = g["date"].shift()
    t["rest_days"] = (t.date - t.previous_game_date).dt.days - 1
    # League reference is computed only from completed team games on prior dates.
    daily = t.groupby(["season", "date"])[["defensiveRating", "pace"]].mean().sort_index()
    daily = daily.groupby(level=0).transform(lambda s: s.shift().expanding(min_periods=1).mean())
    daily = daily.rename(columns={"defensiveRating": "league_def_to_date", "pace": "league_pace_to_date"}).reset_index()
    t = t.merge(daily, on=["season", "date"], how="left")
    return t[["season", "gameId", "teamId", "def_to_date", "pace_to_date", "rest_days", "league_def_to_date", "league_pace_to_date"]]


def add_features(players: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    current = players.merge(teams, left_on=["season", "gameId", "opponent_id"], right_on=["season", "gameId", "teamId"], how="left", validate="many_to_one")
    current = current.rename(columns={"def_to_date": "opp_def_rating_to_date", "pace_to_date": "opp_pace_to_date", "rest_days": "opponent_rest_days"})
    # Player's own rest is from their team's schedule; opponent rest is retained separately.
    own = teams.rename(columns={"teamId": "team_id", "rest_days": "rest_days"})[["season", "gameId", "team_id", "rest_days"]]
    current = current.drop(columns=["teamId"])
    current = current.merge(own, on=["season", "gameId", "team_id"], how="left", validate="many_to_one")
    current = current.sort_values(["season", "player_id", "game_date", "gameId"])
    current["prior_played_fpts"] = current["fantasy_points"].where(current.played, 0)
    gp = current.groupby(["season", "player_id"], sort=False)["played"]
    current["prior_games"] = gp.transform(lambda s: s.astype(int).cumsum().shift().fillna(0))
    points = current.groupby(["season", "player_id"], sort=False)["prior_played_fpts"]
    current["prior_fpts_sum"] = points.transform(lambda s: s.cumsum().shift().fillna(0))
    current["prior_fpts_avg"] = current.prior_fpts_sum / current.prior_games.replace(0, np.nan)
    current["fpts_delta_vs_prior_avg"] = current.fantasy_points - current.prior_fpts_avg
    current["rest_bucket"] = pd.cut(current.rest_days, bins=[-1, 0, 1, 3, 20], labels=["Back-to-back (0 days)", "1 rest day", "2-3 rest days", "4+ rest days"])
    # Quintiles are estimated on pregame, nonmissing features in each season.
    for col, label in [("opp_def_rating_to_date", "defense_group"), ("opp_pace_to_date", "pace_group")]:
        current[label] = current.groupby("season")[col].transform(lambda s: pd.qcut(s, q=5, labels=["Q1", "Q2", "Q3", "Q4", "Q5"], duplicates="drop"))
    current["defense_label"] = current.defense_group.astype(str)
    current.loc[current.defense_group.astype(str) == "Q1", "defense_label"] = "Q1 toughest"
    current.loc[current.defense_group.astype(str) == "Q5", "defense_label"] = "Q5 weakest"
    current["pace_label"] = current.pace_group.astype(str)
    current.loc[current.pace_group.astype(str) == "Q1", "pace_label"] = "Q1 slowest"
    current.loc[current.pace_group.astype(str) == "Q5", "pace_label"] = "Q5 fastest"
    return current


def clustered_mean_ci(df: pd.DataFrame, value: str, group: str) -> pd.DataFrame:
    rows=[]
    for name, part in df.groupby(group, observed=True, dropna=False):
        part=part.dropna(subset=[value, "player_id"])
        if part.empty: continue
        n=len(part); clusters=part.groupby("player_id")[value].agg(["sum", "count"])
        mean=part[value].mean()
        score=clusters["sum"]-mean*clusters["count"]
        G=len(clusters)
        se=np.sqrt((G/(G-1))*np.square(score).sum())/n if G>1 else np.nan
        rows.append({"group":str(name),"player_games":n,"players":G,"mean_fantasy_points":part.fantasy_points.mean(),"mean_delta_vs_prior_fpts":mean,"ci95_low":mean-1.96*se,"ci95_high":mean+1.96*se})
    return pd.DataFrame(rows)


def fixed_effect_model(df: pd.DataFrame) -> pd.DataFrame:
    # Player-demeaned OLS with player-clustered standard errors; estimates within-player associations.
    d=df.dropna(subset=["fpts_delta_vs_prior_avg","opp_def_rating_to_date","opp_pace_to_date","rest_days"]).copy()
    d=d[d.prior_games >= 5]
    if d.empty: return pd.DataFrame()
    x=pd.DataFrame({"Opp defense rating, per +1 point":d.opp_def_rating_to_date,
                    "Opponent pace, per +5":d.opp_pace_to_date/5,
                    "Rest days, per +1 day":d.rest_days,
                    "Back-to-back, vs not":(d.rest_days==0).astype(float)}, index=d.index)
    # Add season fixed effect; its player-demeaned value identifies switchers only.
    x["2026-27 vs 2025-26"]=(d.season=="2026-27").astype(float)
    keys=d.player_id
    yd=d.fpts_delta_vs_prior_avg - d.groupby(keys).fpts_delta_vs_prior_avg.transform("mean")
    xd=x-x.groupby(keys).transform("mean")
    keep=xd.std(ddof=0)>1e-10
    xd=xd.loc[:,keep]
    X=xd.to_numpy(dtype=float); y=yd.to_numpy(dtype=float)
    beta=np.linalg.lstsq(X,y,rcond=None)[0]
    resid=y-X@beta
    xtx_inv=np.linalg.pinv(X.T@X)
    meat=np.zeros((X.shape[1],X.shape[1]))
    for ix in pd.Series(np.arange(len(d)),index=d.index).groupby(keys).groups.values():
        pos=np.asarray([d.index.get_loc(i) for i in ix],dtype=int)
        score=X[pos].T@resid[pos]
        meat+=np.outer(score,score)
    n=len(y); k=X.shape[1]; G=d.player_id.nunique()
    cov=xtx_inv@meat@xtx_inv*(G/(G-1))*((n-1)/(n-k))
    se=np.sqrt(np.maximum(np.diag(cov),0))
    return pd.DataFrame({"factor":xd.columns,"estimate_fpts":beta,"cluster_se":se,"ci95_low":beta-1.96*se,"ci95_high":beta+1.96*se,"n_player_games":n,"n_players":G})


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir",type=Path,required=True,help="Folder containing PlayerStatistics.csv and TeamStatisticsExtended.csv")
    ap.add_argument("--through-date",default=DEFAULT_END_DATE,help="Inclusive snapshot cutoff (YYYY-MM-DD)")
    ap.add_argument("--out-dir",type=Path,default=Path(__file__).parent/"outputs")
    args=ap.parse_args(); args.out_dir.mkdir(parents=True,exist_ok=True)
    players=read_player_games(args.data_dir/"PlayerStatistics.csv",args.through_date)
    teams=context_tables(args.data_dir/"TeamStatisticsExtended.csv",args.through_date)
    df=add_features(players,teams)
    # Main inference conditions on playing and five prior games, matching the Q1 per-performance question.
    base=df[(df.played)&(df.prior_games>=5)].copy()
    summaries=[]
    for label, title in [("defense_label","opponent_defense"),("pace_label","opponent_pace"),("rest_bucket","rest")]:
        out=clustered_mean_ci(base,"fpts_delta_vs_prior_avg",label)
        out.insert(0,"factor",title)
        if label=="defense_label": out=out.sort_values("group",key=lambda s:s.map({"Q1 toughest":1,"Q2":2,"Q3":3,"Q4":4,"Q5 weakest":5}))
        elif label=="pace_label": out=out.sort_values("group",key=lambda s:s.map({"Q1 slowest":1,"Q2":2,"Q3":3,"Q4":4,"Q5 fastest":5}))
        else: out=out.sort_values("group")
        summaries.append(out)
    summary=pd.concat(summaries,ignore_index=True)
    summary.to_csv(args.out_dir/"q1_context_summary.csv",index=False)
    model=fixed_effect_model(base)
    model.to_csv(args.out_dir/"q1_adjusted_associations.csv",index=False)
    # Include DNPs at 0 in a separate fantasy-outcome check; still require a prior baseline.
    all_rows=df[df.prior_games>=5].copy()
    avail=[]
    for name,part in all_rows.groupby("rest_bucket",observed=True):
        avail.append({"rest_bucket":str(name),"player_games":len(part),"dnp_rate_pct":100*(~part.played).mean(),"mean_fpts_including_dnp":part.fantasy_points.mean()})
    pd.DataFrame(avail).to_csv(args.out_dir/"q1_availability_check.csv",index=False)
    overview={"start_date":START_DATE,"through_date":args.through_date,"seasons":["2025-26","2026-27"],"player_game_rows":int(len(df)),"played_player_games":int(df.played.sum()),"dnp_player_games":int((~df.played).sum()),"analysis_player_games_played_with_5_prior_games":int(len(base)),"analysis_players":int(base.player_id.nunique()),"games":int(df.gameId.nunique()),"formula":"ESPN fantasy points = PTS + 3PM + 2*FGM - FGA + FTM - FTA + REB + 2*AST + 4*STL + 4*BLK - 2*TOV","baseline":"Player's prior played-game fantasy average (at least five previous games); current game excluded.","feature_timing":"Opponent defense, pace, and rest use completed games before the player's current game.","sample":"Regular-season player-games with positive minutes for primary comparisons; DNPs are 0 in a separate availability check.","data_release":"kaggle-snapshot-2026-11-23"}
    (args.out_dir/"q1_sample_overview.json").write_text(json.dumps(overview,indent=2)+"\n")
    print(json.dumps(overview,indent=2)); print("\nCONTEXT SUMMARY\n",summary.to_string(index=False)); print("\nADJUSTED MODEL\n",model.to_string(index=False))

if __name__=="__main__": main()
