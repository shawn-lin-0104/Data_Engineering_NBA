"""Checks each piece of setup and says what to fix.
    python check_setup.py                 # free checks only
    python check_setup.py --historical    # also confirms historical access (costs 1 credit)
"""
import sys

import config

ok = True


def report(name, passed, detail):
    global ok
    ok &= passed
    print(f"[{'OK' if passed else 'FAIL'}] {name}: {detail}")


# 1. Python packages
missing = []
for mod in ("requests", "pymongo", "psycopg2"):
    try:
        __import__(mod)
    except ImportError:
        missing.append(mod)
report("Python packages", not missing,
       "all installed" if not missing else f"missing {missing} -> pip install -r requirements.txt")

# 2. Odds API key (the /sports endpoint is free)
if not config.API_KEY:
    report("Odds API key", False, "ODDS_API_KEY not set in .env")
elif "requests" not in missing:
    import requests
    r = requests.get(f"{config.BASE_URL}/sports", params={"apiKey": config.API_KEY}, timeout=20)
    if r.status_code == 200:
        report("Odds API key", True, f"valid, {r.headers.get('x-requests-remaining')} credits left "
               f"({r.headers.get('x-requests-used')} used)")
    else:
        report("Odds API key", False, f"HTTP {r.status_code}: {r.text[:150]}")
    if "--historical" in sys.argv and r.status_code == 200:
        h = requests.get(f"{config.BASE_URL}/historical/sports/{config.SPORT}/events",
                         params={"apiKey": config.API_KEY, "date": "2024-11-01T15:00:00Z"},
                         timeout=20)
        report("Historical access", h.status_code == 200,
               f"{len(h.json().get('data', []))} games on 2024-11-01" if h.status_code == 200
               else f"HTTP {h.status_code}: {h.text[:150]} (free plans have no historical data)")

# 3. MongoDB
if "pymongo" not in missing:
    try:
        from pymongo import MongoClient
        c = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=8000)
        c.admin.command("ping")
        db = c[config.MONGO_DB]
        db["_setup_check"].insert_one({"ok": 1})
        db["_setup_check"].drop()
        report("MongoDB", True, f"connected, can write to database '{config.MONGO_DB}'")
    except Exception as e:
        hint = (" -> add your IP in Atlas > Network Access" if "timed out" in str(e).lower()
                or "ServerSelection" in type(e).__name__ else "")
        report("MongoDB", False, f"{type(e).__name__}: {str(e)[:150]}{hint}")

# 4. PostgreSQL
if "psycopg2" not in missing:
    try:
        import psycopg2
        with psycopg2.connect(config.PG_DSN, connect_timeout=8) as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database(), version()")
            dbname, ver = cur.fetchone()
            cur.execute("CREATE SCHEMA IF NOT EXISTS raw_odds")
        report("PostgreSQL", True, f"connected to '{dbname}' ({ver.split(',')[0]}), can create schemas")
    except Exception as e:
        msg = str(e).strip().splitlines()[0]
        hint = ""
        if "does not exist" in msg:
            hint = " -> create the database first (CREATE DATABASE nba_project;)"
        elif "timeout" in msg.lower() or "could not connect" in msg.lower():
            hint = " -> RDS security group must allow port 5432 from your IP, and the DB must be publicly accessible"
        elif "password" in msg.lower():
            hint = " -> check user/password in PG_DSN"
        report("PostgreSQL", False, msg[:150] + hint)

print("\nAll set." if ok else "\nFix the FAIL lines above and run again.")
