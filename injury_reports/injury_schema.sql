-- Only the two project tables; no ALTER, DROP, or TRUNCATE.
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE TABLE IF NOT EXISTS raw.injury_reports (
    game_date TEXT,
    game_time TEXT,
    matchup TEXT,
    team TEXT,
    player_name TEXT,
    current_status TEXT,
    reason TEXT,
    report_timestamp TEXT,
    source_url TEXT,
    page_number TEXT,
    row_number TEXT,
    submission_status TEXT,
    game_id TEXT,
    schedule_game_id TEXT,
    game_id_source TEXT,
    player_id TEXT,
    tipoff_et TEXT,
    record_key TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS clean.injury_reports (
    game_date DATE,
    game_time TIME,
    matchup TEXT,
    team TEXT,
    player_name TEXT,
    current_status TEXT,
    reason TEXT,
    report_timestamp TIMESTAMPTZ,
    source_url TEXT,
    page_number INTEGER,
    row_number INTEGER,
    submission_status TEXT,
    game_id TEXT,
    schedule_game_id TEXT,
    game_id_source TEXT,
    player_id BIGINT,
    tipoff_et TIMESTAMPTZ,
    record_key TEXT PRIMARY KEY,
    CHECK (report_timestamp < tipoff_et),
    CHECK (submission_status IN ('submitted', 'not_yet_submitted')),
    CHECK (current_status IS NULL OR current_status IN ('Available','Probable','Questionable','Doubtful','Out'))
);
