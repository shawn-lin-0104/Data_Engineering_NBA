"""Step 1 - Ingest: The Odds API -> MongoDB (raw, unchanged).

Two passes:
  1. events: one historical-events call per day (1 credit each) -> odds_events_raw
  2. props:  one historical-event-odds call per game (10 x markets x regions credits,
             30 with the default 3 markets) -> odds_props_raw

Every API response is stored exactly as received, with request metadata alongside it.
Nothing is filtered or cleaned here. Re-running is safe: documents use natural _ids
(day, or event_id + snapshot time), so a game already pulled is skipped and never
paid for twice.

Usage:
    python ingest_odds.py --start 2024-10-22 --end 2025-04-13 --max-credits 40000
    python ingest_odds.py --start 2024-10-22 --end 2024-10-25 --dry-run    # estimate cost only
"""
import argparse
import datetime as dt
import json
import pathlib
import sys
import time

import requests

import config

PROP_CALL_COST = 10 * len(config.MARKETS) * len(config.REGIONS.split(","))


class CriticalIngestError(RuntimeError):
    """Stops the run: bad key, plan without historical access, or the API is down."""


def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def api_get(session, path, params, max_retries=5):
    """Return (status, json_or_None, headers, body_text). Retries 429/5xx with backoff.
    401/403 are critical (every later call would fail too); 404/422 are recoverable
    and returned to the caller to log."""
    url = f"{config.BASE_URL}{path}"
    for attempt in range(max_retries):
        try:
            r = session.get(url, params={**params, "apiKey": config.API_KEY}, timeout=30)
        except requests.RequestException as e:
            time.sleep(2 ** attempt * 2)
            last = f"network error: {e}"
            continue
        if r.status_code == 200:
            return 200, r.json(), dict(r.headers), None
        if r.status_code in (401, 403):
            raise CriticalIngestError(
                f"HTTP {r.status_code} on {path}: key rejected or plan has no historical access. "
                f"Body: {r.text[:300]}")
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt * 2)
            last = f"HTTP {r.status_code}"
            continue
        return r.status_code, None, dict(r.headers), r.text[:1000]
    raise CriticalIngestError(f"Gave up on {path} after {max_retries} attempts ({last}).")


def usage(headers):
    h = {k.lower(): v for k, v in (headers or {}).items()}
    def num(k):
        try:
            return float(h[k])
        except (KeyError, ValueError):
            return None
    return num("x-requests-last"), num("x-requests-remaining"), num("x-requests-used")


def backup(backup_dir, sub, doc_id, doc):
    """Optional second copy as plain JSON files (shared drive / S3 sync folder)."""
    if not backup_dir:
        return
    p = pathlib.Path(backup_dir) / sub / f"{doc_id.replace(':', '')}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, default=str))


def log_error(db, stage, doc_id, status, body, params):
    db[config.COLL_ERRORS].insert_one({
        "stage": stage, "doc_id": doc_id, "http_status": status, "body": body,
        "params": params, "logged_at": utcnow()})


def pull_events(db, session, start, end, backup_dir=None, dry_run=False):
    coll = db[config.COLL_EVENTS_RAW]
    day, calls = start, 0
    while day <= end:
        doc_id = day.isoformat()
        nxt = day + dt.timedelta(days=1)
        if not coll.find_one({"_id": doc_id, "http_status": 200}):
            # Snapshot 15:00 UTC (10-11am ET), before any NBA tip-off that day. Window
            # covers games starting that US evening (which run past midnight UTC).
            params = {"date": f"{day}T15:00:00Z",
                      "commenceTimeFrom": f"{day}T15:00:00Z",
                      "commenceTimeTo": f"{nxt}T12:00:00Z"}
            calls += 1
            if not dry_run:
                status, body, headers, err = api_get(
                    session, f"/historical/sports/{config.SPORT}/events", params)
                last, remaining, _ = usage(headers)
                doc = {"_id": doc_id, "endpoint": "historical/events", "params": params,
                       "http_status": status, "pulled_at": utcnow(),
                       "credits_last": last, "credits_remaining": remaining,
                       "response": body, "error_body": err}
                coll.replace_one({"_id": doc_id}, doc, upsert=True)
                backup(backup_dir, "odds_events_raw", doc_id, doc)
                if status != 200:
                    log_error(db, "events", doc_id, status, err, params)
        day = nxt
    return calls


