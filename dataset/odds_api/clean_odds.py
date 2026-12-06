"""Step 3 - Clean: PostgreSQL raw_odds -> clean (analysis-ready) + dq.quality_log.

Pipeline:
  1. Type-cast every raw text value (failures become NULL, never errors).
  2. Give each outcome row either no reject reason (usable) or exactly one reason.
  3. Run quality checks. Each is either:
       CRITICAL    - points to a broken pipeline or changed API format. Up to a small
                     tolerance the rows are quarantined; above it the run FAILS, the
                     cleaned tables are left as they were, and the script exits with code 1.
       RECOVERABLE - expected real-world messiness. Handled by a stated rule and logged.
       INFO        - evidence only (missing-value profile, data types).
  4. Build clean.prop_line (one row per game x player x market x book), clean.odds_game,
     and clean.prop_outcome_excluded (every raw row not used, with its reason).
  5. Append results to dq.quality_log and write dq_report.md.

Raw tables are only read, never changed.
"""
import datetime as dt
import pathlib
import sys
import unicodedata
import uuid

import psycopg2

import config

# ---------- reference data ----------
TEAMS = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN", "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC", "LA Clippers": "LAC", "Los Angeles Lakers": "LAL",
    "Memphis Grizzlies": "MEM", "Miami Heat": "MIA", "Milwaukee Bucks": "MIL",
    "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NOP", "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX", "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS", "Toronto Raptors": "TOR", "Utah Jazz": "UTA",
    "Washington Wizards": "WAS",
}
# market key -> (short name, lowest plausible line, highest plausible line)
MARKETS = {"player_points": ("points", 0.5, 60.5),
           "player_rebounds": ("rebounds", 0.5, 25.5),
           "player_assists": ("assists", 0.5, 20.5)}
# Only markets the project pulls count as in scope; others go to unexpected_market.
MARKETS = {k: v for k, v in MARKETS.items() if k in config.MARKETS}
EXPECTED_OUTCOME_KEYS = "{name,description,price,point}"

# Critical checks: share of rows (%) quarantined before the run fails.
CRITICAL_TOLERANCE = {
    "missing_key_field": 0.5,      # lineage broken: can't tell which game/book/market
    "event_id_mismatch": 0.5,      # response is for a different game than requested
    "unparseable_price": 1.0,      # prices not numbers -> API format changed
    "invalid_price": 1.0,          # decimal odds must be > 1.0; many failures = American odds
    "bad_timestamp": 1.0,
    "snapshot_after_tipoff": 2.0,  # in-game lines would leak the result into Q2 analysis
}
RECOVERABLE_ACTIONS = {
    "missing_player": "Excluded: a prop without a player can't be joined to box scores.",
    "unexpected_side": "Excluded: only Over/Under props are in scope.",
    "unexpected_market": "Excluded: market outside the project's scope (config.MARKETS).",
    "missing_price": "Excluded: no odds, so no implied probability.",
    "missing_line": "Excluded: an over/under without a line can't be graded.",
    "unparseable_line": "Excluded: line is not a number.",
    "implausible_line": "Excluded: line outside the plausible range for the market.",
    "unknown_team": "Excluded: not two NBA teams (e.g. All-Star or exhibition game).",
    "duplicate": "Exact repeat of an outcome in the same snapshot; one copy kept.",
    "conflicting_duplicate": "Same book/player/line/side listed twice with different "
                             "prices; first kept (lower price), others excluded.",
    "superseded_snapshot": "Game pulled at more than one snapshot; latest pre-tip-off kept.",
}


def translate_maps():
    src, dst = [], []
    for cp in range(0xC0, 0x180):
        ch = chr(cp)
        base = unicodedata.normalize("NFKD", ch)[0]
        if base != ch and base.isascii() and base.isalpha():
            src.append(ch)
            dst.append(base)
    for a, b in zip("ĐđŁłØø", "DdLlOo"):
        src.append(a)
        dst.append(b)
    return "".join(src), "".join(dst)


SRC, DST = translate_maps()

