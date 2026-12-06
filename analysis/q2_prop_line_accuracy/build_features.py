"""Build the pre-game feature table for the points start/sit model.

One row per player-game that had a points prop. Every feature uses only games played
BEFORE the game being predicted (rolling stats are shifted by one game), so the model
never sees the result it is trying to predict.

Reads from the combined database (serving / clean schemas):
    serving.odds_points_evaluation  graded prop lines (one row per book)
    clean.player_games + clean.games    box scores
    clean.team_games                    team pace and ratings
"""
import numpy as np
import pandas as pd

PROPS_SQL = """
SELECT event_id, game_date, commence_time, player_key, player_name,
       nba_game_id AS game_id, nba_person_id AS person_id, nba_season AS season,
       bookmaker, line, over_odds, under_odds, no_vig_over_prob, n_lines_offered,
       is_one_sided, actual_points, injury_status_at_snapshot
FROM serving.odds_points_evaluation
WHERE nba_game_type = 'Regular Season'
"""

BOX_SQL = """
SELECT pg.person_id, pg.game_id, pg.team_id, pg.opponent_team_id, pg.is_home,
       pg.is_starter, pg.played, pg.minutes, pg.points, pg.fg_attempted,
       pg.ft_attempted, pg.threes_made, pg.usage_rate,
       g.game_datetime_est, g.season, g.game_type
FROM clean.player_games pg JOIN clean.games g USING (game_id)
WHERE g.game_type = 'Regular Season'
"""

TEAM_SQL = """
SELECT tg.team_id, tg.game_id, tg.pace, tg.off_rating, tg.def_rating,
       tg.opponent_score, g.game_datetime_est, g.season
FROM clean.team_games tg JOIN clean.games g USING (game_id)
WHERE g.game_type = 'Regular Season'
"""


def consensus_lines(props: pd.DataFrame) -> pd.DataFrame:
    """Collapse one-row-per-book into one row per player-game.

    The consensus line is the line most books posted (ties: the one nearest the median).
    Prices and the market probability are averaged over the books at that line, so the
    target (over/under) and the payout refer to the same line.
    """
    props = props.copy()
    num = ["line", "over_odds", "under_odds", "no_vig_over_prob", "actual_points"]
    props[num] = props[num].astype(float)
    keys = ["event_id", "player_key"]

    counts = props.groupby(keys + ["line"]).size().rename("n_at_line").reset_index()
    med = props.groupby(keys)["line"].median().rename("median_line").reset_index()
    counts = counts.merge(med, on=keys)
    counts["dist"] = (counts["line"] - counts["median_line"]).abs()
    mode = (counts.sort_values(keys + ["n_at_line", "dist", "line"],
                               ascending=[True, True, False, True, True])
                  .drop_duplicates(keys)[keys + ["line"]])

    at_mode = props.merge(mode, on=keys + ["line"])
    two_sided = at_mode[~at_mode["is_one_sided"]]
    agg = two_sided.groupby(keys).agg(
        over_price=("over_odds", "median"),
        under_price=("under_odds", "median"),
        mkt_prob=("no_vig_over_prob", "mean"),
        n_books_at_line=("bookmaker", "nunique"),
    ).reset_index()

    spread = props.groupby(keys).agg(
        n_books=("bookmaker", "nunique"),
        line_min=("line", "min"), line_max=("line", "max"),
        alt_lines=("n_lines_offered", "max"),
    ).reset_index()
    spread["line_spread"] = spread["line_max"] - spread["line_min"]

    first = props.drop_duplicates(keys)[keys + [
        "game_date", "commence_time", "player_name", "game_id", "person_id",
        "season", "actual_points", "injury_status_at_snapshot"]]
    out = (first.merge(mode, on=keys).merge(agg, on=keys)
                .merge(spread[keys + ["n_books", "line_spread", "alt_lines"]], on=keys))
    out = out.dropna(subset=["over_price", "under_price", "mkt_prob", "actual_points"])
    out["over"] = (out["actual_points"] > out["line"]).astype(int)   # lines are x.5: no pushes
    return out


