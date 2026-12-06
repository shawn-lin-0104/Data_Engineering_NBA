"""Points start/sit model: can we beat the sportsbook over/under line on player points?

Framing for fantasy: START a player when the model expects him to score OVER his points
line, SIT him when it expects UNDER. "Beating the projection" means picking the right side
more often than the betting market's own no-vig probability would.

Split (out-of-time, no shuffling):
    train       2025-26 games before 2026-03-01
    validation  2025-26 games from 2026-03-01  -> pick the model and the edge threshold
    test        2026-27 games (never touched until the end); final model is refit on
                all of 2025-26 before scoring it

Usage:
    export PG_DSN="postgresql://user:pw@host:5432/nba_combined"
    python train_model.py                 # train, evaluate, write outputs/
    python train_model.py --write-db      # also write model.points_predictions to Postgres
"""
import argparse
import json
import math
import os
import pathlib
import warnings

import numpy as np
import pandas as pd
import psycopg2
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import build_features

warnings.filterwarnings("ignore", category=UserWarning)

FEATURES = [
    # market
    "line", "mkt_logit", "n_books", "line_spread", "alt_lines",
    # player form (prior games only)
    "pts_l5", "pts_l10", "pts_l20", "pts_season", "pts_std_l10",
    "pts_l5_minus_line", "pts_l10_minus_line", "pts_l20_minus_line", "pts_season_minus_line",
    "min_l5", "min_l20", "min_season", "fga_l5", "fta_l5", "usage_l10", "starter_l5",
    "games_season",
    # schedule and opponent
    "rest_days", "b2b", "is_home", "team_pace", "opp_pace", "opp_def_rating", "opp_pts_allowed",
]
VALID_START = pd.Timestamp("2026-03-01")
EDGES = [0.0, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08]   # model prob minus market prob
MIN_PICKS = 200                                    # an edge rule must make this many picks
DB_COLS = ["game_date", "event_id", "player_key", "player_name", "person_id", "game_id",
           "line", "mkt_prob", "over_price", "under_price", "actual_points", "over",
           "p_over", "edge", "recommendation", "model"]


def models():
    return {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=2000)),
        "gradient_boosting": HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.03, max_leaf_nodes=15, min_samples_leaf=80,
            l2_regularization=1.0, random_state=0),
    }


def fill(X: pd.DataFrame, ref: pd.DataFrame) -> pd.DataFrame:
    """Fill the few missing values (first game of a season) with training medians."""
    return X.fillna(ref.median(numeric_only=True))


def picks(df: pd.DataFrame, p: np.ndarray, edge: float) -> pd.DataFrame:
    """Turn probabilities into start/sit picks. Only pick when the model disagrees with
    the market by at least `edge`; pay out at the median price of books at that line."""
    out = df[["game_date", "player_name", "line", "actual_points", "over",
              "mkt_prob", "over_price", "under_price"]].copy()
    out["p_over"] = p
    out["edge"] = out["p_over"] - out["mkt_prob"]
    out = out[out["edge"].abs() >= edge].copy()
    out["pick"] = np.where(out["edge"] > 0, "START (over)", "SIT (under)")
    out["win"] = np.where(out["edge"] > 0, out["over"] == 1, out["over"] == 0)
    price = np.where(out["edge"] > 0, out["over_price"], out["under_price"])
    out["profit"] = np.where(out["win"], price - 1, -1.0)
    out["price"] = price
    return out


def summary(pk: pd.DataFrame) -> dict:
    n = len(pk)
    if n == 0:
        return {"picks": 0}
    acc = pk["win"].mean()
    se = math.sqrt(acc * (1 - acc) / n)
    breakeven = (1 / pk["price"]).mean()
    return {
        "picks": int(n),
        "starts": int((pk["pick"].str.startswith("START")).sum()),
        "sits": int((pk["pick"].str.startswith("SIT")).sum()),
        "hit_rate": round(acc, 4),
        "hit_rate_95ci": [round(acc - 1.96 * se, 4), round(acc + 1.96 * se, 4)],
        "breakeven_hit_rate": round(breakeven, 4),
        "roi_per_bet": round(pk["profit"].mean(), 4),
        "units_won": round(pk["profit"].sum(), 1),
    }


def prob_scores(y, p, mkt) -> dict:
    return {
        "brier_model": round(brier_score_loss(y, p), 5),
        "brier_market": round(brier_score_loss(y, mkt), 5),
        "logloss_model": round(log_loss(y, p), 5),
        "logloss_market": round(log_loss(y, mkt), 5),
    }


