"""Print size and structure numbers for the report (rubric B3): MongoDB document counts
and storage size, PostgreSQL row counts and table sizes per layer."""
import psycopg2

import config


def main():
    db = config.get_mongo_db()
    print("MongoDB (raw layer)")
    for coll in (config.COLL_EVENTS_RAW, config.COLL_PROPS_RAW, config.COLL_ERRORS):
        n = db[coll].count_documents({})
        try:
            s = db.command("collstats", coll)
            size = f"{s['size'] / 1e6:.1f} MB data, avg doc {s.get('avgObjSize', 0) / 1e3:.1f} KB"
        except Exception:
            size = "size n/a"
        print(f"  {coll:22s} {n:>8,} docs  {size}")

    with psycopg2.connect(config.PG_DSN) as conn, conn.cursor() as cur:
        cur.execute("""SELECT table_schema || '.' || table_name FROM information_schema.tables
                       WHERE table_schema IN ('raw_odds', 'clean', 'dq') ORDER BY 1""")
        print("PostgreSQL")
        for (t,) in cur.fetchall():
            cur.execute(f"SELECT count(*), pg_size_pretty(pg_total_relation_size('{t}')) FROM {t}")
            n, size = cur.fetchone()
            print(f"  {t:34s} {n:>10,} rows  {size}")
        cur.execute("""SELECT min(game_date), max(game_date), count(DISTINCT bookmaker),
                              count(DISTINCT player_key) FROM clean.prop_line""")
        print("  prop_line coverage: dates %s to %s, %s books, %s players" % cur.fetchone())


if __name__ == "__main__":
    main()