SETUP_SQL = f"""
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS dq;

CREATE OR REPLACE FUNCTION clean.try_numeric(x text) RETURNS numeric
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN RETURN x::numeric; EXCEPTION WHEN others THEN RETURN NULL; END $$;

CREATE OR REPLACE FUNCTION clean.try_ts(x text) RETURNS timestamptz
LANGUAGE plpgsql STABLE AS $$
BEGIN RETURN x::timestamptz; EXCEPTION WHEN others THEN RETURN NULL; END $$;

-- Matching key for player names: no accents, no punctuation, no Jr/Sr/II/III/IV,
-- lower case, single spaces. "Nikola Jokić" and "Nikola Jokic " -> "nikola jokic".
-- Use the same function on NBA.com names to build the player_id lookup.
CREATE OR REPLACE FUNCTION clean.player_key(x text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT NULLIF(regexp_replace(trim(regexp_replace(regexp_replace(
           lower(translate(x, '{SRC}', '{DST}')),
           '[^a-z ]', '', 'g'), '\\s+', ' ', 'g')),
         ' (jr|sr|ii|iii|iv)$', ''), '')
$$;

DROP TABLE IF EXISTS clean.team_map;
CREATE TABLE clean.team_map (team_name text PRIMARY KEY, abbr text NOT NULL);
DROP TABLE IF EXISTS clean.market_map;
CREATE TABLE clean.market_map (market_key text PRIMARY KEY, market text NOT NULL,
                               min_line numeric NOT NULL, max_line numeric NOT NULL);

CREATE TABLE IF NOT EXISTS dq.quality_log (
    run_id text, run_at timestamptz, dataset text, check_id text, check_class text,
    issue text, rows_affected bigint, rows_checked bigint, pct numeric,
    tolerance_pct numeric, status text, action text, example text);
"""

STAGE_SQL = """
CREATE TEMP TABLE stg ON COMMIT DROP AS
SELECT o.ctid::text AS raw_ctid, o.source_doc_id, o.event_id, s.data_event_id,
       o.bookmaker_key, o.market_key, o.outcome_name, o.outcome_description,
       o.outcome_price, o.outcome_point, o.snapshot_timestamp, o.market_last_update,
       s.commence_time, s.home_team, s.away_team, o.outcome_json,
       initcap(trim(o.outcome_name))                         AS side,
       clean.try_numeric(o.outcome_price)                    AS price,
       clean.try_numeric(o.outcome_point)                    AS line,
       clean.try_ts(o.snapshot_timestamp)                    AS snapshot_ts,
       clean.try_ts(s.commence_time)                         AS commence_ts,
       clean.try_ts(o.market_last_update)                    AS market_update_ts,
       NULLIF(regexp_replace(trim(o.outcome_description), '\\s+', ' ', 'g'), '') AS player_name,
       clean.player_key(o.outcome_description)               AS player_key,
       hm.abbr AS home_abbr, aw.abbr AS away_abbr,
       mm.market, mm.min_line, mm.max_line,
       NULL::text AS reject_reason
FROM raw_odds.prop_outcomes o
JOIN raw_odds.prop_snapshots s USING (source_doc_id)
LEFT JOIN clean.team_map hm   ON hm.team_name = trim(s.home_team)
LEFT JOIN clean.team_map aw   ON aw.team_name = trim(s.away_team)
LEFT JOIN clean.market_map mm ON mm.market_key = o.market_key;

-- One reason per row, first matching rule wins.
UPDATE stg SET reject_reason = CASE
  WHEN event_id IS NULL OR bookmaker_key IS NULL OR market_key IS NULL THEN 'missing_key_field'
  WHEN data_event_id IS DISTINCT FROM event_id               THEN 'event_id_mismatch'
  WHEN side IS NULL OR side NOT IN ('Over', 'Under')         THEN 'unexpected_side'
  WHEN player_key IS NULL                                    THEN 'missing_player'
  WHEN market IS NULL                                        THEN 'unexpected_market'
  WHEN outcome_price IS NULL                                 THEN 'missing_price'
  WHEN price IS NULL                                         THEN 'unparseable_price'
  WHEN price <= 1.0                                          THEN 'invalid_price'
  WHEN outcome_point IS NULL                                 THEN 'missing_line'
  WHEN line IS NULL                                          THEN 'unparseable_line'
  WHEN line < min_line OR line > max_line                    THEN 'implausible_line'
  WHEN snapshot_ts IS NULL OR commence_ts IS NULL            THEN 'bad_timestamp'
  WHEN snapshot_ts >= commence_ts                            THEN 'snapshot_after_tipoff'
  WHEN home_abbr IS NULL OR away_abbr IS NULL                THEN 'unknown_team'
END;

-- Several snapshots of one game: keep the latest pre-tip-off one.
UPDATE stg SET reject_reason = 'superseded_snapshot'
FROM (SELECT event_id, max(snapshot_ts) AS ts FROM stg
      WHERE reject_reason IS NULL GROUP BY event_id) l
WHERE stg.event_id = l.event_id AND stg.reject_reason IS NULL AND stg.snapshot_ts < l.ts;

-- Duplicates within a snapshot.
UPDATE stg SET reject_reason = CASE WHEN d.price = d.first_price THEN 'duplicate'
                                    ELSE 'conflicting_duplicate' END
FROM (SELECT raw_ctid, price,
             row_number()  OVER w AS rn,
             first_value(price) OVER w AS first_price
      FROM stg WHERE reject_reason IS NULL
      WINDOW w AS (PARTITION BY event_id, snapshot_ts, bookmaker_key, market,
                                player_key, side, line ORDER BY price, raw_ctid)) d
WHERE stg.raw_ctid = d.raw_ctid AND d.rn > 1;
"""

