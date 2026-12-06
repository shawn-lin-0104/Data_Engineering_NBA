"""Step 2 - Load raw: MongoDB -> PostgreSQL schema raw_odds (flattened, NOT cleaned).

The nested JSON is unpacked to one row per outcome so it can be profiled with SQL, but
every value is kept as TEXT exactly as it came from the API, and the tables have no
primary keys, NOT NULLs or CHECKs. A malformed record therefore still lands in raw
instead of being silently dropped. Each outcome's full JSON is also kept in outcome_json,
so unexpected fields (schema drift) are not lost.

Tables:
  raw_odds.events          one row per game per daily listing snapshot
  raw_odds.prop_snapshots  one row per odds call (incl. empty and failed responses)
  raw_odds.prop_outcomes   one row per bookmaker x market x outcome

Re-running replaces rows for the same source documents, so the load is repeatable.
"""
import json
import uuid

import psycopg2
from psycopg2.extras import execute_values

import config

DDL = """
CREATE SCHEMA IF NOT EXISTS raw_odds;

CREATE TABLE IF NOT EXISTS raw_odds.events (
    load_id text, source_doc_id text, http_status text,
    snapshot_timestamp text, event_id text, sport_key text, sport_title text,
    commence_time text, home_team text, away_team text, event_json text,
    loaded_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS raw_odds.prop_snapshots (
    load_id text, source_doc_id text, event_id text, requested_snapshot text,
    http_status text, error_body text, pulled_at text, credits_last text,
    response_keys text, snapshot_timestamp text, previous_timestamp text,
    next_timestamp text, data_event_id text, commence_time text,
    home_team text, away_team text, n_bookmakers integer,
    loaded_at timestamptz DEFAULT now());

CREATE TABLE IF NOT EXISTS raw_odds.prop_outcomes (
    load_id text, source_doc_id text, event_id text, snapshot_timestamp text,
    bookmaker_key text, bookmaker_title text, bookmaker_last_update text,
    market_key text, market_last_update text,
    outcome_name text, outcome_description text, outcome_price text, outcome_point text,
    outcome_json text, loaded_at timestamptz DEFAULT now());
"""


def t(v):
    """Keep the value as text without interpreting it. None stays NULL."""
    if v is None:
        return None
    return v if isinstance(v, str) else json.dumps(v)


def flatten_props(doc, load_id):
    resp = doc.get("response")
    resp = resp if isinstance(resp, dict) else {}
    data = resp.get("data")
    data = data if isinstance(data, dict) else {}
    books = data.get("bookmakers") if isinstance(data.get("bookmakers"), list) else []
    snap_ts = t(resp.get("timestamp"))
    snap_row = (
        load_id, doc["_id"], t(doc.get("event_id")), t(doc.get("requested_snapshot")),
        t(doc.get("http_status")), t(doc.get("error_body")), t(doc.get("pulled_at")),
        t(doc.get("credits_last")), ",".join(sorted(resp.keys())) if resp else None,
        snap_ts, t(resp.get("previous_timestamp")), t(resp.get("next_timestamp")),
        t(data.get("id")), t(data.get("commence_time")), t(data.get("home_team")),
        t(data.get("away_team")), len(books))
    outs = []
    for b in books:
        for m in (b.get("markets") or []):
            for o in (m.get("outcomes") or []):
                outs.append((
                    load_id, doc["_id"], t(doc.get("event_id")), snap_ts,
                    t(b.get("key")), t(b.get("title")), t(b.get("last_update")),
                    t(m.get("key")), t(m.get("last_update")),
                    t(o.get("name")), t(o.get("description")),
                    t(o.get("price")), t(o.get("point")), json.dumps(o)))
    return snap_row, outs


def flatten_events(doc, load_id):
    resp = doc.get("response") if isinstance(doc.get("response"), dict) else {}
    rows = []
    for ev in resp.get("data") or []:
        rows.append((load_id, doc["_id"], t(doc.get("http_status")), t(resp.get("timestamp")),
                     t(ev.get("id")), t(ev.get("sport_key")), t(ev.get("sport_title")),
                     t(ev.get("commence_time")), t(ev.get("home_team")),
                     t(ev.get("away_team")), json.dumps(ev)))
    return rows


def main(db=None, pg_dsn=None, batch=200):
    db = db if db is not None else config.get_mongo_db()
    conn = psycopg2.connect(pg_dsn or config.PG_DSN)
    load_id = uuid.uuid4().hex[:12]
    with conn, conn.cursor() as cur:
        cur.execute(DDL)

        ev_docs = list(db[config.COLL_EVENTS_RAW].find())
        ids = [d["_id"] for d in ev_docs]
        cur.execute("DELETE FROM raw_odds.events WHERE source_doc_id = ANY(%s)", (ids,))
        rows = [r for d in ev_docs for r in flatten_events(d, load_id)]
        execute_values(cur, "INSERT INTO raw_odds.events (load_id, source_doc_id, http_status,"
                       " snapshot_timestamp, event_id, sport_key, sport_title, commence_time,"
                       " home_team, away_team, event_json) VALUES %s", rows)

        n_docs = n_out = 0
        cursor = db[config.COLL_PROPS_RAW].find()
        while True:
            chunk = [d for _, d in zip(range(batch), cursor)]
            if not chunk:
                break
            ids = [d["_id"] for d in chunk]
            cur.execute("DELETE FROM raw_odds.prop_snapshots WHERE source_doc_id = ANY(%s)", (ids,))
            cur.execute("DELETE FROM raw_odds.prop_outcomes WHERE source_doc_id = ANY(%s)", (ids,))
            snaps, outs = [], []
            for d in chunk:
                s, o = flatten_props(d, load_id)
                snaps.append(s)
                outs.extend(o)
            execute_values(cur, "INSERT INTO raw_odds.prop_snapshots (load_id, source_doc_id,"
                           " event_id, requested_snapshot, http_status, error_body, pulled_at,"
                           " credits_last, response_keys, snapshot_timestamp, previous_timestamp,"
                           " next_timestamp, data_event_id, commence_time, home_team, away_team,"
                           " n_bookmakers) VALUES %s", snaps)
            if outs:
                execute_values(cur, "INSERT INTO raw_odds.prop_outcomes (load_id, source_doc_id,"
                               " event_id, snapshot_timestamp, bookmaker_key, bookmaker_title,"
                               " bookmaker_last_update, market_key, market_last_update,"
                               " outcome_name, outcome_description, outcome_price, outcome_point,"
                               " outcome_json) VALUES %s", outs, page_size=5000)
            n_docs += len(chunk)
            n_out += len(outs)
    conn.close()
    print(f"load {load_id}: {len(rows)} event rows, {n_docs} prop snapshots, "
          f"{n_out} outcome rows -> raw_odds")
    return load_id


if __name__ == "__main__":
    main()
