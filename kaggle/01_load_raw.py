"""
STEP 1 (video E3 + E4): Ingest the Kaggle CSV files into PostgreSQL, raw layer.

- One table per CSV in schema `raw`, every column stored as TEXT.
- No keys, constraints or filters, so no source record can be rejected or changed.
- Column names converted from camelCase to snake_case (personId -> person_id).
- Each table gets a `_loaded_at` timestamp for lineage.
- CRITICAL CHECK: rows loaded must equal rows in the CSV, otherwise the script stops.

Usage:
    pip install psycopg2-binary
    python 01_load_raw.py /path/to/kaggle_folder
Connection settings come from env vars (defaults shown):
    PGHOST=localhost PGPORT=5432 PGDATABASE=nba PGUSER=postgres PGPASSWORD=postgres
"""

import csv
import os
import re
import sys
import time
from pathlib import Path

import psycopg2

FILES = {
    "PlayerStatistics.csv": "player_statistics",
    "PlayerStatisticsExtended.csv": "player_statistics_extended",
    "TeamStatisticsExtended.csv": "team_statistics_extended",
    "Games.csv": "games",
    "LeagueSchedule25_26.csv": "league_schedule_25_26",
    "LeagueSchedule26_27.csv": "league_schedule_26_27",
    "Players.csv": "players",
}

csv.field_size_limit(10**9)


def snake(name):
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip())
    return re.sub(r"[^a-z0-9_]", "_", name.lower())


def connect():
    return psycopg2.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=os.getenv("PGPORT", "5432"),
        dbname=os.getenv("PGDATABASE", "nba"),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", "postgres"),
    )


def count_csv_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return sum(1 for _ in csv.reader(f)) - 1  # minus header


def load(cur, path, table):
    with open(path, newline="", encoding="utf-8") as f:
        header = next(csv.reader(f))
    cols = [snake(c) for c in header]
    col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
    col_list = ", ".join(f'"{c}"' for c in cols)

    cur.execute(f"DROP TABLE IF EXISTS raw.{table}")
    cur.execute(f"CREATE TABLE raw.{table} ({col_defs}, _loaded_at TIMESTAMPTZ DEFAULT now())")
    with open(path, encoding="utf-8") as f:
        cur.copy_expert(f"COPY raw.{table} ({col_list}) FROM STDIN WITH (FORMAT csv, HEADER true)", f)
    loaded = cur.rowcount

    expected = count_csv_rows(path)
    if loaded != expected:                       # CRITICAL: fail loudly
        raise SystemExit(f"CRITICAL: {path.name}: CSV has {expected:,} rows but {loaded:,} were loaded")
    return loaded, len(cols)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python 01_load_raw.py /path/to/kaggle_folder")
    folder = Path(sys.argv[1])
    missing = [f for f in FILES if not (folder / f).exists()]
    if missing:
        sys.exit(f"CRITICAL: missing files: {missing}")

    with connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS raw")
        print(f"{'file':32} {'table':32} {'rows':>12} {'cols':>5} {'secs':>6}")
        for fname, table in FILES.items():
            start = time.time()
            rows, ncols = load(cur, folder / fname, table)
            conn.commit()
            print(f"{fname:32} raw.{table:28} {rows:>12,} {ncols:>5} {time.time() - start:>6.1f}")
    print("Done: all files loaded into schema raw (row counts verified against the CSVs).")


if __name__ == "__main__":
    main()