BUILD_SQL = """
CREATE TEMP TABLE pairs ON COMMIT DROP AS
SELECT event_id, snapshot_ts, bookmaker_key, market, player_key, line,
       min(player_name)                               AS player_name,
       max(price) FILTER (WHERE side = 'Over')        AS over_odds,
       max(price) FILTER (WHERE side = 'Under')       AS under_odds,
       max(market_update_ts)                          AS market_last_update,
       max(commence_ts) AS commence_ts, max(home_abbr) AS home, max(away_abbr) AS away,
       max(source_doc_id) AS source_doc_id
FROM stg WHERE reject_reason IS NULL
GROUP BY event_id, snapshot_ts, bookmaker_key, market, player_key, line;

-- Books sometimes post several lines for one player (alternate lines). Keep the main
-- one: two-sided first, then odds closest to even, then the lower line.
CREATE TEMP TABLE picked ON COMMIT DROP AS
SELECT p.*, count(*) OVER w AS n_lines_offered,
       row_number() OVER (w ORDER BY (over_odds IS NOT NULL AND under_odds IS NOT NULL) DESC,
                                     abs(1/over_odds - 1/under_odds) NULLS LAST, line) AS rn
FROM pairs p
WINDOW w AS (PARTITION BY event_id, snapshot_ts, bookmaker_key, market, player_key);

DROP TABLE IF EXISTS clean.prop_line;
CREATE TABLE clean.prop_line AS
SELECT event_id,
       (commence_ts AT TIME ZONE 'America/New_York')::date   AS game_date,
       commence_ts                                           AS commence_time,
       home AS home_team, away AS away_team,
       player_key, player_name, NULL::integer AS player_id,
       bookmaker_key AS bookmaker, market, line, over_odds, under_odds,
       round(1/over_odds, 4)                                 AS implied_over_prob,
       round(1/under_odds, 4)                                AS implied_under_prob,
       round(1/over_odds + 1/under_odds, 4)                  AS overround,
       round((1/over_odds) / (1/over_odds + 1/under_odds), 4) AS no_vig_over_prob,
       n_lines_offered::int,
       (over_odds IS NULL OR under_odds IS NULL)             AS is_one_sided,
       coalesce(snapshot_ts - market_last_update > interval '6 hours', false) AS is_stale,
       coalesce(1/over_odds + 1/under_odds NOT BETWEEN 1.0 AND 1.20, false)   AS is_odd_vig,
       snapshot_ts AS snapshot_time, market_last_update, source_doc_id
FROM picked WHERE rn = 1;
ALTER TABLE clean.prop_line
  ADD PRIMARY KEY (event_id, player_key, market, bookmaker, snapshot_time);

DROP TABLE IF EXISTS clean.prop_outcome_excluded;
CREATE TABLE clean.prop_outcome_excluded AS
SELECT reject_reason, source_doc_id, event_id, bookmaker_key, market_key, outcome_name,
       outcome_description, outcome_price, outcome_point, snapshot_timestamp,
       commence_time, home_team, away_team, outcome_json
FROM stg WHERE reject_reason IS NOT NULL;

DROP TABLE IF EXISTS clean.odds_game;
CREATE TABLE clean.odds_game AS
WITH latest AS (
    SELECT DISTINCT ON (event_id) event_id, clean.try_ts(commence_time) AS commence_ts,
           trim(home_team) AS home_team, trim(away_team) AS away_team
    FROM raw_odds.events WHERE event_id IS NOT NULL AND http_status = '200'
    ORDER BY event_id, clean.try_ts(snapshot_timestamp) DESC NULLS LAST),
times AS (SELECT event_id, count(DISTINCT commence_time) AS n_times
          FROM raw_odds.events GROUP BY event_id),
props AS (SELECT event_id, count(DISTINCT bookmaker) AS n_bookmakers,
                 count(DISTINCT player_key) AS n_players, count(*) AS n_prop_lines
          FROM clean.prop_line GROUP BY event_id)
SELECT l.event_id, (l.commence_ts AT TIME ZONE 'America/New_York')::date AS game_date,
       l.commence_ts AS commence_time, hm.abbr AS home_team, aw.abbr AS away_team,
       t.n_times > 1 AS was_rescheduled,
       coalesce(p.n_bookmakers, 0) AS n_bookmakers, coalesce(p.n_players, 0) AS n_players,
       coalesce(p.n_prop_lines, 0) AS n_prop_lines
FROM latest l JOIN times t USING (event_id)
JOIN clean.team_map hm ON hm.team_name = l.home_team
JOIN clean.team_map aw ON aw.team_name = l.away_team
LEFT JOIN props p USING (event_id)
WHERE l.commence_ts IS NOT NULL
  -- the API no longer knows this event (404): a postponed game whose makeup was
  -- relisted under a new event_id, so this listing is a game that never happened
  AND NOT EXISTS (SELECT 1 FROM raw_odds.prop_snapshots s
                  WHERE s.event_id = l.event_id AND s.http_status = '404');
ALTER TABLE clean.odds_game ADD PRIMARY KEY (event_id);
"""