def baselines(df: pd.DataFrame) -> dict:
    """Simple rules a fantasy player might use, scored on the same rows."""
    rules = {
        "always_sit_under": np.zeros(len(df)) + 0.0,
        "market_favourite_side": (df["mkt_prob"] > 0.5).astype(float),
        "recent_form_l10_vs_line": (df["pts_l10"] > df["line"]).astype(float),
        "season_avg_vs_line": (df["pts_season"].fillna(df["pts_l10"]) > df["line"]).astype(float),
    }
    res = {}
    for name, side in rules.items():
        pk = picks(df, np.where(side == 1, 0.99, 0.01), 0.0)   # force a pick on every row
        res[name] = summary(pk)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN"))
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--write-db", action="store_true")
    a = ap.parse_args()
    if not a.dsn:
        raise SystemExit("Set PG_DSN (or pass --dsn) to the combined database.")
    out = pathlib.Path(a.out)
    out.mkdir(exist_ok=True)

    conn = psycopg2.connect(a.dsn)
    df = build_features.build(conn)
    s25 = df[df["season"] == "2025-26"]
    train, valid = s25[s25["game_date"] < VALID_START], s25[s25["game_date"] >= VALID_START]
    test = df[df["season"] == "2026-27"]
    print(f"rows: train {len(train):,}  validation {len(valid):,}  test {len(test):,}")

    # 1. choose model + edge threshold on validation
    val_rows = []
    for name, m in models().items():
        m.fit(fill(train[FEATURES], train[FEATURES]), train["over"])
        p = m.predict_proba(fill(valid[FEATURES], train[FEATURES]))[:, 1]
        for e in EDGES:
            s = summary(picks(valid, p, e))
            val_rows.append({"model": name, "edge": e, **s,
                             **prob_scores(valid["over"], p, valid["mkt_prob"])})
    val = pd.DataFrame(val_rows)
    eligible = val[val["picks"] >= MIN_PICKS]
    best = eligible.sort_values(["roi_per_bet", "picks"], ascending=False).iloc[0]
    best_model, best_edge = best["model"], float(best["edge"])
    print(f"validation choice: {best_model}, edge >= {best_edge}")

    # 2. refit on all 2025-26, score the untouched 2026-27 test season
    final = models()[best_model]
    final.fit(fill(s25[FEATURES], s25[FEATURES]), s25["over"])
    p_test = final.predict_proba(fill(test[FEATURES], s25[FEATURES]))[:, 1]

    results = {
        "data": {"train_rows": len(train), "validation_rows": len(valid),
                 "test_rows": len(test), "test_dates": [str(test["game_date"].min().date()),
                                                       str(test["game_date"].max().date())],
                 "test_over_rate": round(test["over"].mean(), 4)},
        "chosen": {"model": best_model, "edge_threshold": best_edge},
        "test_probability_quality": prob_scores(test["over"], p_test, test["mkt_prob"]),
        "test_all_rows": summary(picks(test, p_test, 0.0)),
        "test_chosen_edge": summary(picks(test, p_test, best_edge)),
        "test_by_edge": {str(e): summary(picks(test, p_test, e)) for e in EDGES},
        "test_baselines": baselines(test),
    }

    # feature influence: logistic coefficients are readable; for boosting use permutation
    lr = models()["logistic"].fit(fill(s25[FEATURES], s25[FEATURES]), s25["over"])
    coefs = pd.Series(lr[-1].coef_[0], index=FEATURES).sort_values(key=np.abs, ascending=False)
    results["logistic_top_coefficients"] = {k: round(v, 3) for k, v in coefs.head(10).items()}

    (out / "validation_grid.csv").write_text(val.to_csv(index=False))
    (out / "metrics.json").write_text(json.dumps(results, indent=2, default=str))

    pred = test[["game_date", "event_id", "player_key", "player_name", "person_id", "game_id",
                 "line", "mkt_prob", "over_price", "under_price", "actual_points", "over"]].copy()
    edge = p_test - pred["mkt_prob"].to_numpy()
    pred["recommendation"] = np.select(
        [edge >= best_edge, edge <= -best_edge], ["START (over)", "SIT (under)"], "no strong view")
    pred["p_over"] = p_test.round(4)
    pred["mkt_prob"] = pred["mkt_prob"].round(4)
    pred["edge"] = edge.round(4)
    pred["model"] = best_model
    pred = pred[DB_COLS]
    pred.to_csv(out / "test_predictions_2026_27.csv", index=False)

    last_day = pred["game_date"].max()
    slate = (pred[(pred["game_date"] == last_day) & (pred["recommendation"] != "no strong view")]
             .sort_values("edge", key=np.abs, ascending=False)
             [["player_name", "line", "mkt_prob", "p_over", "edge", "recommendation",
               "actual_points"]])
    slate.to_csv(out / f"slate_{last_day.date()}.csv", index=False)

    if a.write_db:
        with conn, conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS model")
            cur.execute("DROP TABLE IF EXISTS model.points_predictions")
            cur.execute("""CREATE TABLE model.points_predictions (
                game_date date, event_id text, player_key text, player_name text,
                person_id bigint, game_id bigint, line numeric, mkt_prob numeric,
                over_price numeric, under_price numeric, actual_points numeric, over int,
                p_over numeric, edge numeric, recommendation text, model text,
                PRIMARY KEY (event_id, player_key))""")
            from psycopg2.extras import execute_values
            execute_values(cur, "INSERT INTO model.points_predictions VALUES %s",
                           [tuple(None if pd.isna(v) else v for v in r)
                            for r in pred[DB_COLS].astype(object).itertuples(index=False)])
        print("wrote model.points_predictions")

    print(json.dumps({k: results[k] for k in
                      ["chosen", "test_probability_quality", "test_all_rows",
                       "test_chosen_edge", "test_baselines"]}, indent=2))


if __name__ == "__main__":
    main()
