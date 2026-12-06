"""Shared settings. Everything secret comes from environment variables.

    export ODDS_API_KEY=...                      # The Odds API key (paid plan for historical)
    export MONGO_URI="mongodb+srv://user:pw@cluster.xxxx.mongodb.net"
    export MONGO_DB=nba_project
    export PG_DSN="postgresql://user:pw@your-rds-host:5432/nba_project"
"""
import os
import pathlib

# Read settings from a .env file next to this script, if there is one, so you
# don't have to export them in every new terminal.
_env = pathlib.Path(__file__).with_name(".env")
if _env.exists():
    for _line in _env.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

BASE_URL = "https://api.the-odds-api.com/v4"
SPORT = "basketball_nba"
MARKETS = ["player_points"]
REGIONS = "us"
ODDS_FORMAT = "decimal"          # clean step assumes decimal; American odds fail check K5

API_KEY = os.environ.get("ODDS_API_KEY", "")
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.environ.get("MONGO_DB", "nba_project")
PG_DSN = os.environ.get("PG_DSN", "postgresql://postgres@localhost:5432/nba_project")

# MongoDB collections (raw layer)
COLL_EVENTS_RAW = "odds_events_raw"      # one doc per historical-events call (one per day)
COLL_PROPS_RAW = "odds_props_raw"        # one doc per historical-event-odds call (one per game)
COLL_ERRORS = "odds_ingest_errors"       # failed requests, kept for the quality log

_mock_client = None


def get_mongo_db():
    """Real MongoDB normally; MONGO_URI=mongomock:// gives an in-memory DB for tests."""
    global _mock_client
    if MONGO_URI.startswith("mongomock"):
        import mongomock
        _mock_client = _mock_client or mongomock.MongoClient()
        return _mock_client[MONGO_DB]
    from pymongo import MongoClient
    return MongoClient(MONGO_URI)[MONGO_DB]