class Checks:
    def __init__(self, cur, run_id):
        self.cur, self.run_id, self.rows = cur, run_id, []

    def one(self, sql):
        self.cur.execute(sql)
        return self.cur.fetchone()

    def add(self, check_id, dataset, cls, issue, affected, checked, action,
            example=None, tolerance=None):
        affected, checked = int(affected or 0), int(checked or 0)
        pct = round(100.0 * affected / checked, 3) if checked else 0.0
        if cls == "critical":
            status = ("PASS" if affected == 0 else
                      "FAIL" if tolerance is None or pct > tolerance else "HANDLED")
        elif cls == "recoverable":
            status = "PASS" if affected == 0 else "HANDLED"
        else:
            status = "INFO"
        self.rows.append(dict(check_id=check_id, dataset=dataset, check_class=cls,
                              issue=issue, rows_affected=affected, rows_checked=checked,
                              pct=pct, tolerance_pct=tolerance, status=status,
                              action=action, example=(str(example)[:300] if example else None)))

    @property
    def failed(self):
        return [r for r in self.rows if r["status"] == "FAIL"]


def pre_build_checks(c: Checks):
    n_raw, = c.one("SELECT count(*) FROM raw_odds.prop_outcomes")
    n_snap, = c.one("SELECT count(*) FROM raw_odds.prop_snapshots")
    c.add("K0", "raw_odds.prop_outcomes", "critical", "Raw outcome table is empty",
          1 if n_raw == 0 else 0, 1, "Stop: nothing was ingested; check ingest_odds.py output.",
          tolerance=0)

    n, ex = c.one("""SELECT count(*), min(source_doc_id) FROM raw_odds.prop_snapshots
                     WHERE http_status = '200'
                       AND coalesce(response_keys, '') !~ '(^|,)data(,|$)'""")
    c.add("K1", "raw_odds.prop_snapshots", "critical",
          "HTTP 200 response without a 'data' object (API response format changed)",
          n, n_snap, "Stop: parsing assumptions no longer hold; inspect the raw document.",
          ex, tolerance=0)

    n, ex = c.one("""SELECT count(*), min(source_doc_id || ' -> HTTP ' || http_status)
                     FROM raw_odds.prop_snapshots WHERE http_status IS DISTINCT FROM '200'""")
    c.add("R1", "raw_odds.prop_snapshots", "recoverable", "Odds API calls that failed (non-200)",
          n, n_snap, "Kept in raw and odds_ingest_errors; ingest retries 429/5xx automatically and non-200s on re-run, except 404s (see R25).", ex)

    n, ex = c.one("""SELECT count(*), min(event_id) FROM raw_odds.prop_snapshots
                     WHERE http_status = '200' AND n_bookmakers = 0""")
    c.add("R2", "raw_odds.prop_snapshots", "recoverable",
          "Games where no book had posted props at the snapshot (empty bookmakers)",
          n, n_snap, "Kept: game stays in clean.odds_game with n_prop_lines = 0.", ex)

    # one check per reject reason
    c.cur.execute("""SELECT reject_reason, count(*),
                            min(coalesce(outcome_description, '<null>') || ' | ' ||
                                coalesce(market_key, '') || ' | price=' ||
                                coalesce(outcome_price, '<null>') || ' | point=' ||
                                coalesce(outcome_point, '<null>'))
                     FROM stg WHERE reject_reason IS NOT NULL GROUP BY 1""")
    found = {r: (n, ex) for r, n, ex in c.cur.fetchall()}
    for i, (reason, tol) in enumerate(CRITICAL_TOLERANCE.items(), start=2):
        n, ex = found.get(reason, (0, None))
        c.add(f"K{i}", "raw_odds.prop_outcomes", "critical", f"Rows with {reason}", n, n_raw,
              f"Up to {tol}% quarantined to clean.prop_outcome_excluded; above that the run "
              "stops because it signals a pipeline or API-format problem.", ex, tolerance=tol)
    for i, (reason, action) in enumerate(RECOVERABLE_ACTIONS.items(), start=3):
        n, ex = found.get(reason, (0, None))
        c.add(f"R{i}", "raw_odds.prop_outcomes", "recoverable", f"Rows with {reason}",
              n, n_raw, action, ex)

    n, ex = c.one(f"""SELECT count(*), min(outcome_json) FROM raw_odds.prop_outcomes
                      WHERE NOT (SELECT array_agg(k ORDER BY k) FROM
                                 json_object_keys(outcome_json::json) k)
                                <@ '{EXPECTED_OUTCOME_KEYS}'::text[]""")
    c.add("R20", "raw_odds.prop_outcomes", "recoverable",
          "Outcomes with unexpected JSON fields (schema drift)",
          n, n_raw, "Kept in raw outcome_json for audit; not used in clean tables.", ex)

    n, ex = c.one("""SELECT count(*), min('"' || outcome_description || '"')
                     FROM raw_odds.prop_outcomes
                     WHERE outcome_description <> regexp_replace(trim(outcome_description),
                                                                 '\\s+', ' ', 'g')""")
    c.add("R21", "raw_odds.prop_outcomes", "recoverable",
          "Player names with leading/trailing/double spaces", n, n_raw,
          "Whitespace trimmed in player_name; raw text kept.", ex)

    n, ex = c.one("""SELECT count(*), min(names) FROM (
                       SELECT player_key, string_agg(DISTINCT player_name, ' / ') AS names
                       FROM stg WHERE player_key IS NOT NULL GROUP BY player_key
                       HAVING count(DISTINCT player_name) > 1) x""")
    n_players, = c.one("SELECT count(DISTINCT player_key) FROM stg")
    c.add("R22", "raw_odds.prop_outcomes", "recoverable",
          "Same player spelled differently (accents, suffixes, punctuation)", n, n_players,
          "Unified on player_key (accent/punctuation/suffix-free); same key is used to "
          "match NBA.com player IDs.", ex)

    n, ex = c.one("""SELECT count(*), min(event_id || ': ' || times) FROM (
                       SELECT event_id, string_agg(DISTINCT commence_time, ' -> ') AS times
                       FROM raw_odds.events GROUP BY event_id
                       HAVING count(DISTINCT commence_time) > 1) x""")
    n_ev, = c.one("SELECT count(DISTINCT event_id) FROM raw_odds.events")
    c.add("R23", "raw_odds.events", "recoverable",
          "Games listed with more than one tip-off time (postponed/rescheduled)",
          n, n_ev, "Latest listed time kept; flagged was_rescheduled in clean.odds_game.", ex)

    n, ex = c.one("""SELECT count(DISTINCT event_id), min(home_team || ' vs ' || away_team)
                     FROM raw_odds.events e
                     WHERE NOT EXISTS (SELECT 1 FROM clean.team_map m WHERE m.team_name = trim(e.home_team))
                        OR NOT EXISTS (SELECT 1 FROM clean.team_map m WHERE m.team_name = trim(e.away_team))""")
    c.add("R24", "raw_odds.events", "recoverable",
          "Listed games that are not two NBA teams (All-Star, exhibitions)", n, n_ev,
          "Excluded from clean.odds_game.", ex)

    n, ex = c.one("""SELECT count(DISTINCT s.event_id),
                            min(e.away_team || ' @ ' || e.home_team || ' ' || e.commence_time)
                     FROM raw_odds.prop_snapshots s
                     JOIN raw_odds.events e ON e.event_id = s.event_id
                     WHERE s.http_status = '404'""")
    c.add("R25", "raw_odds.events", "recoverable",
          "Listed games the API later removed (404 event not found: postponed, makeup "
          "game relisted under a new event_id)", n, n_ev,
          "Excluded from clean.odds_game so the original date isn't counted as a game; "
          "the makeup game is kept under its new id. Not retried by ingest.", ex)

    # INFO: missing values and types in raw
    cols = ["event_id", "snapshot_timestamp", "bookmaker_key", "market_key", "market_last_update",
            "outcome_name", "outcome_description", "outcome_price", "outcome_point"]
    nulls = c.one("SELECT " + ", ".join(
        f"count(*) FILTER (WHERE {col} IS NULL OR trim({col}) = '')" for col in cols)
        + " FROM raw_odds.prop_outcomes")
    for col, n in zip(cols, nulls):
        c.add(f"M_{col}", "raw_odds.prop_outcomes", "info", f"Missing/blank {col}", n, n_raw,
              "Profile only; handling is in the matching reject rule above.")
    c.add("T1", "raw_odds.*", "info", "Data types: all raw columns stored as TEXT",
          0, n_raw, "Cast in clean step with safe casts (try_numeric/try_ts); cast failures "
          "are counted under unparseable_* / bad_timestamp instead of crashing the load.")


