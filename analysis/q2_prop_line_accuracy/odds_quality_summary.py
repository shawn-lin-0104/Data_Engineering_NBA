"""Odds quality log restricted to the project's seasons (2025-26 and 2026-27).

The pipeline's dq.quality_log was produced on all three pulled seasons (2024-25 included),
so its counts (e.g. 329 conflicting duplicates, 353 one-sided props) don't match the clean
tables used in the analysis. This script recounts every issue directly from the combined
database, so the numbers quoted in the report match the data analysed.

    export PG_DSN="postgresql://USER:PASSWORD@HOST:5432/DATABASE"
    python odds_quality_summary.py      # writes outputs/odds_quality_2025_27.csv
"""
import os
import pathlib

import pandas as pd
import psycopg2

# Raw outcome rows for these two seasons in raw_odds.prop_outcomes (from load_raw.py; the
# combined database only holds the cleaned lines and the excluded rows, not every raw row).
RAW_OUTCOMES_2025_27 = 518_050

CHECKS = [
    # id, class, issue, SQL returning (rows_affected, rows_checked), how it was handled
    ("K7", "critical", "Line captured after tip-off (would leak the result)",
     f"SELECT count(*) FILTER (WHERE reject_reason = 'snapshot_after_tipoff'), {RAW_OUTCOMES_2025_27} FROM raw.odds_excluded_csv",
     "Quarantined (under the 2% tolerance, so the run continued)"),
    ("R11", "recoverable", "Exact duplicate quotes",
     f"SELECT count(*) FILTER (WHERE reject_reason = 'duplicate'), {RAW_OUTCOMES_2025_27} FROM raw.odds_excluded_csv",
     "One copy kept, repeats excluded"),
    ("R12", "recoverable", "Same book, player, line and side quoted at two prices",
     f"SELECT count(*) FILTER (WHERE reject_reason = 'conflicting_duplicate'), {RAW_OUTCOMES_2025_27} FROM raw.odds_excluded_csv",
     "Lower-priced copy kept, other excluded"),
    ("R31", "recoverable", "One-sided props (only Over or only Under posted)",
     "SELECT count(*) FILTER (WHERE is_one_sided), count(*) FROM clean.odds_prop_lines",
     "Kept and flagged; no-vig probability left empty"),
    ("R30", "recoverable", "Book posted several lines for one player (alternate lines)",
     "SELECT count(*) FILTER (WHERE n_lines_offered > 1), count(*) FROM clean.odds_prop_lines",
     "Main line kept (odds closest to even)"),
    ("R32", "recoverable", "Market not updated in the 6 hours before the snapshot",
     "SELECT count(*) FILTER (WHERE is_stale), count(*) FROM clean.odds_prop_lines",
     "Kept and flagged"),
    ("R33", "recoverable", "Implied overround outside 1.00-1.20",
     "SELECT count(*) FILTER (WHERE is_odd_vig), count(*) FROM clean.odds_prop_lines",
     "Kept and flagged"),
    ("R2", "recoverable", "Games with no player props at the snapshot",
     "SELECT count(*) FILTER (WHERE n_prop_lines = 0), count(*) FROM clean.odds_games",
     "Game kept with 0 lines"),
]


def main():
    cur = psycopg2.connect(os.environ["PG_DSN"]).cursor()
    rows = []
    for cid, cls, issue, sql, action in CHECKS:
        cur.execute(sql)
        n, total = cur.fetchone()
        rows.append({"check_id": cid, "class": cls, "issue": issue, "rows_affected": n,
                     "rows_checked": total,
                     "pct": round(100 * n / total, 3) if total else None,
                     "status": "PASS" if n == 0 else "HANDLED", "action": action})
    cur.execute("SELECT count(*) FROM raw.odds_excluded_csv")
    excluded, = cur.fetchone()
    t = pd.DataFrame(rows)
    pathlib.Path("outputs").mkdir(exist_ok=True)
    t.to_csv("outputs/odds_quality_2025_27.csv", index=False)
    print(t.drop(columns=["action"]).to_string(index=False))
    print(f"\nTotal excluded rows (2025-26 + 2026-27): {excluded} of {RAW_OUTCOMES_2025_27:,} "
          f"raw outcomes ({100 * excluded / RAW_OUTCOMES_2025_27:.2f}%)")


if __name__ == "__main__":
    main()