def event_worklist(db, start, end):
    """Unique games from the stored daily event snapshots. If a game appears on more than
    one day (postponed), keep the latest snapshot's commence_time. This only builds a
    to-do list; the raw docs stay untouched."""
    games = {}
    q = {"_id": {"$gte": start.isoformat(), "$lte": end.isoformat()}, "http_status": 200}
    for doc in db[config.COLL_EVENTS_RAW].find(q).sort("_id", 1):
        for ev in (doc.get("response") or {}).get("data") or []:
            if ev.get("id") and ev.get("commence_time"):
                games[ev["id"]] = ev
    return list(games.values())


def pull_props(db, session, events, minutes_before, max_credits,
               backup_dir=None, dry_run=False):
    coll = db[config.COLL_PROPS_RAW]
    spent, calls, skipped = 0.0, 0, 0
    for ev in sorted(events, key=lambda e: e["commence_time"]):
        tip = dt.datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        snap = iso(tip - dt.timedelta(minutes=minutes_before))
        doc_id = f"{ev['id']}_{snap}"
        # 200 = done. 404 = the API removed the event (e.g. postponed and relisted under
        # a new id); retrying can't succeed, so don't spend another call on it.
        if coll.find_one({"_id": doc_id, "http_status": {"$in": [200, 404]}}):
            skipped += 1
            continue
        if spent + PROP_CALL_COST > max_credits:
            print(f"Budget reached ({spent:.0f}/{max_credits} credits). Re-run later to continue.")
            break
        calls += 1
        if dry_run:
            spent += PROP_CALL_COST
            continue
        params = {"date": snap, "regions": config.REGIONS,
                  "markets": ",".join(config.MARKETS), "oddsFormat": config.ODDS_FORMAT}
        status, body, headers, err = api_get(
            session, f"/historical/sports/{config.SPORT}/events/{ev['id']}/odds", params)
        last, remaining, _ = usage(headers)
        spent += last if last is not None else PROP_CALL_COST
        doc = {"_id": doc_id, "event_id": ev["id"], "requested_snapshot": snap,
               "endpoint": "historical/events/odds", "params": params,
               "event_from_listing": ev, "http_status": status, "pulled_at": utcnow(),
               "credits_last": last, "credits_remaining": remaining,
               "response": body, "error_body": err}
        coll.replace_one({"_id": doc_id}, doc, upsert=True)
        backup(backup_dir, "odds_props_raw", doc_id, doc)
        if status != 200:
            log_error(db, "props", doc_id, status, err, params)
        if remaining is not None and remaining < PROP_CALL_COST:
            print(f"Only {remaining:.0f} credits left on the plan. Stopping.")
            break
        time.sleep(0.3)   # stay well under the rate limit
    return calls, skipped, spent


def main(argv=None, db=None, session=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, type=dt.date.fromisoformat)
    ap.add_argument("--end", required=True, type=dt.date.fromisoformat)
    ap.add_argument("--minutes-before", type=int, default=60,
                    help="take the prop snapshot this long before tip-off (default 60)")
    ap.add_argument("--max-credits", type=float, default=5000)
    ap.add_argument("--backup-dir", default=None, help="also write raw JSON files here")
    ap.add_argument("--dry-run", action="store_true", help="count calls and credits only")
    a = ap.parse_args(argv)

    if not config.API_KEY and not a.dry_run and session is None:
        sys.exit("CRITICAL: ODDS_API_KEY is not set.")
    db = db if db is not None else config.get_mongo_db()
    session = session or requests.Session()

    n_ev = pull_events(db, session, a.start, a.end, a.backup_dir, a.dry_run)
    events = event_worklist(db, a.start, a.end)
    calls, skipped, spent = pull_props(db, session, events, a.minutes_before,
                                       a.max_credits, a.backup_dir, a.dry_run)
    tag = "DRY RUN - would make" if a.dry_run else "Made"
    print(f"{tag} {n_ev} event calls (~{n_ev} credits) and {calls} prop calls "
          f"(~{spent:.0f} credits); {skipped} games already in MongoDB; "
          f"{len(events)} games in window.")


if __name__ == "__main__":
    try:
        main()
    except CriticalIngestError as e:
        sys.exit(f"CRITICAL: {e}")