def post_build_checks(c: Checks):
    n_pl, = c.one("SELECT count(*) FROM clean.prop_line")
    for cid, col, issue, action in [
        ("R30", "n_lines_offered > 1", "Player/book/market with several lines (alternate lines)",
         "Main line kept (two-sided, odds closest to even); count kept in n_lines_offered."),
        ("R31", "is_one_sided", "Props with only Over or only Under posted",
         "Kept, flagged is_one_sided; no-vig probability left NULL."),
        ("R32", "is_stale", "Market not updated in the 6 hours before the snapshot",
         "Kept, flagged is_stale so analysis can exclude it."),
        ("R33", "is_odd_vig", "Implied overround outside 1.00-1.20 (likely bad price)",
         "Kept, flagged is_odd_vig so analysis can exclude it."),
    ]:
        n, ex = c.one(f"""SELECT count(*) FILTER (WHERE {col}),
                                 min(player_name || ' ' || market || ' ' || line || ' @ ' || bookmaker)
                                   FILTER (WHERE {col}) FROM clean.prop_line""")
        c.add(cid, "clean.prop_line", "recoverable", issue, n, n_pl, action, ex)

    n, = c.one("""SELECT count(*) FROM clean.prop_line p
                  WHERE NOT EXISTS (SELECT 1 FROM clean.odds_game g WHERE g.event_id = p.event_id)""")
    c.add("K10", "clean.prop_line", "critical",
          "Prop lines whose game is missing from clean.odds_game (orphans)", n, n_pl,
          "Stop: join integrity broken.", tolerance=0)

    # player_id mapping, only once the NBA.com lookup exists
    has_map, = c.one("SELECT to_regclass('clean.player_name_map') IS NOT NULL")
    if has_map:
        c.cur.execute("""UPDATE clean.prop_line p SET player_id = m.player_id
                         FROM clean.player_name_map m WHERE m.player_key = p.player_key""")
        n, ex = c.one("""SELECT count(DISTINCT player_key), min(player_name)
                         FROM clean.prop_line WHERE player_id IS NULL""")
        tot, = c.one("SELECT count(DISTINCT player_key) FROM clean.prop_line")
        c.add("R34", "clean.prop_line", "recoverable",
              "Prop players with no NBA.com player_id match", n, tot,
              "player_id left NULL; add the name to clean.player_name_map and re-run.", ex)