def player_form(box: pd.DataFrame) -> pd.DataFrame:
    """Rolling per-player form from PRIOR games only (shift(1) before every window)."""
    box = box.sort_values(["person_id", "game_datetime_est", "game_id"]).copy()
    for c in ["minutes", "points", "fg_attempted", "ft_attempted", "usage_rate"]:
        box[c] = box[c].astype(float)
    played = box[box["played"]].copy()
    g = played.groupby("person_id")

    def roll(col, n, fn="mean"):
        return g[col].transform(lambda s: getattr(s.shift(1).rolling(n, min_periods=1), fn)())

    played["pts_l5"] = roll("points", 5)
    played["pts_l10"] = roll("points", 10)
    played["pts_l20"] = roll("points", 20)
    played["pts_std_l10"] = roll("points", 10, "std")
    played["min_l5"] = roll("minutes", 5)
    played["min_l20"] = roll("minutes", 20)
    played["fga_l5"] = roll("fg_attempted", 5)
    played["fta_l5"] = roll("ft_attempted", 5)
    played["usage_l10"] = roll("usage_rate", 10)
    played["starter_l5"] = g["is_starter"].transform(
        lambda s: s.astype(float).shift(1).rolling(5, min_periods=1).mean())

    gs = played.groupby(["person_id", "season"])
    played["pts_season"] = gs["points"].transform(lambda s: s.shift(1).expanding().mean())
    played["min_season"] = gs["minutes"].transform(lambda s: s.shift(1).expanding().mean())
    played["games_season"] = gs.cumcount()                 # games played before this one
    played["games_total"] = g.cumcount()                   # across seasons
    played["prev_game"] = g["game_datetime_est"].shift(1)
    played["rest_days"] = (played["game_datetime_est"].dt.normalize()
                           - played["prev_game"].dt.normalize()).dt.days
    played["b2b"] = (played["rest_days"] == 1).astype(int)
    played["rest_days"] = played["rest_days"].clip(upper=10)   # season breaks -> 10

    keep = ["person_id", "game_id", "team_id", "opponent_team_id", "is_home",
            "pts_l5", "pts_l10", "pts_l20", "pts_std_l10", "min_l5", "min_l20",
            "fga_l5", "fta_l5", "usage_l10", "starter_l5", "pts_season",
            "min_season", "games_season", "games_total", "rest_days", "b2b"]
    return played[keep]


def team_context(team: pd.DataFrame) -> pd.DataFrame:
    """Season-to-date team pace and defense before each game; early-season gaps are
    filled with the team's previous-season final value, then the league average."""
    team = team.sort_values(["team_id", "game_datetime_est"]).copy()
    for c in ["pace", "off_rating", "def_rating", "opponent_score"]:
        team[c] = team[c].astype(float)
    gs = team.groupby(["team_id", "season"])
    for c, name in [("pace", "pace_std"), ("def_rating", "def_std"),
                    ("opponent_score", "allowed_std")]:
        team[name] = gs[c].transform(lambda s: s.shift(1).expanding().mean())
        last = team.groupby(["team_id", "season"])[c].mean().rename(name + "_prev").reset_index()
        last["season"] = last["season"].map(lambda s: f"{int(s[:4]) + 1}-{int(s[5:]) + 1:02d}")
        team = team.merge(last, on=["team_id", "season"], how="left")
        team[name] = team[name].fillna(team[name + "_prev"]).fillna(team[c].mean())
        team = team.drop(columns=name + "_prev")
    return team[["team_id", "game_id", "pace_std", "def_std", "allowed_std"]]


def build(conn) -> pd.DataFrame:
    props = pd.read_sql(PROPS_SQL, conn)
    box = pd.read_sql(BOX_SQL, conn, parse_dates=["game_datetime_est"])
    team = pd.read_sql(TEAM_SQL, conn, parse_dates=["game_datetime_est"])

    rows = consensus_lines(props)
    form = player_form(box)
    ctx = team_context(team)

    df = rows.merge(form, on=["person_id", "game_id"], how="inner")
    df = df.merge(ctx.rename(columns={"team_id": "team_id", "pace_std": "team_pace"})
                     [["team_id", "game_id", "team_pace"]], on=["team_id", "game_id"], how="left")
    opp = ctx.rename(columns={"team_id": "opponent_team_id", "pace_std": "opp_pace",
                              "def_std": "opp_def_rating", "allowed_std": "opp_pts_allowed"})
    df = df.merge(opp, on=["opponent_team_id", "game_id"], how="left")

    df["line"] = df["line"].astype(float)
    df["is_home"] = df["is_home"].astype(int)
    for c in ["pts_l5", "pts_l10", "pts_l20", "pts_season"]:
        df[c + "_minus_line"] = df[c] - df["line"]
    df["mkt_logit"] = np.log(df["mkt_prob"] / (1 - df["mkt_prob"]))
    df["game_date"] = pd.to_datetime(df["game_date"])
    # need at least 3 prior games for the form features to mean anything
    df = df[df["games_total"] >= 3]
    return df.sort_values(["game_date", "event_id", "player_key"]).reset_index(drop=True)
