"""End-to-end test with the fake API, in-memory MongoDB and a scratch PostgreSQL DB.
    PG_ADMIN_DSN=postgresql://postgres@localhost/postgres python tests/run_test.py
"""
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["MONGO_URI"] = "mongomock://"

import mongomock
import psycopg2

import clean_odds
import ingest_odds
import load_raw
from fake_odds_api import FakeOddsAPI

ADMIN = os.environ.get("PG_ADMIN_DSN", "postgresql://postgres@localhost/postgres")


def fresh_db(name):
    c = psycopg2.connect(ADMIN)
    c.autocommit = True
    c.cursor().execute(f"DROP DATABASE IF EXISTS {name}")
    c.cursor().execute(f"CREATE DATABASE {name}")
    c.close()
    return ADMIN.rsplit("/", 1)[0] + "/" + name


def q(dsn, sql):
    with psycopg2.connect(dsn) as c, c.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


# ---------- 1. normal run ----------
dsn = fresh_db("odds_test")
db = mongomock.MongoClient()["t"]
api = FakeOddsAPI()
args = ["--start", "2024-11-01", "--end", "2024-11-08", "--max-credits", "100000"]
ingest_odds.main(args, db=db, session=api)
calls_first = api.calls
ingest_odds.main(args, db=db, session=api)            # re-run: must skip pulled games
print("re-run API calls:", api.calls - calls_first, "(only the failed one should retry)")
load_raw.main(db=db, pg_dsn=dsn)
load_raw.main(db=db, pg_dsn=dsn)                      # re-load must not duplicate
clean_odds.main(pg_dsn=dsn, report_path=str(ROOT / "tests" / "dq_report_sample.md"))

raw = q(dsn, "SELECT count(*), count(DISTINCT source_doc_id) FROM raw_odds.prop_outcomes")[0]
print("raw rows / docs:", raw)
print(q(dsn, "SELECT reject_reason, count(*) FROM clean.prop_outcome_excluded GROUP BY 1 ORDER BY 2 DESC"))
print(q(dsn, "SELECT player_name, market, line, over_odds, under_odds, no_vig_over_prob, "
              "n_lines_offered FROM clean.prop_line WHERE player_key = 'nikola jokic' "
              "ORDER BY bookmaker LIMIT 4"))
print(q(dsn, "SELECT event_id, was_rescheduled, n_bookmakers, n_prop_lines FROM clean.odds_game "
              "WHERE was_rescheduled OR n_prop_lines = 0"))
print("player keys:", q(dsn, "SELECT clean.player_key('Jaren Jackson Jr.'), "
                            "clean.player_key('Kristaps Porziņģis'), clean.player_key(' Royce O''Neale ')"))
before = q(dsn, "SELECT count(*) FROM clean.prop_line")[0][0]

# ---------- 2. critical failure: American odds delivered instead of decimal ----------
db2 = mongomock.MongoClient()["t2"]
ingest_odds.main(args, db=db2, session=FakeOddsAPI(american=True))
load_raw.main(db=db2, pg_dsn=dsn)                     # same doc ids -> raw now holds American odds
try:
    clean_odds.main(pg_dsn=dsn, report_path=str(ROOT / "tests" / "dq_report_fail.md"))
    print("ERROR: expected failure")
except SystemExit as e:
    print("exit code:", e.code)
after = q(dsn, "SELECT count(*) FROM clean.prop_line")[0][0]
print("clean.prop_line unchanged after failed run:", before == after, before, after)
print(q(dsn, "SELECT run_id, count(*) FILTER (WHERE status='FAIL') FROM dq.quality_log GROUP BY 1"))