def write_report(c: Checks, funnel, path):
    lines = [f"# Odds API data quality report", "",
             f"Run `{c.run_id}` at {dt.datetime.now().isoformat(timespec='seconds')}. "
             f"Result: **{'FAILED' if c.failed else 'PASSED'}**", ""]
    if funnel:
        lines += ["## Row funnel", "", "| Stage | Rows |", "|---|---:|"]
        lines += [f"| {k} | {v:,} |" for k, v in funnel]
        lines.append("")
    for cls, title in [("critical", "Critical checks (fail the run above tolerance)"),
                       ("recoverable", "Recoverable issues (handled by rule)"),
                       ("info", "Profile: missing values and types")]:
        rows = [r for r in c.rows if r["check_class"] == cls]
        lines += [f"## {title}", "",
                  "| ID | Issue | Rows | % | Status | Action | Example |",
                  "|---|---|---:|---:|---|---|---|"]
        for r in rows:
            tol = f" (tol {r['tolerance_pct']}%)" if r["tolerance_pct"] is not None else ""
            ex = (r["example"] or "").replace("|", "/")
            lines.append(f"| {r['check_id']} | {r['issue']} | {r['rows_affected']:,} | "
                         f"{r['pct']}{tol} | {r['status']} | {r['action']} | {ex} |")
        lines.append("")
    pathlib.Path(path).write_text("\n".join(lines))


