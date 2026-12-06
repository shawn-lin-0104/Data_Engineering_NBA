"""Load the Q3 result CSVs into PostgreSQL (schema `results`) so they can be shown in pgAdmin.
Run after 02-04. Creates/replaces: results.q3_backtest_summary, results.q3_backtest_by_month,
results.q3_tier_cutoffs, results.q3_tier_backtest, results.q3_q1_tier_by_month, results.player_avg_fpts"""
import io, pandas as pd, psycopg2
files = {"q3_backtest_summary": "backtest_summary.csv", "q3_backtest_by_month": "backtest_by_month.csv",
         "q3_tier_cutoffs": "tier_cutoffs.csv", "q3_tier_backtest": "tier_backtest.csv",
         "q3_q1_tier_by_month": "q1_tier_by_month.csv", "player_avg_fpts": "player_avg_fpts.csv"}
with psycopg2.connect("") as conn, conn.cursor() as cur:
    cur.execute("CREATE SCHEMA IF NOT EXISTS results")
    for table, f in files.items():
        df = pd.read_csv(f"results/{f}")
        if df.columns[0].startswith("Unnamed"):
            df = df.rename(columns={df.columns[0]: "label"})
        cols = ", ".join(f'"{c}" {"double precision" if pd.api.types.is_numeric_dtype(df[c]) else "text"}' for c in df.columns)
        cur.execute(f"DROP TABLE IF EXISTS results.{table}; CREATE TABLE results.{table} ({cols})")
        buf = io.StringIO(); df.to_csv(buf, index=False, header=False); buf.seek(0)
        cur.copy_expert(f"COPY results.{table} FROM STDIN WITH (FORMAT csv)", buf)
        print(f"results.{table}: {len(df)} rows")