def main(pg_dsn=None, report_path="dq_report.md"):
    run_id = uuid.uuid4().hex[:12]
    conn = psycopg2.connect(pg_dsn or config.PG_DSN)
    cur = conn.cursor()
    cur.execute(SETUP_SQL)
    cur.executemany("INSERT INTO clean.team_map VALUES (%s, %s)", list(TEAMS.items()))
    cur.executemany("INSERT INTO clean.market_map VALUES (%s, %s, %s, %s)",
                    [(k, *v) for k, v in MARKETS.items()])
    conn.commit()

    checks, funnel, ok = Checks(cur, run_id), [], False
    try:
        cur.execute(STAGE_SQL)
        pre_build_checks(checks)
        if checks.failed:
            raise RuntimeError("critical check failed before build")
        cur.execute(BUILD_SQL)
        post_build_checks(checks)
        if checks.failed:
            raise RuntimeError("critical check failed after build")
        for label, sql in [
            ("Raw outcome rows (raw_odds.prop_outcomes)", "SELECT count(*) FROM raw_odds.prop_outcomes"),
            ("Excluded rows (clean.prop_outcome_excluded)", "SELECT count(*) FROM clean.prop_outcome_excluded"),
            ("Usable outcome rows", "SELECT count(*) FROM stg WHERE reject_reason IS NULL"),
            ("Over/Under pairs incl. alternate lines", "SELECT count(*) FROM pairs"),
            ("Final prop lines (clean.prop_line)", "SELECT count(*) FROM clean.prop_line"),
            ("Games (clean.odds_game)", "SELECT count(*) FROM clean.odds_game"),
            ("Games with props", "SELECT count(*) FROM clean.odds_game WHERE n_prop_lines > 0"),
        ]:
            funnel.append((label, checks.one(sql)[0]))
        conn.commit()
        ok = True
    except psycopg2.Error as e:          # e.g. primary key violation = dedup bug
        conn.rollback()
        checks.add("K99", "clean.*", "critical", "Database error while building clean tables",
                   1, 1, "Stop: clean tables left unchanged.", str(e).splitlines()[0], tolerance=0)
    except RuntimeError:
        conn.rollback()                  # previous clean tables stay as they were

    now = dt.datetime.now(dt.timezone.utc)
    cur.executemany("""INSERT INTO dq.quality_log VALUES (%(run_id)s, %(run_at)s, %(dataset)s,
                       %(check_id)s, %(check_class)s, %(issue)s, %(rows_affected)s,
                       %(rows_checked)s, %(pct)s, %(tolerance_pct)s, %(status)s,
                       %(action)s, %(example)s)""",
                    [{**r, "run_id": run_id, "run_at": now} for r in checks.rows])
    conn.commit()
    conn.close()
    write_report(checks, funnel, report_path)

    if not ok:
        for r in checks.failed:
            print(f"CRITICAL {r['check_id']}: {r['issue']} - {r['rows_affected']} rows "
                  f"({r['pct']}%) > tolerance {r['tolerance_pct']}%. Example: {r['example']}")
        print(f"Run {run_id} FAILED. Clean tables not updated. See {report_path}.")
        sys.exit(1)
    print(f"Run {run_id} passed. " + "; ".join(f"{k}: {v:,}" for k, v in funnel))
    print(f"Quality log -> dq.quality_log, report -> {report_path}")


if __name__ == "__main__":
    main()
